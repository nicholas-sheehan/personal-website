# Changelog

One line per iteration or batch. Newest last. What is still open lives in [roadmap.md](roadmap.md).

| Date | What shipped |
|------|--------------|
| 2026-02-19 | Iteration 1: housekeeping. Dropped `twitter:*` tags, `site.toml` docstring, deduplicated JSON-LD `sameAs`, `<html lang>` from config, sitemap `lastmod` |
| 2026-02-19 | Iteration 2: build resilience. Per-feed try/except, pip cache, Instapaper tracking-param stripping |
| 2026-02-19 | Iteration 3: accessibility. Skip-to-content link, contrast fixes |
| 2026-02-21 | Iteration 4: Y2K / PS2 memory-card redesign. Dark only, JetBrains Mono, coloured panels, Last.fm music panel, light mode removed |
| 2026-02-22 | Iteration 5: currently-reading strip, section headings link to sources, footer pulse dot |
| 2026-02-22 | Iteration 6: title truncation, nav cleanup, book star ratings, footer timestamp localised in browser |
| 2026-02-22 | Iteration 7: favicon and OG image redesign, bundled JetBrains Mono for Pillow |
| 2026-02-28 | Iteration 8: randomised boot sequence, Snake easter egg (type SNAKE) |
| 2026-02-28 | Iteration 9: item detail modal, TMDB film posters, directors and synopses |
| 2026-03-03 | Iteration 10: higher-res book covers (finished date and review text later lost to the Goodreads change) |
| 2026-03-05 | Iteration 11: warm-up animation, modal navigation and hierarchy, Last.fm footer link |
| 2026-03-10 | Iteration 12: now-playing strip backed by a Cloudflare Worker |
| 2026-03-10 | Iteration 13: now-reading and now-playing strips side by side on desktop |
| 2026-03-11 | Iteration 14: typography, panel order, modal labels, clickable now-playing track |
| 2026-03-13 | DNS moved to Cloudflare; hosting moved from GitHub Pages to Cloudflare Pages via wrangler |
| 2026-03-14 | Batch A: CI concurrency, wrangler deploys, HTML validation, TMDB bearer auth, first unit tests |
| 2026-03-14 | Batch B: Bot Fight Mode, security headers, Cloudflare notifications, UptimeRobot monitors |
| 2026-03-15 | Batch C: Stylelint in CI, build and CI requirements split |
| 2026-03-21 | Batch D: Actions on Node 24, SSH commit signing, direct-push detector, bot commit signing |
| 2026-11-29 | Goodreads fix (PR #15): shelf RSS retired by Goodreads, now read from public pages; Open Library synopses |
| 2026-11-29 | Feed-failure alerts (PR #16, #17): one `feed-failure` GitHub issue per failing source, assigned to the owner |
| 2026-11-29 | Set-and-forget restructure (PR #18, #19 and the docs PR): Worker hardening and own workflow, `html-validate`, `templates/` + `static/` rendered into `_site/` and never committed, last-good fallback via `feeds.json`, hard stop when a source has no data, per-PR previews instead of `staging`, headers and 404 in the repo, SHA-pinned Actions with Dependabot, bot keys and `staging` retired, docs consolidated |

Decided against and open items: see [roadmap.md](roadmap.md).
