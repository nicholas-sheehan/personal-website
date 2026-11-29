// Feed failure alerts — called from the feed-alerts job in build.yml via actions/github-script.
//
// Reads the per-source outcomes build.py writes to feed-status.json and keeps one
// GitHub issue per failing source (label: feed-failure, title: "Feed failing: <source>"):
//   failed + no open issue → open one, assigned to the repo owner
//   failed + open issue    → update its body (last seen, failed-run count, latest error)
//   ok     + open issue    → comment and close
//   skipped                → nothing (not configured is a choice, not an outage)
//
// Assigning matters: "Assigned" is a participating notification, so GitHub emails
// it even if the owner isn't watching the repo (a new issue alone relies on Watch).
//
// Run state lives in a hidden HTML comment in the issue body, so no extra storage is needed.

const LABEL = 'feed-failure';
const META_RE = /<!-- feed-alert (\{.*?\}) -->/;

const titleFor = (source) => `Feed failing: ${source}`;

function parseMeta(body) {
  const m = META_RE.exec(body || '');
  if (!m) return null;
  try {
    return JSON.parse(m[1]);
  } catch {
    return null;
  }
}

function renderBody(source, error, meta, runUrl) {
  // Error text comes from third-party servers: keep it inside a fence (no @mentions,
  // no markdown injection) and strip anything that could close the fence early.
  const safeError = String(error || 'unknown error').replace(/`/g, "'");
  return [
    `The \`${source}\` source failed during the scheduled build. The site is still serving`,
    `the last good content for it, so nothing looks broken — it's just going stale.`,
    '',
    '```text',
    safeError,
    '```',
    '',
    '| | |',
    '|---|---|',
    `| First failed | ${meta.first_seen} |`,
    `| Last failed | ${meta.last_seen} |`,
    `| Failed runs | ${meta.failed_runs} |`,
    `| Latest run | ${runUrl} |`,
    '',
    'This issue closes itself when the source succeeds again.',
    '',
    `<!-- feed-alert ${JSON.stringify(meta)} -->`,
  ].join('\n');
}

async function ensureLabel(github, owner, repo) {
  try {
    await github.rest.issues.getLabel({ owner, repo, name: LABEL });
  } catch (e) {
    if (e.status !== 404) throw e;
    await github.rest.issues.createLabel({
      owner, repo, name: LABEL, color: 'd93f0b',
      description: 'A build-time data source is failing (managed by CI)',
    });
  }
}

module.exports = async function feedAlerts({ github, context, core }, status) {
  const { owner, repo } = context.repo;
  const runUrl = `${context.serverUrl}/${owner}/${repo}/actions/runs/${context.runId}`;
  const sources = (status && status.sources) || {};
  const now = status.generated_at || new Date().toISOString();

  const failing = Object.entries(sources).filter(([, s]) => s.status === 'failed');
  if (failing.length) await ensureLabel(github, owner, repo);

  const open = await github.paginate(github.rest.issues.listForRepo, {
    owner, repo, state: 'open', labels: LABEL, per_page: 100,
  });
  const issueFor = (source) => open.find((i) => i.title === titleFor(source) && !i.pull_request);

  for (const [source, s] of Object.entries(sources)) {
    const issue = issueFor(source);

    if (s.status === 'failed') {
      const prev = issue ? parseMeta(issue.body) : null;
      const meta = {
        first_seen: (prev && prev.first_seen) || now,
        last_seen: now,
        failed_runs: ((prev && prev.failed_runs) || 0) + 1,
      };
      const body = renderBody(source, s.error, meta, runUrl);
      if (issue) {
        await github.rest.issues.update({ owner, repo, issue_number: issue.number, body });
        core.warning(`${source} still failing (run ${meta.failed_runs}) — updated #${issue.number}`);
      } else {
        const { data } = await github.rest.issues.create({
          owner, repo, title: titleFor(source), body, labels: [LABEL], assignees: [owner],
        });
        core.warning(`${source} failing — opened #${data.number}`);
      }
    } else if (s.status === 'ok' && issue) {
      await github.rest.issues.createComment({
        owner, repo, issue_number: issue.number,
        body: `✅ Recovered — \`${source}\` succeeded in ${runUrl}`,
      });
      await github.rest.issues.update({
        owner, repo, issue_number: issue.number, state: 'closed', state_reason: 'completed',
      });
      core.info(`${source} recovered — closed #${issue.number}`);
    }
  }
};

module.exports._internal = { parseMeta, renderBody, titleFor, LABEL };
