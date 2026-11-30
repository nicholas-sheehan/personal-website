# Development Pipeline

`main` is production. Everything else is a short-lived branch that reaches `main` through a pull request. Nothing is committed back by CI.

```mermaid
flowchart TD
    FB[Feature branch] --> LP[Local checks\nunit tests · build · lint]
    LP --> PR[Open pull request]
    PR --> CI1[CI: build job\nreal feeds · tests · lint]
    CI1 --> PV[Preview deploy\npr-N.nicsheehan.pages.dev]
    PV -->|looks right| M[Merge commit]
    M --> CI2[CI on main: build + deploy]
    CI2 --> PROD[www.nicsheehan.com]
    SCH[Daily schedule · manual run] --> CI2
    PV -->|needs fixes| FB
```

## Before opening a PR

```bash
python3 -m unittest tests.test_build && npm test && python3 build.py && npm run lint:html && npm run lint:css
```

`python3 build.py` without API keys falls back to the last good data on the live site; open `_site/index.html` directly in a browser.

## Pull requests

The `build` check is required by the repository ruleset. Admins can bypass the ruleset, but do not. Merge with a **merge commit**. Merged branches are deleted automatically.

Same-repo PRs deploy a preview to `https://pr-<N>.nicsheehan.pages.dev` (the URL is in the run summary). Forks and Dependabot have no secrets, so their builds run on last-good data and do not deploy.

## What the `build` job does

1. Install Python and npm dependencies; run the Python and Node unit tests.
2. `python3 build.py`: fetch, fall back per source, render into `_site/`. Exits 1, deploying nothing, if a source has no data at all.
3. Lint the built HTML (`html-validate`) and `style.css` (Stylelint).
4. Deploy `_site/` with wrangler: production from `main`, a preview for same-repo PRs.

The `feed-alerts` job runs on `main` and manual runs only, and turns `feed-status.json` into `feed-failure` issues. The Worker has its own workflow (`worker.yml`), triggered by changes under `worker/`.

## Schedule

The site rebuilds daily, early morning Melbourne time, on every push to `main` (except docs-only changes), and on demand from the Actions tab. The cron is in `.github/workflows/build.yml`. GitHub's scheduler is best-effort: the daily start time is not guaranteed and has been hours late.

`push-detector.yml` opens an issue if a push to `main` is not a PR merge. Actions are pinned to commit SHAs; Dependabot opens one grouped Actions PR a month.
