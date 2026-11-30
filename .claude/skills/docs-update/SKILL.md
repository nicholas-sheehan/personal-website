---
name: docs-update
description: Use after completing any iteration, batch of dev improvements, or significant change on nicsheehan.com, before committing. Says which doc owns which fact and what to check, so each fact is written once and docs ship in the same commit as the code.
---

# Project Docs Update

Each fact has exactly one home. For every file below, ask: **did this change make anything in it false?** If yes, fix it in the same commit as the code. If a fact belongs in a file that already covers it, link there instead of repeating it.

## Ownership

| File | Owns | Cap |
|------|------|-----|
| `README.md` | What the site is; content-sources table; the only secrets table; run, test and preview commands; repo layout | 90 lines |
| `docs/architecture.md` | Diagram; key decisions (build-time content, `feeds.json` fallback, hard stop, Worker); monitoring table; one paragraph saying headers live in `static/_headers` | 70 lines |
| `docs/pipeline.md` | Branch → PR preview → `main`; what the CI job does; the schedule and its best-effort caveat | 45 lines |
| `docs/roadmap.md` | Open items and "Decided against" only | 30 lines |
| `docs/changelog.md` | History: one line per iteration or batch (date, what shipped, PR number) | 50 lines |
| `CLAUDE.md` | Rules and pointers for agents | 35 lines |

Plans and design specs live in `docs/plans/` as `YYYY-MM-DD-<topic>.md` (add `-design` for specs, `iteration-N-` where applicable). Finished plans move to `docs/plans/archive/`. They are not updated after the work.

## Checklist

1. **Changelog:** add one line for what shipped (date, summary, PR number).
2. **Roadmap:** remove items that are done; add new open items or "Decided against" entries.
3. **Architecture:** update the diagram and key decisions if sources, build steps, hosting or the Worker changed.
4. **Pipeline:** update if CI jobs, the schedule, branch protection or the PR flow changed.
5. **README:** sources table for new or removed sources; the secrets table must list exactly the secrets the workflows reference; commands if setup changed.
6. **`build.py` docstring and comments:** source list, usage and env vars still true.
7. **Comments in touched files:** workflow step names, template markers and CSS section comments still describe what is there.
8. **`CLAUDE.md`:** only if a rule changed.

## Never written in any doc

Test counts, action version numbers, line numbers, or the CSP directive list. The code, the workflows and `static/_headers` are the source.

## Before committing

```bash
grep -rn "staging\|BOT_DEPLOY_KEY\|BOT_GPG_KEY\|TMDB_API_KEY\|html5validator\|skip ci\|Twitter\|\[worker\]\|og-image-hash" README.md docs/*.md CLAUDE.md
wc -l README.md CLAUDE.md docs/*.md
```

Matches may appear only in `docs/changelog.md` and `docs/roadmap.md`, and every file must be within its cap. Every `docs/plans/...` path mentioned in a doc must exist.

## Conventions

- Past tense for shipped work, present tense for open items. Dates as `YYYY-MM-DD`.
- Keep Mermaid diagrams as the main content of architecture and pipeline; prose is secondary.
- One commit for code and its docs. Commit message: `docs: <what changed>` when docs only.
- Memory (`~/.claude/projects/.../memory/`) is for context not derivable from the repo: owner preferences and facts outside the repo. Never copy repo facts into it.
