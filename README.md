# nicsheehan.com

Personal website for Nicholas Sheehan. A static site that pulls all its content from external services and presents it as a Y2K-inspired personal dashboard, rebuilt daily by GitHub Actions.

## How it works

`build.py` fetches data from external services, renders `templates/index.html` and `static/` into `_site/`, and CI deploys `_site/` to Cloudflare Pages. Nothing built is committed. A GitHub Actions workflow runs this daily in the early morning (Melbourne time; GitHub's scheduler can start it late), on every push to `main`, and on every pull request (as a preview at `pr-<N>.nicsheehan.pages.dev`).

See [docs/architecture.md](docs/architecture.md) for a full diagram of the build and hosting stack, and [docs/pipeline.md](docs/pipeline.md) for the development workflow and branch strategy.

## Content sources

| What | Service | How to update |
|------|---------|---------------|
| **Site metadata** | `site.toml` | Edit `site.toml` — title, description, OG tags, analytics, and data source URLs. `site.title` and `site.description` are reused for OG and Twitter tags. See inline comments in the file for details. Push or run the build to apply. |
| **Name, bio, tagline, avatar** | [Gravatar](https://gravatar.com/profile) | Edit your Gravatar profile. Name, job title, company, location, and description are all pulled automatically. |
| **Nav links** | [Gravatar](https://gravatar.com/profile) | Add/remove/reorder links on your Gravatar profile. Email is pulled from Gravatar contact info. |
| **Currently reading** | [Goodreads](https://www.goodreads.com) | Update your "Currently Reading" and "Read" shelves on Goodreads. The site reads your public profile page and shelf widget (Goodreads retired shelf RSS in Oct 2026); book synopses come from [Open Library](https://openlibrary.org). |
| **Recently watched** | [Letterboxd](https://letterboxd.com) | Log and rate films on Letterboxd. The 5 most recent entries are shown via RSS. |
| **Reads I recommend** | [Instapaper](https://www.instapaper.com) | Star articles in Instapaper. The 5 most recent starred articles are shown. |
| **Listening to lately** | [Last.fm](https://www.last.fm) | Your top 5 tracks of the current month are pulled automatically via the Last.fm API. |
| **Film enrichment** | [TMDB](https://www.themoviedb.org) | Poster, director, and synopsis are fetched automatically for each film. Gracefully skipped if key is unset. |
| **Currently playing** | [Last.fm](https://www.last.fm) via Cloudflare Worker | Live now-playing / last-played track fetched at runtime by the browser. A Cloudflare Worker at `now-playing.b-tonic.workers.dev` proxies Last.fm `user.getRecentTracks`. Deployed separately — see [Worker deployment](#worker-deployment) below. |

## When does the site update?

- **Automatically** every day in the early morning, Melbourne time (GitHub's scheduler is best-effort, so the start time is not guaranteed)
- **On every push** to `main`; every pull request deploys a preview to `pr-<N>.nicsheehan.pages.dev`
- **Manually** from the [Actions tab](https://github.com/nicholas-sheehan/personal-website/actions/workflows/build.yml) → "Run workflow"

## GitHub secrets

These are configured in the repo under Settings → Secrets and variables → Actions:

| Secret | Purpose |
|--------|---------|
| `GRAVATAR_API_KEY` | Authenticates with Gravatar API to access links and contact info |
| `INSTAPAPER_CONSUMER_KEY` | Instapaper OAuth consumer key |
| `INSTAPAPER_CONSUMER_SECRET` | Instapaper OAuth consumer secret |
| `INSTAPAPER_OAUTH_TOKEN` | Instapaper user token (generated via `build.py auth`) |
| `INSTAPAPER_OAUTH_TOKEN_SECRET` | Instapaper user token secret |
| `LASTFM_API_KEY` | Last.fm API key for the static build (top-5 monthly tracks). A **separate copy** of this key is also stored as a Cloudflare secret for the now-playing Worker — see [Worker deployment](#worker-deployment). |
| `TMDB_READ_ACCESS_TOKEN` | TMDB API Read Access Token (v4) for film posters/director/synopsis. Get from themoviedb.org/settings/api under "API Read Access Token". |
| `CLOUDFLARE_API_TOKEN` | Cloudflare API token with "Cloudflare Pages: Edit" + "Workers Scripts: Edit" permissions — used by CI to deploy Pages and the now-playing Worker via wrangler |
| `CLOUDFLARE_ACCOUNT_ID` | Cloudflare account ID — used alongside the API token for Pages deployment |
| `BOT_GPG_KEY` | No longer used: CI no longer commits. Deleted at the cutover. |

## Running locally

```bash
# Full build (requires env vars for Gravatar, Instapaper, and Last.fm)
GRAVATAR_API_KEY="your-key" \
INSTAPAPER_CONSUMER_KEY="your-key" \
INSTAPAPER_CONSUMER_SECRET="your-secret" \
INSTAPAPER_OAUTH_TOKEN="your-token" \
INSTAPAPER_OAUTH_TOKEN_SECRET="your-secret" \
LASTFM_API_KEY="your-key" \
TMDB_READ_ACCESS_TOKEN="your-token" \
python3 build.py
```

Output goes to `_site/` (gitignored). Sources without credentials keep the last good data from the live site's `feeds.json`. To build fully offline-safe from the test fixture instead:

```bash
LAST_GOOD_URL=tests/fixtures/feeds.json python3 build.py
```

Goodreads (public profile page + shelf widget), Open Library and Letterboxd (RSS) work without any credentials.

Each build writes `feed-status.json` (gitignored) recording whether every source succeeded, failed or was skipped. On `main`, CI turns failures into GitHub issues labelled `feed-failure`.

### Tests

```bash
python3 -m unittest tests.test_build
node --test tests/feed-alerts.test.js
```

## Worker deployment

The now-playing strip is powered by a Cloudflare Worker. It deploys via the separate "Deploy Worker" workflow (`.github/workflows/worker.yml`), which runs on pushes to `main` that change `worker/**` or the workflow itself (or manually via `workflow_dispatch`). For first-time setup or manual redeploy:

```bash
cd worker
wrangler secret put LASTFM_API_KEY   # store key in Cloudflare (not GitHub Secrets)
wrangler deploy
```

The Worker URL (`now-playing.b-tonic.workers.dev`) is set in the now-playing script in `templates/index.html`.

## Files

| File | Purpose |
|------|---------|
| `site.toml` | Site config — metadata, OG tags, analytics, and data source URLs. Read by `build.py` at build time. |
| `templates/index.html` | The page template. Each `<!-- tag:start/end -->` marker block holds a placeholder that `build.py` fills. |
| `static/` | Files copied verbatim into `_site/`: `_headers` (security headers and CSP), `404.html`, favicons, fallback `og-image.png`, `robots.txt`. |
| `style.css` | Styling. |
| `build.py` | Build script that fetches all data and renders the site into `_site/`. |
| `.github/workflows/build.yml` | GitHub Actions workflow: tests, build, lint, and deploy (production from `main`, previews for PRs). |
| `.github/workflows/push-detector.yml` | Workflow that opens a GitHub Issue on any direct push to `main` that isn't a PR merge. |
