# nina-scheduler-ui

Tkinter app (stdlib only, Python 3.8+) to manage NINA Target Scheduler targets by **exposure count** and **hide** them.

    py app.py [--config PATH] [--db PATH] [--nina-profiles PATH] [--force]

Locations and profile settings are in the config file (see Config below). The UI expects the merged layout (one project per target, see `merge_projects.py`).

- Top grid = one summary row per target: **Active** checkbox, Prio, Progress (share of desired exposure time accepted; `n/a` with nothing desired, green `✓ 100%` when complete), Hours desired, Hours remaining. Untick Active to disable a target in the scheduler (`target.active=0`, nothing deleted; `project.state` is untouched). "show inactive" lists them again, greyed.
- Select a target; the panel below has one row per filter (with its exposure length): Progress, Images (Desired, Remaining) and Hours (Desired, Remaining). **White boxes are editable** (Images > Desired, prefilled with 0 when there is no plan yet); everything else is calculated text. Numbers are right-justified. Enter moves to the next box; Enter in the grid starts at the first. Filters that cannot get a plan for this target are not listed.
- Changed targets are highlighted yellow and an "Unsaved changes" tag appears next to Save; Save and Discard are disabled until something changed. **Reload** (F5) re-reads the database (after the NINA import script ran, for example).
- Nothing is written until **Save**: one transaction, a backup copy first (`schedulerdb-ui-backups\`, last 20), bumps your `db_changes` counter. Refuses to save on an unverified `user_version` (only 23 verified; `--force`).
- Only projects in state 0/1 are listed. A count for a filter with no plan yet creates one (`exposure=-1`, default exposure from the template) on the target's project.
- Not included: priority/rule-weight editing (shown read-only), rename, drop, creating targets (still `scheduledb-update-targets`), accepted counts (still `scheduledb-update-accepted`).

## Sync from NINA
**Sync from NINA...** (toolbar) replaces `scheduledb-update-targets.py` for the selected profile. It reads that NINA profile's `SequencerTargetsFolder` (profile found by the `Id` inside the `.profile` file; default folder `%LocalAppData%\NINA\Profiles`, `--nina-profiles PATH` overrides) and lists, with tick boxes:
- **New target** (ticked): creates one project named after the target (a mosaic's panels share one project, named without the ` Panel n` suffix), created Active with a guid and your standard rule weights, plus the active target. The project copies the profile's most recent project (minimum altitude, horizon etc.), priority 0. Dither lives on the exposure templates, so there is no per-group project any more.
- **Coordinates changed** (ticked): RA, Dec and rotation are updated.
- **Not in NINA** (unticked): active in the scheduler but absent from the folder; tick to make it inactive. Nothing is ever deleted.

If no `.profile` file with that id is found (or its targets folder is missing) you are offered a folder picker for the `Targets` folder instead. Names are matched ignoring quote characters and case, and new names have quotes stripped, as your script did. Applying writes immediately (backup first, one transaction); save or discard pending count edits first. **Fill N missing guids** gives every row without a guid a new one (what the plugin's own migration did once at schema 22); backup first.

## Config
`%LocalAppData%\nina-scheduler-ui\config.json` (created with defaults on first start; `--config PATH` to use another; `--db` / `--nina-profiles` override for one run). Edit it in the app: **Settings...**.

| key | default | meaning |
|---|---|---|
| `scheduler_db` | `%LocalAppData%\NINA\SchedulerPlugin\schedulerdb.sqlite` | the plugin's database |
| `nina_profiles_dir` | `%LocalAppData%\NINA\Profiles` | `*.profile` files: profile names and each profile's saved-targets folder |
| `database_config` | your old `database-config.json` if found | optional: profile names, filter order, new-project defaults |
| `backup_dir` / `backups_to_keep` | next to the DB / 20 | where and how many pre-write backups |
| `states_shown` | `[0, 1]` | project states listed (0 draft, 1 active, 2 inactive, 3 closed) |
| `profiles` | `{}` | per profile id: `enabled` (false = hidden from the drop-down and never synced), `name`, `targets_folder` (overrides the NINA profile's), `filter_order` ("L,R,G,B,O,S,H") |

Profile label: config `name`, else the NINA profile's name, else `database-config.json`'s, else the id. `state.json` (same folder) holds sort order, window size and the last profile; it is not configuration.

## Keyboard
- Click a target: the cursor stays in the list (no text cursor in the boxes). **Space** toggles Active. Up/Down move between targets.
- **Tab** or **Enter** from the list enters the first filter's Desired box with its text selected. Tab / Shift-Tab move between the boxes (selecting the text); Tab past the last box (or Shift-Tab before the first) returns to the list.
- **Enter** or **Esc** in a box returns to the list with the same target selected. Esc does not undo anything; typed numbers are already staged. Up/Down inside a box do nothing, Left/Right move the text cursor.
- Every column header sorts (click again to reverse). Sort, profile, filters and window size are remembered in `%LocalAppData%\nina-scheduler-ui\state.json` (`--state PATH` overrides). Closing with unsaved changes asks first. A target whose Active state you just changed stays listed (inactive or active, whatever the *show inactive* setting) until you Save, so Space can undo it.

Screenshots: `docs/`. Tests: `py -m unittest test_store`.

## merge_projects.py (host script)
Standalone, stdlib only. Merges `Name+LRGB` / `Name+SHO` (any group suffix used by 3+ projects in a profile) into one project per target and gives every exposure template an explicit *Dither After Every* (taken from the projects that use it, so the effective dither is preserved; majority wins and conflicts are listed). Dry run by default; the report has a summary per profile, the per-template dither after, and every project by name with its dither before (per group, from the project) and after (per group, from the templates its plans use; `*` = changes, `-` = that group has no plans). `--changes-only` lists just the projects that change. At the end of a dry run it prints the exact SQL `--apply` would run (every INSERT/UPDATE/DELETE with its values, one comment per step, wrapped in BEGIN/COMMIT so it also runs as a script); `--sql-file PATH` saves it, and `--apply` saves what it ran next to the backup (`schedulerdb-applied-*.sql`). Tests replay the printed SQL on a copy and require it to match a real `--apply` table for table.

    py merge_projects.py                       # dry run on %LocalAppData%\NINA\SchedulerPlugin\schedulerdb.sqlite
    py merge_projects.py --apply               # backup to schedulerdb-backups\, then one transaction
    py merge_projects.py --db PATH --profile ID --config database-config.json --unused-dither N --no-merge --no-dither --verbose

Before committing it checks: no orphans, unique project names, same plan count, integrity, and that no plan dithers differently than before except conflict losers; otherwise it rolls back. Rules for the merged project are in the script's header. Tests: `py -m unittest test_merge_projects`.
