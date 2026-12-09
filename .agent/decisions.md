# decisions nina-scheduler-ui

## Reuse candidates
| Need | Candidate | Verdict |
|---|---|---|
| UI | tkinter (stdlib) | CHOSEN: user already has Python and a tkinter folder; no new dependency |
| SQLite | sqlite3 (stdlib) | CHOSEN |
| NINA profile / target parsing | xml.etree + json (stdlib) | CHOSEN over the user's xmltodict/yaml: no dependency |

## Decisions
- 2026-12-06 — Goals are exposure counts (exposureplan.desired); hours are derived — the plugin has no time goal.
- 2026-12-06 — Active = target.active, not project.state (the user's accepted-update script owns state).
- 2026-12-07 — HDR / per-target exposure override dropped at the user's request.
- 2026-12-08 — One project per target; dither on exposure templates (plugin supports Dither After Every per template). Majority wins on conflicts; effective dither checked before and after.
- 2026-12-08 — merge_projects.py is dry-run by default, prints the exact SQL, backs up, verifies before commit.
- 2026-12-08 — App config in %LocalAppData%\nina-scheduler-ui\config.json (separate from state.json), only what the user asked for: scheduler DB path, NINA profiles folder, per-profile enabled. Backup/state/name/folder/filter-order extras were removed at the user's request; ask before adding options.
- 2026-12-08 — No backups anywhere (UI, sync, guid fill, merge script): the user never asked for them and said to remove all of them.
- 2026-12-08 — merge_projects.py removed: it was a one-time migration and the user no longer needs it (still in git history).
- 2026-12-08 — Standards audit applied (Findings-standards.md/json). Dev dependencies added per the user's standards (dev extras only, runtime stays stdlib-only): pytest, pytest-cov, black, flake8, mypy, xenon. pytest-mock and mutmut from the template were left out: tests use unittest.mock and no mutation run was asked for. `make check` = black, flake8, mypy, xenon, pytest, coverage >= 80 %.
- 2026-12-08 — Deviations kept to preserve behaviour or fit the platform: (1) `--scale` / NINA_SCHEDULER_UI_SCALE are absolute (1.5 = 150 % of 96 DPI), not the standard's relative multiplier, because on Windows a DPI-aware Tk already sizes fonts from the real DPI and a relative factor would double-scale. (2) On Windows the pixel factor is Tk's own scaling / (96/72); the screen-mm method of the standard is used only on other platforms. (3) Treeview row height is not scaled (Tk derives it from the font; unchanged at 100 %). (4) `--dryrun` Save/Sync/guid fill return `[DRYRUN] Would ...` lines and clear the staged edits as a real save would, so the list shows the unchanged database afterwards. (5) CI runs the quality workflow with the complexity check too and the test workflow under xvfb-run on ubuntu 3.13 (template says 3.14; since moved to 3.14).
- 2026-12-08 — Sync/Settings dialogs construct and show themselves; `_utest=True` skips `wait_visibility`/`grab_set` as the tkinter testing standard describes. The controller accepts an injected root so GUI tests share one Tk per module.
- 2026-12-08 — Fixed along the way: a scheduler database that is not an SQLite file raised an uncaught sqlite3.DatabaseError (now RuntimeError, reported by the start-up and Settings error paths).
- 2026-12-09 — Second standards audit applied. Deviations kept on purpose: (1) config.json is created with defaults on first run (common/local-config-split.md says never auto-create); it holds only machine paths, so the file is disposable. (2) config.json has no format version and no .bad backup: an unusable file stops start-up with a message naming it and is never overwritten. (3) `test-complexity` (xenon) is not part of `make check`, as build/makefile.md says; the quality workflow runs it. (4) docs/ screenshots are excluded from the reachability check (indexed in docs/README.md).
- 2026-12-09 — Python moved from 3.13 to 3.14 (requires-python, black, mypy, workflows, README) to match the standards; 3.13 had only been the interpreter first used, with no technical reason.
