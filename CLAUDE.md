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
