# Roadmap

Open items and decisions only. What has shipped is in [changelog.md](changelog.md).

## Open

- [ ] **Boot sequence: skip on repeat visits.** A `sessionStorage` flag so the boot overlay is skipped for returning visitors; removes about 2.4 to 3.2 s of artificial LCP delay on repeat loads. Front end, so it gets a designer review.
- [ ] **Self-host JetBrains Mono.** Removes `fonts.googleapis.com` and `fonts.gstatic.com` from the CSP in `static/_headers` and a render-blocking third-party request.
- [ ] **Delete the old Git-integration deployment alias** `feat-restructure.nicsheehan.pages.dev` (owner, Cloudflare dashboard). It serves the repo root, not `_site/`. Harmless but untidy.

## Decided against

- **Iteration 15, Data Explorer mode** (dropped 2026-11-29). The goal is a set-and-forget site, not new data features.
- **Worker KV caching for now-playing.** The Worker's 20 s in-memory cache is enough.
- **Committing build output** (the old bot-commit flow). It needed a deploy key, GPG signing, a ruleset bypass and rebase rules; `_site/` is now built and deployed without touching the repo.
- **A long-lived `staging` branch.** Every PR gets a preview at `pr-<N>.nicsheehan.pages.dev` instead.
- Separate `twitter_title` / `twitter_description` in `site.toml`: they would always match `site.title` / `site.description`.
- JSON-LD fields in `site.toml`: they correctly come from Gravatar, the single source of truth.
- Ruleset bypass alerting: `repository_ruleset_bypass` is not a workflow trigger, and polling the audit log is too much machinery for a solo project. With the bypass actor gone it no longer matters.
- Requiring two PR approvers: four-eyes needs a second human. Revisit if there are collaborators.
