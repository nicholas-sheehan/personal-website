# Site Architecture

nicsheehan.com is a fully headless static site. All content is fetched from external services at build time. There is no CMS, no runtime server and no database; the only runtime call is the now-playing Worker.

```mermaid
flowchart TD
    subgraph sources["External sources — build time"]
        GV[Gravatar]
        GR[Goodreads public pages]
        OL[Open Library]
        LB[Letterboxd RSS]
        IP[Instapaper]
        LF[Last.fm]
        TM[TMDB]
    end

    subgraph ci["GitHub Actions — build job"]
        BP["build.py\nfetch · fall back to last good · render"]
        OUT["_site/\nindex.html · feeds.json · sitemap.xml\nog-image.png · _headers · 404.html\nnever committed"]
        FA[feed-alerts job\nGitHub issue per failing source]
    end

    subgraph hosting["Cloudflare Pages — project nicsheehan"]
        PROD[www.nicsheehan.com\nfrom main]
        PREV[pr-N.nicsheehan.pages.dev\nfrom pull requests]
        LG[nicsheehan.pages.dev/feeds.json\nlast good data]
    end

    subgraph browser["Browser — runtime"]
        JS[Inline JS\nBoot · Modal · Snake · Now-playing poll]
    end

    subgraph worker["Cloudflare Worker\nnow-playing.b-tonic.workers.dev"]
        CW[Proxy for Last.fm\nuser.getRecentTracks]
    end

    sources --> BP
    LG -->|read at start of build| BP
    BP --> OUT
    BP -->|feed-status.json| FA
    OUT -->|"wrangler pages deploy"| PROD
    OUT -->|"wrangler pages deploy"| PREV
    OUT -.->|published with every deploy| LG
    PROD --> browser
    JS -->|poll every 30 s| CW
    CW --> LF
```

## Key decisions

- **Build-time content.** `build.py` renders `templates/index.html` and `static/` into `_site/`. CSS is inlined; JS is inline and framework-free. Nothing built is committed to git.
- **Last-good fallback.** Every deploy publishes `feeds.json`, the slimmed data behind each panel (Gravatar reduced to whitelisted fields, never the raw response). The next build reads it back. A source that fails, or returns zero items where that is suspicious, keeps its previous content and is recorded as failed. The `pages.dev` host is used because it is not behind Bot Fight Mode.
- **Hard stop.** If a source fails and there is no last-good data for it, the build exits 1 and nothing deploys; the previous deployment stays live.
- **Deploys.** The Pages project's automatic Git deployments are turned off. `wrangler pages deploy` from CI is the only deploy path. Cloudflare still reports a "Cloudflare Pages" check on commits for the wrangler upload; that is expected.
- **Headers.** Security headers, including the CSP, live in `static/_headers` and are deployed with the site, so previews test them. That file is the source of truth for allowed origins: a new browser-called API, CDN, font or image host needs it updated in the same PR. `build.py` also reports image hosts missing from `img-src` as the `csp` feed status.
- **Now-playing Worker.** Proxies Last.fm `user.getRecentTracks` for the browser, caches responses in memory for 20 s, returns 200 with a null track on any upstream error, and allows CORS from `www.nicsheehan.com` and `*.nicsheehan.pages.dev`. Deployed by `.github/workflows/worker.yml` when `worker/**` changes. `LASTFM_API_KEY` is a Cloudflare secret, separate from the GitHub one.

## Monitoring and alerts

| Tool | Watches | How |
|------|---------|-----|
| **UptimeRobot** (free) | `https://www.nicsheehan.com` and the Worker URL | HTTP check every 5 minutes; alerts on downtime. Its IPs are not blocked by Bot Fight Mode. |
| **Cloudflare Notifications** (free) | HTTP DDoS attacks, Cloudflare status incidents | Configured in the Cloudflare dashboard. |
| **Cloudflare Bot Fight Mode** | All requests to `www.nicsheehan.com` | Enabled in Cloudflare Security settings. |
| **Feed alerts** (`feed-alerts` job) | Sources `gravatar`, `goodreads-currently-reading`, `goodreads-read`, `letterboxd`, `instapaper`, `lastfm`, plus `tmdb`, `openlibrary`, `csp` | Reads `feed-status.json`. One issue per failing source (label `feed-failure`, title `Feed failing: <source>`) assigned to the owner; updated on repeat failures, closed on recovery. Skipped sources are ignored. Runs on `main` and manual runs. Logic in `.github/scripts/feed-alerts.js`. |
| **Secret scanning, push protection, Dependabot alerts** | The repository | Enabled in repository settings. |
