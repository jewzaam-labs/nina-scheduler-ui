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
