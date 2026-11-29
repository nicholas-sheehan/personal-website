// Tests for .github/scripts/feed-alerts.js — run with: node --test tests/
const test = require('node:test');
const assert = require('node:assert/strict');
const feedAlerts = require('../.github/scripts/feed-alerts.js');
const { parseMeta, LABEL } = feedAlerts._internal;

// Minimal fake of the github-script Octokit client — records every write.
function fakeGithub({ openIssues = [], labelExists = true } = {}) {
  const calls = [];
  const rec = (name) => async (args) => {
    calls.push([name, args]);
    if (name === 'getLabel' && !labelExists) throw Object.assign(new Error('nf'), { status: 404 });
    if (name === 'create') return { data: { number: 99 } };
    return { data: {} };
  };
  const github = {
    rest: {
      issues: {
        getLabel: rec('getLabel'), createLabel: rec('createLabel'),
        listForRepo: rec('listForRepo'), create: rec('create'),
        update: rec('update'), createComment: rec('createComment'),
      },
    },
    paginate: async () => openIssues,
  };
  return { github, calls };
}

const context = { repo: { owner: 'o', repo: 'r' }, serverUrl: 'https://github.com', runId: 42 };
const core = { warning() {}, info() {} };
const writes = (calls) => calls.filter(([n]) => !['getLabel', 'listForRepo'].includes(n));

test('opens an issue for a new failure', async () => {
  const { github, calls } = fakeGithub();
  await feedAlerts({ github, context, core }, {
    generated_at: '2026-11-29T00:00:00Z',
    sources: { 'goodreads-read': { status: 'failed', error: 'HTTPError: HTTP Error 404' } },
  });
  const [[name, args]] = writes(calls);
  assert.equal(name, 'create');
  assert.equal(args.title, 'Feed failing: goodreads-read');
  assert.deepEqual(args.labels, [LABEL]);
  assert.deepEqual(args.assignees, ['o']);  // repo owner — Assigned notifications bypass Watch settings
  assert.match(args.body, /HTTP Error 404/);
  assert.deepEqual(parseMeta(args.body), {
    first_seen: '2026-11-29T00:00:00Z', last_seen: '2026-11-29T00:00:00Z', failed_runs: 1,
  });
});

test('updates an existing issue instead of opening a duplicate', async () => {
  const existing = {
    number: 7, title: 'Feed failing: lastfm',
    body: '<!-- feed-alert {"first_seen":"2026-11-27T00:00:00Z","last_seen":"2026-11-28T00:00:00Z","failed_runs":2} -->',
  };
  const { github, calls } = fakeGithub({ openIssues: [existing] });
  await feedAlerts({ github, context, core }, {
    generated_at: '2026-11-29T00:00:00Z',
    sources: { lastfm: { status: 'failed', error: 'URLError: timed out' } },
  });
  const [[name, args]] = writes(calls);
  assert.equal(name, 'update');
  assert.equal(args.issue_number, 7);
  assert.deepEqual(parseMeta(args.body), {
    first_seen: '2026-11-27T00:00:00Z', last_seen: '2026-11-29T00:00:00Z', failed_runs: 3,
  });
});

test('comments and closes when a source recovers', async () => {
  const { github, calls } = fakeGithub({ openIssues: [{ number: 5, title: 'Feed failing: letterboxd', body: '' }] });
  await feedAlerts({ github, context, core }, { sources: { letterboxd: { status: 'ok' } } });
  const w = writes(calls);
  assert.deepEqual(w.map(([n]) => n), ['createComment', 'update']);
  assert.equal(w[1][1].state, 'closed');
  assert.match(w[0][1].body, /actions\/runs\/42/);
});

test('does nothing for healthy or skipped sources without issues', async () => {
  const { github, calls } = fakeGithub();
  await feedAlerts({ github, context, core }, {
    sources: { gravatar: { status: 'ok' }, lastfm: { status: 'skipped', reason: 'not set' } },
  });
  assert.equal(writes(calls).length, 0);
});

test('leaves an open issue alone when the source is skipped', async () => {
  const { github, calls } = fakeGithub({ openIssues: [{ number: 3, title: 'Feed failing: lastfm', body: '' }] });
  await feedAlerts({ github, context, core }, { sources: { lastfm: { status: 'skipped', reason: 'x' } } });
  assert.equal(writes(calls).length, 0);
});

test('creates the label on first use', async () => {
  const { github, calls } = fakeGithub({ labelExists: false });
  await feedAlerts({ github, context, core }, { sources: { x: { status: 'failed', error: 'e' } } });
  assert.ok(calls.some(([n, a]) => n === 'createLabel' && a.name === LABEL));
});

test('error text cannot break out of the code fence', async () => {
  const { github, calls } = fakeGithub();
  await feedAlerts({ github, context, core }, {
    sources: { x: { status: 'failed', error: '```\n@someone **pwned**' } },
  });
  const body = writes(calls)[0][1].body;
  assert.equal((body.match(/```/g) || []).length, 2);
});

test('ignores pull requests that happen to share the title', async () => {
  const pr = { number: 8, title: 'Feed failing: x', body: '', pull_request: {} };
  const { github, calls } = fakeGithub({ openIssues: [pr] });
  await feedAlerts({ github, context, core }, { sources: { x: { status: 'failed', error: 'e' } } });
  assert.equal(writes(calls)[0][0], 'create');
});
