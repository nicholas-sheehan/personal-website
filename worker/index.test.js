// Tests for worker/index.js — run with: node --test worker/index.test.js
import { test, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import worker, { isAllowedOrigin, _resetCache } from './index.js';

const WWW = 'https://www.nicsheehan.com';
const ENV = { LASTFM_API_KEY: 'k', LASTFM_USER: 'someone' };
const realFetch = globalThis.fetch;
let calls;

function stubFetch(impl) {
  calls = 0;
  globalThis.fetch = async (...args) => {
    calls += 1;
    return impl(...args);
  };
}

function lastfmResponse() {
  return Response.json({
    recenttracks: {
      track: [
        {
          name: 'Song',
          artist: { '#text': 'Artist' },
          url: 'https://www.last.fm/music/Artist/_/Song',
          '@attr': { nowplaying: 'true' },
        },
      ],
    },
  });
}

function req(method = 'GET', origin) {
  const headers = origin ? { Origin: origin } : {};
  return new Request('https://now-playing.example/', { method, headers });
}

const EMPTY = { nowPlaying: false, track: null, artist: null, url: null };

beforeEach(() => _resetCache());
afterEach(() => {
  globalThis.fetch = realFetch;
});

test('returns track fields from Last.fm', async () => {
  stubFetch(lastfmResponse);
  const res = await worker.fetch(req('GET', WWW), ENV);
  assert.equal(res.status, 200);
  assert.deepEqual(await res.json(), {
    nowPlaying: true,
    track: 'Song',
    artist: 'Artist',
    url: 'https://www.last.fm/music/Artist/_/Song',
  });
  assert.equal(res.headers.get('Cache-Control'), 'public, max-age=15');
});

test('reads the Last.fm user from env.LASTFM_USER', async () => {
  let requested;
  stubFetch((url) => {
    requested = String(url);
    return lastfmResponse();
  });
  await worker.fetch(req('GET', WWW), ENV);
  assert.match(requested, /[?&]user=someone(&|$)/);
});

test('upstream throw returns 200 with null track and CORS header', async () => {
  stubFetch(() => {
    throw new Error('network down');
  });
  const res = await worker.fetch(req('GET', WWW), ENV);
  assert.equal(res.status, 200);
  assert.deepEqual(await res.json(), EMPTY);
  assert.equal(res.headers.get('Access-Control-Allow-Origin'), WWW);
});

test('upstream 500 returns 200 with null track', async () => {
  stubFetch(() => new Response('boom', { status: 500 }));
  const res = await worker.fetch(req('GET', WWW), ENV);
  assert.equal(res.status, 200);
  assert.deepEqual(await res.json(), EMPTY);
});

test('unparseable upstream JSON returns 200 with null track', async () => {
  stubFetch(() => new Response('<html>not json</html>', { status: 200 }));
  const res = await worker.fetch(req('GET', WWW), ENV);
  assert.equal(res.status, 200);
  assert.deepEqual(await res.json(), EMPTY);
});

test('second request inside TTL does not refetch', async () => {
  stubFetch(lastfmResponse);
  await worker.fetch(req('GET', WWW), ENV);
  const res = await worker.fetch(req('GET', WWW), ENV);
  assert.equal(calls, 1);
  assert.equal((await res.json()).track, 'Song');
});

test('error payloads are cached too', async () => {
  stubFetch(() => new Response('boom', { status: 500 }));
  await worker.fetch(req('GET', WWW), ENV);
  await worker.fetch(req('GET', WWW), ENV);
  assert.equal(calls, 1);
});

test('preview origin is echoed', async () => {
  stubFetch(lastfmResponse);
  const origin = 'https://pr-12.nicsheehan.pages.dev';
  const res = await worker.fetch(req('GET', origin), ENV);
  assert.equal(res.headers.get('Access-Control-Allow-Origin'), origin);
  assert.equal(res.headers.get('Vary'), 'Origin');
});

test('lookalike origin is rejected', async () => {
  stubFetch(lastfmResponse);
  for (const origin of ['https://nicsheehan.pages.dev.evil.com', 'https://evil.example']) {
    const res = await worker.fetch(req('GET', origin), ENV);
    assert.equal(res.headers.get('Access-Control-Allow-Origin'), WWW);
  }
});

test('isAllowedOrigin', () => {
  assert.equal(isAllowedOrigin(WWW), true);
  assert.equal(isAllowedOrigin('https://staging.nicsheehan.pages.dev'), true);
  assert.equal(isAllowedOrigin('http://pr-1.nicsheehan.pages.dev'), false);
  assert.equal(isAllowedOrigin('https://nicsheehan.pages.dev.evil.com'), false);
  assert.equal(isAllowedOrigin(''), false);
});

test('POST returns 405 with CORS headers', async () => {
  stubFetch(lastfmResponse);
  const res = await worker.fetch(req('POST', WWW), ENV);
  assert.equal(res.status, 405);
  assert.equal(res.headers.get('Access-Control-Allow-Origin'), WWW);
  assert.equal(calls, 0);
});

test('OPTIONS returns 204 with CORS headers', async () => {
  stubFetch(lastfmResponse);
  const res = await worker.fetch(req('OPTIONS', WWW), ENV);
  assert.equal(res.status, 204);
  assert.equal(res.headers.get('Access-Control-Allow-Origin'), WWW);
});
