# Set-and-Forget Restructure Implementation Plan

> **For agentic workers:** Execute with `superpowers:executing-plans`, inline, in one session per PR. Do **not** use subagents, and skip brainstorming, writing-plans and the frontend-designer review: this plan already carries the design and nothing here is visual design work. Steps use checkbox (`- [ ]`) syntax; tick them as you go.

**Goal:** Make the build, pipeline and docs of nicsheehan.com low-maintenance: no build output committed to git, per-PR previews instead of a `staging` branch, security headers in the repo, one CI job, and one home for each documented fact.

**Architecture:** `build.py` fetches every source, falls back per source to the last good data published at `feeds.json` on the live site, renders `templates/index.html` plus `static/` into `_site/`, and CI deploys `_site/`. Nothing is written back to the repo, so the bot needs no deploy key, GPG key or ruleset bypass. Pull requests deploy to `pr-<N>.nicsheehan.pages.dev`; `main` deploys to production.

**Tech stack:** Python 3 standard library + Pillow, GitHub Actions, Cloudflare Pages + one Worker, `html-validate` and Stylelint via npm, `node:test`.

**Spec:** There is no separate spec. The findings this plan answers are summarised in "Why" below; the decisions are in "Decisions baked in".

## Why (findings from the 2026-11-29 review)

- `index.html` is both template and build output. That is the only reason the deploy key, bot GPG signing, ruleset bypass, `[skip ci]`, and every restore/rebase rule in `CLAUDE.md` exist.
- When no feed changes, `index.html` is not rewritten, so the footer's "Last build" is wrong and its countdown sticks on "updating soon".
- The daily cron (`0 22 * * *`) actually starts 2 to 8 hours late; the footer promises 22:00 UTC.
- The CSP lives only in a Cloudflare dashboard rule for `www`, so staging never tests it. There is no HSTS and no 404 page (every path returns the homepage with 200).
- TMDB and Open Library failures, and sources that return zero items, are invisible to feed alerts.
- The `TMDB_API_KEY` fallback cannot work (a v3 key sent as a Bearer token).
- The Worker has no error handling or caching and is redeployed by every daily build.
- Tests run nowhere in CI; local validation tools are not installed; docs duplicate each other and have drifted.

## Decisions baked in

Change these before execution starts if you disagree; the tasks assume them.

| # | Decision | Alternative rejected |
|---|----------|----------------------|
| D1 | Last-good data comes from `feeds.json` on the live site (`https://nicsheehan.pages.dev/feeds.json`) | A `data` branch (still needs bot commits); Actions cache (evicts) |
| D2 | `staging` branch retired; every PR gets a preview deployment | Keeping a long-lived branch and the merge-sync rules |
| D3 | Footer countdown removed; "Last build" stays and becomes accurate | A countdown that cannot be kept truthful on GitHub's scheduler |
| D4 | Actions pinned to commit SHAs; Dependabot opens one grouped Actions PR a month; npm and pip get security updates only | Floating major tags (no PRs, weaker supply-chain posture) |
| D5 | `html-validate` (`standard` preset) replaces `html5validator` | Keeping the Java validator that cannot be installed locally |
| D6 | Existing plan files move to `docs/plans/archive/` | Deleting them |
| D7 | `CLAUDE.md`, `.claude/skills/` and `.claude/agents/` are committed | Keeping them local-only (worktree and cloud sessions then start without rules) |
| D8 | If a source fails and there is no last-good data for it, the build exits 1 and nothing deploys; the previous deployment stays live | Deploying an empty panel |

## Global constraints

- Code must run on Python 3.9 (local) and 3.12 (CI). No `X | Y` type unions; use `typing.Optional`.
- No new Python runtime dependencies. No JS framework; inline scripts stay inline.
- No visual change except: the footer countdown is removed and a 404 page is added. Do not edit `style.css` beyond deleting the `.next-update` rule.
- Feed status source names stay exactly: `gravatar`, `goodreads-currently-reading`, `goodreads-read`, `letterboxd`, `instapaper`, `lastfm`. New ones: `tmdb`, `openlibrary`, `csp`. Alert issues are keyed on these names.
- Never look up or invent a version or SHA from memory. Resolve them with `gh` (commands given in Task 7).
- Show the diff and wait for the owner's approval before every commit and every push. Batch commits; push only when a PR is ready.
- Never merge with red CI. The site must stay live throughout.
- In PR A and PR B, fix only the doc statements your change makes false. The docs rewrite is PR C.

## Review focus

Failure modes most likely to bite; each has a test in the task that owns the code.

1. Before the first new deploy, `…/feeds.json` returns the homepage HTML with status 200. `load_last_good` must treat any non-JSON or wrong-schema body as "no last-good data" (Task 5).
2. A source fails and no last-good data exists: the build must exit 1 and leave `_site/` unwritten (Task 6).
3. The authenticated Gravatar response must not leak into the public `feeds.json`; only whitelisted fields are stored (Task 5).
4. A source returns zero items after a markup change: keep the last good items and record a failure (Task 5).
5. A marker missing from the template must raise, not deploy a page with a hole (Task 6).
6. A PR from a fork or from Dependabot has no secrets: the build must pass on last-good data and must not attempt a deploy (Tasks 6 and 7).

## Execution map

| Unit | Tasks | Route | Suggested model |
|------|-------|-------|-----------------|
| PR A: groundwork | 1–3 | Existing flow: feature branch → `staging` → PR to `main` | Sonnet |
| PR B: restructure | 4–8 | Feature branch → PR to `main` (first PR on the new pipeline) | Opus |
| Cutover | 9 | Settings and dashboard steps, each confirmed by the owner | Sonnet |
| PR C: docs | 10–11 | Feature branch → PR to `main` | Sonnet |

One session per unit. Start each with: "Execute <unit> of `docs/plans/2026-11-29-set-and-forget-restructure.md`."

---

# PR A: groundwork

Branch `chore/groundwork` from `main`. The current `CLAUDE.md` git rules still apply to this PR.

### Task 1: Harden the Worker and give it its own workflow

**Files:**
- Modify: `worker/index.js`, `worker/wrangler.toml`
- Create: `worker/package.json`, `worker/index.test.js`, `.github/workflows/worker.yml`
- Modify: `.github/workflows/build.yml` (delete the "Check out repo (for Worker source)" and "Deploy Cloudflare Worker" steps)

**Interfaces:**
- Produces: response JSON unchanged: `{ nowPlaying: boolean, track: string|null, artist: string|null, url: string|null }`.
- Produces: named exports `isAllowedOrigin(origin: string): boolean` and `_resetCache(): void` (tests only); default export keeps `fetch(request, env)`.

**Behaviour:**
- `wrangler.toml`: `compatibility_date = "2026-11-01"`, and `[vars] LASTFM_USER = "tonic-lastfm"`. The handler reads `env.LASTFM_USER`.
- `worker/package.json`: `{ "private": true, "type": "module" }`.
- Methods other than `GET` and `OPTIONS` return 405 (with CORS headers).
- The Last.fm call is wrapped in `try/catch`. A thrown error, a non-OK status, or unparseable JSON all produce status 200 with `{ nowPlaying: false, track: null, artist: null, url: null }`. (200 on purpose: UptimeRobot watches this URL and a Last.fm outage is not a Worker outage.)
- Module-level cache `{ at, payload }`, TTL 20 000 ms: within the TTL, return the cached payload without calling Last.fm. Error payloads are cached too. `GET` responses carry `Cache-Control: public, max-age=15`.
- Allowed origins: exactly `https://www.nicsheehan.com`, or a match for `/^https:\/\/[a-z0-9-]+\.nicsheehan\.pages\.dev$/`. Any other origin gets `Access-Control-Allow-Origin: https://www.nicsheehan.com`. Keep `Vary: Origin`.

- [x] **Step 1: Write failing tests** in `worker/index.test.js` (`node:test`, stub `globalThis.fetch`, call `_resetCache()` in `beforeEach`):
  - `returns track fields from Last.fm`: stub returns one track with `@attr.nowplaying = "true"`; expect `nowPlaying === true`, `track`, `artist`, `url` set.
  - `upstream throw returns 200 with null track and CORS header`
  - `upstream 500 returns 200 with null track`
  - `second request inside TTL does not refetch`: two calls, stub call count is 1.
  - `preview origin is echoed`: `Origin: https://pr-12.nicsheehan.pages.dev` is returned in `Access-Control-Allow-Origin`.
  - `lookalike origin is rejected`: `https://nicsheehan.pages.dev.evil.com` and `https://evil.example` both get the `www` origin.
  - `POST returns 405`
- [x] **Step 2:** Run `node --test worker/index.test.js`; expect failures.
- [x] **Step 3:** Implement in `worker/index.js`.
- [x] **Step 4:** Run `node --test worker/index.test.js`; expect all pass.
- [x] **Step 5:** Create `.github/workflows/worker.yml`:

```yaml
name: Deploy Worker

on:
  push:
    branches: [main]
    paths: ['worker/**', '.github/workflows/worker.yml']
  workflow_dispatch:

permissions:
  contents: read

jobs:
  deploy:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v6.0.2
      - uses: actions/setup-node@v6
        with:
          node-version: 24
      - run: node --test worker/index.test.js
      - uses: cloudflare/wrangler-action@v3
        with:
          apiToken: ${{ secrets.CLOUDFLARE_API_TOKEN }}
          accountId: ${{ secrets.CLOUDFLARE_ACCOUNT_ID }}
          workingDirectory: worker
          command: deploy
```

(Tags here are replaced by SHA pins in Task 7. Confirm `actions/setup-node` has a `v6` with `gh release list --repo actions/setup-node --limit 3`; use the latest major if not.)

- [x] **Step 6:** Remove the two Worker steps from `build.yml`.
- [x] **Step 7:** Commit: `feat(worker): error handling, in-memory cache, preview-origin CORS, own deploy workflow`.

### Task 2: Node tooling and the one HTML validity fix

**Files:**
- Create: `package.json`, `package-lock.json`, `.htmlvalidate.json`
- Modify: `build.py` (star-rating spans in `build_book_html` and `build_film_html`), `tests/test_build.py`

Verified on 2026-11-29 with html-validate 11.23.0: the `html-validate:standard` preset reports exactly one rule on the current page, `aria-label-misuse` (10 hits), because the star-rating `<span>` has an `aria-label` but no role. Adding `role="img"` fixes it and is a real accessibility fix.

- [x] **Step 1: Failing test** `TestStarMarkup.test_star_spans_have_img_role`: `build_book_html` with one book rated 4 and `build_film_html` with one film rated 3.5 each contain `role="img" aria-label="Rated`.
- [x] **Step 2:** Add `role="img"` before `aria-label` in both builders; run `python3 -m unittest tests.test_build`; expect pass.
- [x] **Step 3:** Create `package.json`:

```json
{
  "name": "nicsheehan-site",
  "private": true,
  "scripts": {
    "lint:html": "html-validate _site/*.html",
    "lint:css": "stylelint style.css",
    "test": "node --test tests/feed-alerts.test.js worker/index.test.js"
  }
}
```

- [x] **Step 4:** `npm install --save-dev html-validate stylelint` (creates the lockfile). Create `.htmlvalidate.json`: `{ "root": true, "extends": ["html-validate:standard"] }`.
- [x] **Step 5: Verify:** `python3 build.py && mkdir -p _site && cp index.html _site/ && npm run lint:html && npm run lint:css && npm test`. All exit 0. If `lint:html` reports any rule, fix the markup; do not disable rules without the owner's agreement. Then `rm -rf _site && git restore index.html sitemap.xml og-image.png .og-image-hash`.
- [x] **Step 6:** Commit: `chore: npm tooling for HTML and CSS linting; role=img on star ratings`.

CI keeps using `html5validator` until Task 7 replaces the workflow.

### Task 3: `build.py` correctness fixes

**Files:** Modify `build.py`, `tests/test_build.py`, `.github/workflows/build.yml` (delete the `TMDB_API_KEY` env line), `README.md` (delete the `TMDB_API_KEY` row).

**Interfaces:**
- Produces: `_safe_url(url: str) -> str`: returns `url` when its scheme is `http` or `https`, otherwise `""`.
- Produces: `TMDB_TOKEN` (module constant, from `TMDB_READ_ACCESS_TOKEN` only) replacing `TMDB_API_KEY`.

- [x] **Step 1: Failing tests** `TestSafeUrl`: `http://a.b/c` and `https://a.b/c` returned unchanged; `javascript:alert(1)`, `#`, `""` and `data:text/html,x` return `""`.
- [x] **Step 2:** Implement `_safe_url`. Apply it to: Instapaper article URLs (after `_strip_tracking_params`), Letterboxd item links, Last.fm track URLs, and Gravatar nav links (skip a link whose URL comes back empty). Replace the `"#"` defaults with `""`; the builders emit `data-url` only when non-empty (the modal already treats a missing `data-url` as "no link").
- [x] **Step 3:** Remove the `TMDB_API_KEY` fallback: constant, `_SECRET_ENV_VARS` entry, docstring lines, workflow env line, README row.
- [x] **Step 4:** Remove the dead Goodreads fields `finished` and `has_review` from `_goodreads_book` and the two branches that read them in `build_book_html`; update `test_fields_match_build_book_html_contract`.
- [x] **Step 5:** Fix stale text: `cmd_auth` says to set the two env vars (not "in build.py"); delete the "add to .gitignore" print in `save_tokens`; `cmd_favicons` says the bundled font is missing (not "run Task 1 first"); the docstring's Usage lists `favicons`.
- [x] **Step 6:** Run `python3 -m unittest tests.test_build`; expect pass. Commit: `fix(build): URL scheme allowlist, drop dead TMDB fallback and Goodreads fields`.

### Ship PR A

- [x] Push to `staging` (existing flow), confirm CI is green and `staging.nicsheehan.pages.dev` looks unchanged, open the PR to `main`, merge with a merge commit.
- [x] After merge, confirm the "Deploy Worker" workflow ran, then: `curl -s -H "Origin: https://pr-1.nicsheehan.pages.dev" -D - https://now-playing.b-tonic.workers.dev/ -o /dev/null | grep -i "access-control-allow-origin\|cache-control"` shows the preview origin echoed and `max-age=15`.

---

# PR B: restructure

Branch `feat/restructure` from `main` after PR A is merged. Target layout:

```
build.py                fetch → fall back to last good → render → write _site/
site.toml
style.css               inlined at build time
templates/index.html    the page; marker blocks hold a placeholder line only
static/                 copied verbatim into _site/
  _headers  404.html  robots.txt  favicon.ico  favicon.png  favicon-192.png
  og-image.png          fallback; overwritten in _site/ when generation succeeds
assets/                 fonts for Pillow (not deployed)
tests/  worker/  docs/  .github/
_site/                  build output; gitignored; never committed
```

Removed from the repo: root `index.html` (moved), `sitemap.xml` (generated), `.og-image-hash`, `CNAME`, `requirements-ci.txt`.

### Task 4: Template and static layout

**Files:**
- Move: `index.html` → `templates/index.html`; `robots.txt`, `favicon.ico`, `favicon.png`, `favicon-192.png`, `og-image.png` → `static/`
- Delete: `sitemap.xml`, `.og-image-hash`, `CNAME`, `requirements-ci.txt`
- Modify: `templates/index.html`, `style.css`, `build.py`, `tests/test_build.py`

**Interfaces:**
- Produces: `MARKERS: tuple` in `build.py` = `("meta", "style", "gravatar-avatar", "gravatar-name", "gravatar-tagline", "gravatar-links", "gravatar-bio", "goodreads-now", "goodreads-read", "music", "letterboxd", "instapaper", "updated", "jsonld", "analytics")`.
- Produces: path constants, all joined to `_SCRIPT_DIR`: `TEMPLATE_PATH` (`templates/index.html`), `STATIC_DIR` (`static`), `SITE_DIR` (`_site`), `STYLE_PATH`, `ASSETS_DIR`, `FEED_STATUS_PATH`.
- Produces: placeholder constant `PLACEHOLDER = "<!-- build -->"`.

- [x] **Step 1:** `git mv` and `git rm` the files above (use `git`, so history follows).
- [x] **Step 2:** In the template, replace everything between each `<!-- X:start -->` / `<!-- X:end -->` pair in `MARKERS` with the single line `<!-- build -->`. Keep the marker lines and their indentation.
- [x] **Step 3:** Delete the whole hidden currently-reading block: the comment "Currently reading data (hidden …)", the `<div hidden aria-hidden="true">`, the `goodreads` markers inside it and its closing `</div>`. Delete `GOODREADS_PATTERN` from `build.py`.
- [x] **Step 4:** Footer countdown (D3). In the first inline script after `<!-- jsonld:end -->`, keep the half that localises `.colophon-buildtime` and delete everything from `var e=document.querySelector('.next-update')` to the end of that IIFE body. Delete the `.next-update` rule from `style.css`.
- [x] **Step 5:** Now-playing script: make `update()` start with `if(document.hidden)return;` and add, after the `setInterval` call, `document.addEventListener('visibilitychange',function(){if(!document.hidden)update();});`.
- [x] **Step 6:** `cmd_favicons` writes into `static/`.
- [x] **Step 7: Test** `TestTemplate.test_every_marker_appears_exactly_once`: for each tag in `build.MARKERS`, the template contains `<!-- {tag}:start -->` once and `<!-- {tag}:end -->` once. And `test_no_goodreads_hidden_block`: `"<!-- goodreads:start -->"` is not in the template. Run; expect pass.
- [x] **Step 8:** Commit: `refactor: move page to templates/, deployables to static/; drop countdown and hidden block`. (The build is broken until Task 6; that is expected inside this PR.)

### Task 5: Last-good store and source resolution

**Files:** Modify `build.py`, `site.toml`, `tests/test_build.py`. Create `tests/fixtures/feeds.json`.

**Interfaces (all in `build.py`):**
- `FEEDS_SCHEMA = 1`
- `SOURCES = ("gravatar", "goodreads-currently-reading", "goodreads-read", "letterboxd", "instapaper", "lastfm")`
- `EMPTY_IS_SUSPICIOUS = frozenset({"goodreads-read", "letterboxd", "instapaper", "lastfm"})`
- `LAST_GOOD_URL`: `os.environ.get("LAST_GOOD_URL")` or `CONFIG["build"]["last_good_url"]`.
- `load_last_good(location: str) -> dict`: if `location` starts with `http`, GET it (timeout 15 s, a descriptive User-Agent); otherwise read it as a local file path. Return the `"sources"` object when the body is JSON, is an object, and has `"schema" == FEEDS_SCHEMA`. In every other case (network error, non-200, HTML body, bad JSON, wrong schema) print a warning and return `{}`. Never raises.
- `slim_gravatar(profile: dict) -> dict`: returns only `display_name`, `job_title`, `company`, `location`, `description`, `avatar_url`, `profile_url`, `links` (each reduced to `label` and `url`), `verified_accounts` (each reduced to `url`), and `email` (from `profile["contact_info"]["email"]`, `""` if absent).
- `resolve_source(name: str, fetch: Optional[Callable[[], Any]], last_good: dict, feeds: FeedStatus, skip_reason: str = "") -> Any`:
  - `fetch is None` → `feeds.skipped(name, skip_reason)`; return `last_good.get(name)`.
  - `fetch()` raises → `feeds.failed(name, exc)`; return `last_good.get(name)`.
  - result is empty, `name in EMPTY_IS_SUSPICIOUS`, and `last_good.get(name)` is non-empty → `feeds.failed(name, ValueError(f"returned 0 items; last good build had {n}"))`; return the last-good value.
  - otherwise → `feeds.ok(name)`; return the result.
- `reuse_enrichment(items: list, previous: Optional[list], key: str, fields: tuple) -> None`: for each item, copy each empty field from the previous item with the same `item[key]` (in place; no-op when `previous` is falsy).
- `write_feeds(path: str, sources: dict) -> None`: writes `{"schema": 1, "generated_at": <UTC ISO>, "sources": {…}}`, omitting sources whose value is `None`.
- Enrichment functions gain a `feeds` parameter and **only look up items that still lack data after `reuse_enrichment`**:
  - `enrich_films_with_tmdb(films, token, feeds)`: status name `tmdb`. No token → `feeds.skipped("tmdb", "TMDB_READ_ACCESS_TOKEN not set")`. Lookups attempted and every one raised → `feeds.failed("tmdb", last_exception)`. At least one lookup completed → `feeds.ok("tmdb")`. Nothing to look up → record nothing.
  - `enrich_goodreads_books(books, feeds)`: same rules, status name `openlibrary`.
  - `enrich_tracks_with_lastfm` is unchanged apart from skipping tracks that already have `album` or `bio`.

`site.toml`: delete `[sources.nowplaying]` (nothing reads it; the Worker URL lives in the template script) and add:

```toml
[build]
# Last good data, republished with every deploy and read at the start of each build so a
# failing source keeps its previous content. The pages.dev host is used because it is not
# behind Bot Fight Mode. Override with the LAST_GOOD_URL env var (URL or local file path).
last_good_url = "https://nicsheehan.pages.dev/feeds.json"
```

`tests/fixtures/feeds.json`: schema 1 with one hand-written item per source, using these shapes: gravatar = the `slim_gravatar` shape; books = `{title, author, rating, cover, large_cover, description, book_id, url}`; films = `{title, year, rating, url, watched, poster, director, synopsis}`; articles = `{title, url, description}`; tracks = `{title, artist, plays, url, album, bio}`. Use `i.gr-assets.com` and `image.tmdb.org` hosts for images.

- [x] **Step 1: Failing tests:**
  - `TestLoadLastGood`: `test_reads_local_fixture` (returns six sources); `test_html_body_returns_empty` (temp file containing `<!DOCTYPE html>…`); `test_wrong_schema_returns_empty` (`{"schema": 99, "sources": {}}`); `test_missing_file_returns_empty`.
  - `TestSlimGravatar.test_only_whitelisted_fields`: input includes `contact_info: {"email": "a@b.c", "cell_phone": "123"}`, `payments`, `user_id`; output keys equal the whitelist exactly, `email == "a@b.c"`, and `"123"` appears nowhere in `json.dumps(output)`.
  - `TestResolveSource`: `test_ok_returns_fresh`; `test_exception_falls_back_and_records_failure`; `test_skipped_uses_last_good`; `test_empty_suspicious_source_falls_back` (`letterboxd` returns `[]`, last good has 5 → last good returned, status `failed`, error mentions `0 items`); `test_empty_currently_reading_is_ok` (returns `[]`, status `ok`); `test_no_last_good_returns_none`.
  - `TestReuseEnrichment.test_copies_missing_fields_by_key` and `test_does_not_overwrite_fresh_values`.
  - `TestEnrichmentStatus`: `test_tmdb_all_lookups_fail_records_failure`; `test_tmdb_skips_already_enriched_films` (fetch stub call count is 0, no status recorded); `test_tmdb_no_token_skipped`.
- [x] **Step 2:** Run; expect failures. Implement. Run; expect pass.
- [x] **Step 3:** Commit: `feat(build): last-good store, source resolution, enrichment reuse and status`.

### Task 6: Render pipeline

**Files:** Modify `build.py`, `tests/test_build.py`.

**Interfaces:**
- Consumes: everything from Tasks 4 and 5.
- Changes: `inject()` raises `RuntimeError(f"marker not found: {label}")` instead of printing a warning.
- Changes: `generate_og_image` returns `False` (and writes nothing) when the avatar download fails.
- Changes: `build_gravatar_links_html` and its caller read `profile["email"]` (the slim shape).
- Removes: `_content_changed`, `_strip_updated_block`, `_og_fingerprint`, `_og_inputs_changed`, `_save_og_hash`, `_next_build_utc`, `OG_HASH_PATH`, `INDEX_PATH`, and the test classes `TestOgImageSkip` and `TestBotCommitSkip`.

`cmd_build()` in this exact order:
1. `last_good = load_last_good(LAST_GOOD_URL)`.
2. Resolve the six sources with `resolve_source`. Skip conditions (`fetch=None`): `gravatar` when `GRAVATAR_API_KEY` is unset (the unauthenticated profile lacks links and email, so last-good is better); `instapaper` when the consumer key or tokens are missing; `lastfm` when its key is unset. The Gravatar fetch is `lambda: slim_gravatar(fetch_gravatar(...))`.
3. For films, read-shelf books and tracks that resolved to a list: `reuse_enrichment` against the last-good list (keys: films `url`, books `book_id`, tracks `url`), then the enrichment function.
4. D8 hard stop: if any name in `SOURCES` resolved to `None`, write `feed-status.json`, print which sources have no data, and `sys.exit(1)`. Do not touch `SITE_DIR` before this point.
5. Render the template: `lang`, then every block in `MARKERS`. The `updated` block is now `<p class="colophon-timestamp"><span class="pulse-dot" aria-hidden="true"></span> Last build: <span class="colophon-buildtime" data-built="{iso}">{human}</span></p>`.
6. Assemble: remove `SITE_DIR`, copy `STATIC_DIR` to it, then write `index.html`, `sitemap.xml` and `feeds.json` into it. Call `generate_og_image(profile, SITE_DIR/og-image.png)`; when it returns `False` the copied fallback stays.
7. Write `feed-status.json` and print the summary line.

- [x] **Step 1: Failing tests** (patch `build.SITE_DIR` and `build.FEED_STATUS_PATH` to a temp dir, patch `build.generate_og_image` to return `False`, patch every `fetch_*` to raise):
  - `TestBuildSmoke.test_renders_from_last_good_when_every_fetch_fails`: `load_last_good` patched to return the fixture's sources. After `cmd_build()`: `index.html` exists, contains the fixture's book title and film title, and does not contain `<!-- build -->`; `feeds.json` `sources` equals the fixture's; `404.html`, `_headers`, `og-image.png` and `sitemap.xml` exist; the six sources are `failed` in `feed-status.json`.
  - `TestBuildSmoke.test_exits_when_a_source_has_no_data`: `load_last_good` returns `{}`; `cmd_build()` raises `SystemExit` with code 1; `SITE_DIR/index.html` does not exist; `feed-status.json` exists.
  - `TestInject.test_missing_marker_raises`.
- [x] **Step 2:** Run; expect failures (Task 7 files `404.html` and `_headers` are also needed; create them first if you prefer, or expect that one assertion to fail until Task 7).
- [x] **Step 3:** Implement. Update the module docstring: sources, usage (`build.py`, `build.py auth`, `build.py favicons`), and the fact that output goes to `_site/`.
- [x] **Step 4:** Run `python3 -m unittest tests.test_build`; expect pass.
- [x] **Step 5:** Commit: `refactor(build): render template into _site/, never write back to the repo`.

### Task 7: Headers, 404 page, CSP check, and the workflow

**Files:**
- Create: `static/_headers`, `static/404.html`, `.github/dependabot.yml`
- Modify: `build.py`, `tests/test_build.py`, `.github/workflows/build.yml` (full rewrite), `.github/workflows/push-detector.yml`, `.github/workflows/worker.yml` (SHA pins), `.gitignore`

`static/_headers` (exact; the CSP is one line):

```
/*
  Content-Security-Policy: default-src 'self'; script-src 'self' 'unsafe-inline' static.cloudflareinsights.com gc.zgo.at; connect-src 'self' now-playing.b-tonic.workers.dev cloudflareinsights.com nicsheehan.goatcounter.com; img-src 'self' data: *.gravatar.com i.gr-assets.com image.tmdb.org; style-src 'self' 'unsafe-inline' fonts.googleapis.com; font-src 'self' fonts.gstatic.com; frame-ancestors 'none'
  X-Frame-Options: DENY
  Strict-Transport-Security: max-age=31536000
  Permissions-Policy: camera=(), microphone=(), geolocation=()

https://nicsheehan.pages.dev/*
  X-Robots-Tag: noindex
```

`static/404.html` (exact; self-contained, no external requests):

```html
<!DOCTYPE html>
<html lang="en-AU">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta name="robots" content="noindex">
  <title>404 | Nicholas Sheehan</title>
  <style>
    body { margin: 0; min-height: 100vh; display: grid; place-items: center; background: #050a14; color: #e2e8f0; font-family: "JetBrains Mono", ui-monospace, monospace; }
    main { padding: 2rem; max-width: 34rem; }
    h1 { font-size: 1rem; color: #3b82f6; letter-spacing: 0.08em; }
    p { color: #64748b; font-size: 0.85rem; }
    a { color: #e2e8f0; }
  </style>
</head>
<body>
  <main>
    <h1>ERR 404 // BLOCK NOT FOUND</h1>
    <p>Nothing is saved at this address.</p>
    <p><a href="/">&rsaquo; Return to main menu</a></p>
  </main>
</body>
</html>
```

**CSP check (in `build.py`):**
- `csp_missing_image_hosts(page_html: str, headers_text: str) -> list`: collect the hosts of every `http(s)` URL in `<img src>`, `data-cover` and `data-poster`; return, sorted and de-duplicated, those not permitted by the `img-src` directive in `headers_text` (exact host match, or `*.example.com` matching any subdomain).
- In `cmd_build`, after rendering: a non-empty result → `feeds.failed("csp", ValueError("image hosts not in CSP img-src: " + ", ".join(hosts)))`; empty → `feeds.ok("csp")`. The build continues either way; the alert issue is the signal.
- Tests `TestCspCheck`: `test_allowed_hosts_pass` (`i.gr-assets.com`, `image.tmdb.org`, `0.gravatar.com` against the real `static/_headers` → `[]`); `test_unknown_host_reported` (`https://m.media-amazon.com/x.jpg` in a `data-cover` → `["m.media-amazon.com"]`).

**`.github/workflows/build.yml`** (complete replacement; replace each `@<tag>` with `@<sha> # <tag>` as described below):

```yaml
name: Build & Deploy

on:
  schedule:
    # 19:17 UTC = 6:17am AEDT / 5:17am AEST. Off the hour on purpose; GitHub's scheduler
    # is best-effort and can still start hours late.
    - cron: "17 19 * * *"
  push:
    branches: [main]
    paths-ignore: ['docs/**', '*.md']
  # No path filter here: the ruleset requires this job on every PR.
  pull_request:
  workflow_dispatch:

concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: true

permissions:
  contents: read

jobs:
  build:
    runs-on: ubuntu-latest
    outputs:
      feed_status: ${{ steps.feed_status.outputs.json }}
    steps:
      - uses: actions/checkout@v6.0.2

      - uses: actions/setup-python@v6.2.0
        with:
          python-version: "3.12"
          cache: pip

      - uses: actions/setup-node@v6
        with:
          node-version: 24
          cache: npm

      - name: Install dependencies
        run: |
          pip install -r requirements.txt
          npm ci

      - name: Unit tests
        run: |
          python -m unittest tests.test_build
          npm test

      - name: Build site
        env:
          GRAVATAR_API_KEY: ${{ secrets.GRAVATAR_API_KEY }}
          LASTFM_API_KEY: ${{ secrets.LASTFM_API_KEY }}
          TMDB_READ_ACCESS_TOKEN: ${{ secrets.TMDB_READ_ACCESS_TOKEN }}
          INSTAPAPER_CONSUMER_KEY: ${{ secrets.INSTAPAPER_CONSUMER_KEY }}
          INSTAPAPER_CONSUMER_SECRET: ${{ secrets.INSTAPAPER_CONSUMER_SECRET }}
          INSTAPAPER_OAUTH_TOKEN: ${{ secrets.INSTAPAPER_OAUTH_TOKEN }}
          INSTAPAPER_OAUTH_TOKEN_SECRET: ${{ secrets.INSTAPAPER_OAUTH_TOKEN_SECRET }}
        run: python build.py

      - name: Export feed status
        id: feed_status
        if: always() && hashFiles('feed-status.json') != ''
        run: echo "json=$(python -c 'import json; print(json.dumps(json.load(open("feed-status.json"))))')" >> "$GITHUB_OUTPUT"

      - name: Lint HTML and CSS
        run: |
          npm run lint:html
          npm run lint:css

      # Production from main; a preview per same-repo PR. Never from forks, Dependabot
      # (no secrets), or a manual run on another branch.
      - name: Deploy to Cloudflare Pages
        id: deploy
        if: >-
          github.ref == 'refs/heads/main' ||
          (github.event_name == 'pull_request' &&
           github.event.pull_request.head.repo.full_name == github.repository &&
           github.actor != 'dependabot[bot]')
        uses: cloudflare/wrangler-action@v3
        with:
          apiToken: ${{ secrets.CLOUDFLARE_API_TOKEN }}
          accountId: ${{ secrets.CLOUDFLARE_ACCOUNT_ID }}
          command: pages deploy _site --project-name=nicsheehan --branch=${{ github.event_name == 'pull_request' && format('pr-{0}', github.event.number) || 'main' }}

      - name: Preview URL
        if: github.event_name == 'pull_request' && steps.deploy.outcome == 'success'
        run: echo "Preview: https://pr-${{ github.event.number }}.nicsheehan.pages.dev" >> "$GITHUB_STEP_SUMMARY"

  # One GitHub issue per failing source: opened, updated, closed on recovery.
  # always(): a build that stops because a source has no data must still raise its alert.
  feed-alerts:
    needs: build
    if: always() && github.ref == 'refs/heads/main' && github.event_name != 'pull_request' && needs.build.outputs.feed_status != ''
    runs-on: ubuntu-latest
    permissions:
      contents: read
      issues: write
    steps:
      - uses: actions/checkout@v6.0.2
        with:
          sparse-checkout: .github/scripts

      - name: Sync feed failure issues
        uses: actions/github-script@v9.0.0
        env:
          FEED_STATUS: ${{ needs.build.outputs.feed_status }}
        with:
          script: |
            const feedAlerts = require('./.github/scripts/feed-alerts.js');
            await feedAlerts({ github, context, core }, JSON.parse(process.env.FEED_STATUS));
```

**SHA pins.** For every `uses:` line in all three workflows: find the latest release tag with `gh release list --repo <owner>/<repo> --limit 3`, resolve it with `gh api repos/<owner>/<repo>/commits/<tag> --jq .sha`, and write `uses: <owner>/<repo>@<sha> # <tag>`.

**`push-detector.yml`:** the job condition becomes `${{ !startsWith(github.event.head_commit.message, 'Merge pull request') }}` (no bot pushes to `main` any more), and `actions/github-script` gets the same pin as above.

**`.github/dependabot.yml`:**

```yaml
version: 2
updates:
  - package-ecosystem: github-actions
    directory: /
    schedule:
      interval: monthly
    groups:
      actions:
        patterns: ["*"]
```

**`.gitignore`:** no change needed for `_site/`, `node_modules/`, `feed-status.json` (already listed).

- [x] **Step 1:** Create `static/_headers` and `static/404.html`.
- [x] **Step 2:** CSP check: failing tests, implement, pass.
- [x] **Step 3:** Replace `build.yml`; update `push-detector.yml` and `worker.yml`; add `dependabot.yml`; apply SHA pins.
- [x] **Step 4:** Minimal doc truth-fixes only: README "Running locally" now says output is in `_site/`; remove statements about the bot committing `index.html`. Leave the rest for PR C.
- [x] **Step 5:** Commit: `feat: headers and 404 in repo, single-job CI with PR previews, pinned actions`.

### Task 8: Verify and ship PR B

- [x] **Step 1: Local.** The live `feeds.json` does not exist yet, so point at the fixture: `LAST_GOOD_URL=tests/fixtures/feeds.json python3 build.py`, then `python3 -m unittest tests.test_build && npm test && npm run lint:html && npm run lint:css`. All exit 0. Open `_site/index.html` in the built-in browser and confirm the layout matches production apart from the missing countdown.
- [x] **Step 2:** With the owner's approval, push and open a PR `feat/restructure` → `main`. This is the first run of the new workflow; CI has real secrets, so every source fetches fresh.
- [x] **Step 3: Preview checks** on `https://pr-<N>.nicsheehan.pages.dev`:
  - Page renders with all four panels and both status strips; the now-playing strip appears (proves Worker CORS for previews).
  - `curl -sI <preview>/ | grep -i "content-security-policy\|strict-transport\|x-frame-options"` shows all three, with `X-Frame-Options: DENY`.
  - `curl -s -o /dev/null -w "%{http_code}" <preview>/nope` prints `404`.
  - `curl -s <preview>/feeds.json | python3 -c "import json,sys; d=json.load(sys.stdin); print(d['schema'], sorted(d['sources']))"` prints `1` and the six source names.
  - `curl -s <preview>/feeds.json | grep -c contact_info` prints `0`.
  - Browser console shows no CSP violations.
- [x] **Step 3b: (owner) Turn off Cloudflare Pages Git deployments before merging.** The Pages project `nicsheehan` also has Cloudflare's own Git integration (the "Cloudflare Pages" check from the `cloudflare-workers-and-pages` app). That integration deploys the repo root, not `_site/`: after this PR, every merge to `main` would publish a site with no homepage until the wrangler deploy lands. A docs-only merge (skipped by `paths-ignore`) would leave production broken until the next daily build, and D8 would not hold. In the dashboard, go to project `nicsheehan` → Settings → Builds / Branch control: set automatic production deployments to off and preview deployments to "None". Verify: the next commit pushed to the PR branch gets no "Cloudflare Pages" check (`gh api repos/nicholas-sheehan/personal-website/commits/<sha>/check-runs --jq '.check_runs[].name'`). **Merge is blocked until this passes.**
- [x] **Step 4:** Merge (merge commit). Confirm the production run is green, then repeat the Step 3 checks against `https://www.nicsheehan.com` (the old Cloudflare rule still overrides CSP and `X-Frame-Options` on `www` until Task 9; HSTS and the 404 should already work). Confirm `curl -sI https://nicsheehan.pages.dev/ | grep -i x-robots-tag` shows `noindex`, that `curl -s -o /dev/null -w "%{http_code}" https://www.nicsheehan.com/build.py` prints `404` (the repo root is not served), and that the merge commit has no "Cloudflare Pages" check. *(Correction, 2026-11-30: this last check was wrong. Cloudflare reports the wrangler upload back to the commit as a "Cloudflare Pages" check, so the check is expected on `main` commits; the real test is that its preview URL serves `_site/`, i.e. `/build.py` returns 404.)*
- [x] **Step 5:** Trigger "Run workflow" on `main` once more and confirm in the log that the build loaded last-good data from `feeds.json` without a warning and that `feed-alerts` ran.

---

# Cutover

### Task 9: Retire the old machinery

Do this only after PR B is merged **and** one scheduled run has succeeded on the new pipeline. Every item changes account, repository or DNS-side settings: state what you are about to do and get the owner's yes for each group. Items marked (owner) are dashboard steps for the owner.

- [x] **Secrets:** `gh secret delete BOT_DEPLOY_KEY`, `gh secret delete BOT_GPG_KEY`, `gh secret delete TMDB_API_KEY`.
- [x] **(owner) Keys:** repo Settings → Deploy keys: delete the bot key. GitHub account → SSH and GPG keys: delete the bot's GPG key.
- [x] **(owner) Ruleset "Protect main":** remove the Deploy key bypass actor; add a required status check named `build`. Verify: `gh api repos/nicholas-sheehan/personal-website/rulesets/13898902 --jq '{bypass: .bypass_actors, rules: [.rules[].type]}'` lists no `DeployKey` and includes `required_status_checks`.
- [x] **Old ruleset:** `gh api -X DELETE repos/nicholas-sheehan/personal-website/rulesets/13350368` (the disabled one named "main").
- [x] **(owner) Cloudflare:** delete the "Security headers" Transform Rule. Verify: `curl -sI https://www.nicsheehan.com/ | grep -i "x-frame-options"` now prints `DENY`, and the CSP `img-src` no longer lists `letterboxd.com`.
- [x] **Repo security:**
  - `gh api -X PATCH repos/nicholas-sheehan/personal-website -f 'security_and_analysis[secret_scanning][status]=enabled' -f 'security_and_analysis[secret_scanning_push_protection][status]=enabled'`
  - `gh api -X PUT repos/nicholas-sheehan/personal-website/vulnerability-alerts`
  - `gh api -X PUT repos/nicholas-sheehan/personal-website/automated-security-fixes`
  - `gh api -X PATCH repos/nicholas-sheehan/personal-website -F delete_branch_on_merge=true`
- [x] **Branches:** `git push origin --delete staging`; locally `git branch -D staging dev/cloudflare-pages-migration feat/assign-feed-alerts`.
- [x] **Local leftovers (ask first):** drop the stash "2026-03-22 variable-font experiment" or keep it as a roadmap item; remove the empty `.worktrees/`; move the two Mac mini plans out of `.claude/plans/` (they belong to another project).

---

# PR C: docs

Branch `docs/consolidate` from `main` after the cutover.

### Task 10: One home per fact

**Ownership table** (this table also goes into the docs-update skill):

| File | Owns | Cap |
|------|------|-----|
| `README.md` | What the site is; content-sources table; the only secrets table; run, test and preview commands; repo layout | 90 lines |
| `docs/architecture.md` | Diagram; key decisions (build-time content, `feeds.json` fallback, hard stop, Worker); monitoring table; one paragraph saying headers live in `static/_headers` | 70 lines |
| `docs/pipeline.md` | Branch → PR preview → `main`; what the CI job does; the schedule and its best-effort caveat | 45 lines |
| `docs/roadmap.md` | Open items and "Decided against" only | 30 lines |
| `docs/changelog.md` | History: one line per iteration or batch (date, what shipped, PR number) | 50 lines |
| `CLAUDE.md` | Rules and pointers for agents | 35 lines |

Never written in any doc: test counts, action version numbers, line numbers, or the CSP directive list (the `_headers` file is the source).

- [x] **Step 1:** `mkdir docs/plans/archive && git mv docs/plans/2026-0*.md docs/plans/archive/`. This plan and `2026-11-29-feed-failure-alerts.md` move too once PR C is otherwise complete.
- [x] **Step 2:** Create `docs/changelog.md` by condensing `docs/roadmap.md` (iterations 1–14, batches A–D, Goodreads fix, feed alerts, this restructure).
- [x] **Step 3:** Rewrite `docs/roadmap.md`. Open items: boot-sequence skip on repeat visits (front end); self-hosting JetBrains Mono (removes two CSP origins); the variable-font experiment if the stash was kept. Decided against (add): Iteration 15 Data Explorer (dropped 2026-11-29); Worker KV caching (in-memory cache used); committing build output; a long-lived `staging` branch. Keep the three existing "decided against" entries.
- [x] **Step 4:** Rewrite `docs/pipeline.md` and `docs/architecture.md` to the new flow. `docs/architecture.md` states that the Pages project's Git auto-deployments are disabled and that wrangler from CI is the only deploy path. Update both Mermaid diagrams (remove "committed back to repo" and staging; add `feeds.json` and PR previews).
- [x] **Step 5:** Rewrite `README.md`. Secrets table lists exactly the secrets referenced in the workflows. "When does the site update" says daily, early morning Melbourne time, start time not guaranteed.
- [x] **Step 6: Verify:** `grep -rn "staging\|BOT_DEPLOY_KEY\|BOT_GPG_KEY\|TMDB_API_KEY\|html5validator\|skip ci\|Twitter\|\[worker\]\|og-image-hash" README.md docs/*.md CLAUDE.md` returns matches only in `docs/changelog.md` and `docs/roadmap.md`. `wc -l` shows every file within its cap. Every `docs/plans/…` path mentioned in a doc exists.
- [x] **Step 7:** Commit: `docs: one home per fact; changelog split from roadmap; plans archived`.

### Task 11: Agent instructions and memory

**Files:** `CLAUDE.md`, `.gitignore`, `.claude/skills/docs-update/SKILL.md`, and (outside the repo) `~/.claude/projects/-Users-nicholassheehan-Documents-Claude-Files-Personal-website/memory/`.

- [x] **Step 1:** In `.gitignore`, replace the `CLAUDE.md` and `.claude/` lines with `.claude/settings.local.json` and `.claude/plans/` (D7).
- [x] **Step 2:** Replace `CLAUDE.md` with:

```markdown
# nicsheehan.com: agent instructions

Static personal site. `build.py` fetches the feeds, renders `templates/index.html` and `static/` into `_site/`, and CI deploys that to Cloudflare Pages. Nothing built is committed.

- How it works: `docs/architecture.md`
- How changes ship: `docs/pipeline.md`
- Sources, secrets, commands: `README.md`

## Rules
- Never push to `main`. Branch, open a PR, check `pr-<N>.nicsheehan.pages.dev`, merge with a merge commit.
- Show the diff and wait for approval before committing or pushing. Batch commits; push when the PR is ready.
- Feed content is never edited by hand. Change the source service or `build.py`.
- A new external origin (browser-called API, CDN, font, image host) needs the CSP in `static/_headers` updated in the same PR.
- Python must run on 3.9 (local) and 3.12 (CI).
- Before a PR: `python3 -m unittest tests.test_build && npm test && python3 build.py && npm run lint:html && npm run lint:css`
- Docs: each fact has one home (see the docs-update skill). Update docs in the same commit as the code.

## Design
- Y2K / PS2 memory card. Dark only. JetBrains Mono only. Background `#050a14`, panel `#0d1520`.
- Panel colours: books `#22c55e`, films `#f59e0b`, music `#a855f7`, articles `#3b82f6`.
- Visual or front-end changes: have the frontend-designer agent review the approach before coding. Build, CI and docs changes need no design review.
```

- [x] **Step 3:** Rewrite the docs-update skill around the Task 10 ownership table: for each file, the question "did this change make anything here false?", plus the "never written in any doc" list. Remove the MEMORY.md section.
- [x] **Step 4:** Cut `MEMORY.md` to an index of at most 25 lines: the three feedback files; the owner's preferences (learning project, default to best practice; plans go in `docs/plans/`; designer review for front-end work only; plans should be executable by Opus or Sonnet); and facts that live outside the repo (Cloudflare dashboard: Bot Fight Mode and notifications; UptimeRobot monitors; commits signed through the 1Password SSH agent; `gh` at `/opt/homebrew/bin/gh`). Delete `patterns.md` if nothing in it is still true and not already in `CLAUDE.md`.
- [x] **Step 5:** `git mv` this plan and the feed-alerts plan into `docs/plans/archive/`. Commit: `docs: commit agent instructions and skills; slim memory index`. Open the PR, check the preview deploy is green, merge.

## Done means

Checked 2026-11-30 (the PR preview item is confirmed again on the docs PR itself).

- [x] `git log origin/main --author="github-actions"` shows no commits after PR B. Last bot commit `c4ce55e` (2026-11-29 08:24 UTC) predates the PR B merge `41747fe`.
- [x] `gh secret list` shows no `BOT_*` or `TMDB_API_KEY` (only the nine secrets the workflows reference).
- [x] A PR shows a `build` check and a working `pr-<N>` preview with CSP and HSTS (PR #19 preview checked in Task 8; the ruleset requires `build`).
- [x] An unknown URL returns 404 (`www.nicsheehan.com/nope` prints 404); `feeds.json` is served (schema 1, six sources); the footer shows the time of the latest build (`data-built="2026-11-30T01:22:59Z"`, the first scheduled run).
- [x] A failing source opens a `feed-failure` issue and the panel keeps its last good content (covered by `tests/feed-alerts.test.js` and `TestBuildSmoke`; no live failure has occurred since the cutover).
- [x] The docs pass the Task 10 Step 6 checks.
