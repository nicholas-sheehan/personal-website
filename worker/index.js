const PRIMARY_ORIGIN = "https://www.nicsheehan.com";
const PREVIEW_ORIGIN = /^https:\/\/[a-z0-9-]+\.nicsheehan\.pages\.dev$/;
const CACHE_TTL_MS = 20_000;
const EMPTY_PAYLOAD = { nowPlaying: false, track: null, artist: null, url: null };

// Module-level cache, shared by requests served from the same isolate.
let cache = { at: 0, payload: null };

export function _resetCache() {
  cache = { at: 0, payload: null };
}

export function isAllowedOrigin(origin) {
  return origin === PRIMARY_ORIGIN || PREVIEW_ORIGIN.test(origin);
}

async function fetchNowPlaying(env) {
  const url = `https://ws.audioscrobbler.com/2.0/?method=user.getRecentTracks`
            + `&user=${encodeURIComponent(env.LASTFM_USER)}&limit=1&format=json`
            + `&api_key=${env.LASTFM_API_KEY}`;
  try {
    const res = await fetch(url);
    if (!res.ok) return EMPTY_PAYLOAD;
    const data = await res.json();
    const track = data.recenttracks?.track?.[0];
    if (!track) return EMPTY_PAYLOAD;
    return {
      nowPlaying: track["@attr"]?.nowplaying === "true",
      track: track.name ?? null,
      artist: track.artist?.["#text"] ?? null,
      url: track.url || null,
    };
  } catch {
    // Last.fm being down is not a Worker outage: UptimeRobot watches this URL.
    return EMPTY_PAYLOAD;
  }
}

export default {
  async fetch(request, env) {
    const origin = request.headers.get("Origin") || "";
    if (request.method === "OPTIONS") return cors(new Response(null, { status: 204 }), origin);
    if (request.method !== "GET") return cors(new Response("Method Not Allowed", { status: 405 }), origin);

    const now = Date.now();
    if (!cache.payload || now - cache.at >= CACHE_TTL_MS) {
      cache = { at: now, payload: await fetchNowPlaying(env) };
    }

    const res = Response.json(cache.payload);
    res.headers.set("Cache-Control", "public, max-age=15");
    return cors(res, origin);
  },
};

function cors(r, origin) {
  const h = new Headers(r.headers);
  h.set("Access-Control-Allow-Origin", isAllowedOrigin(origin) ? origin : PRIMARY_ORIGIN);
  h.set("Access-Control-Allow-Methods", "GET, OPTIONS");
  h.set("Vary", "Origin");
  return new Response(r.body, { status: r.status, headers: h });
}
