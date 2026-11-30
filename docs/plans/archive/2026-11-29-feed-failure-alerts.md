# Feed failure alerts — plan

**Date:** 2026-11-29
**Why:** Goodreads retired shelf RSS on ~2026-10-28. `build.py` caught the 404, printed a warning and kept the old content, so CI stayed green and the Books panel froze for a month unnoticed. Graceful fallback is right for the *site*; it's wrong for *visibility*.

## Design

1. **`build.py` records an outcome per source** — `ok`, `failed` (with error text) or `skipped` (not configured) — and writes `feed-status.json` at the end of every build. Sources: `gravatar`, `goodreads-currently-reading`, `goodreads-read`, `letterboxd`, `instapaper`, `lastfm`.
   - Error text is **redacted** (secret env var values replaced with `***`) and truncated before it's written — the repo is public, so issue bodies are public.
   - The build still exits 0 on source failure (unchanged): one flaky API must not block a deploy.
   - Partial enrichment failures (TMDB, Open Library, Last.fm `track.getInfo`) are out of scope — the panel still updates, just with less detail.
2. **New `feed-alerts` job in `build.yml`** — `needs: build`, runs on `main` only (staging would duplicate issues), `permissions: issues: write` scoped to that job only.
   - Reads `feed-status.json` via a build job output.
   - Per source, finds an open issue labelled `feed-failure` whose title is `Feed failing: <source>`:
     - `failed` + no issue → create (label created on first use).
     - `failed` + issue → update body (first seen, last seen, failed-run count, latest error, run link). No daily comment spam.
     - `ok` + issue → comment "Recovered in run …" and close.
     - `skipped` → no action.
3. **Tests** for status recording, redaction, truncation and JSON output.

## Not doing
- Failing the build on source errors (noisy; blocks deploys on a flaky API).
- Email/Slack — GitHub already notifies on new issues.
