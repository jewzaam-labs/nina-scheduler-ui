# nina-scheduler-ui

Desktop app to manage NINA Target Scheduler targets by **exposure count** and **active** state.

## Installation
No dependencies: Python 3 with tkinter (developed on 3.13). Clone the repo and run:

    py app.py [--config PATH] [--db PATH] [--nina-profiles PATH] [--force] [--state PATH] [--version]

Status: [STATUS.md](STATUS.md). Screenshots: [selecting a target](docs/1-selected-list-focus.jpg), [Settings](docs/13-settings.jpg), [Sync from NINA](docs/11-merged-db-sync.jpg).

Locations and profile settings are in the config file (see Config below). The UI expects one project per target (the layout your database has after the one-time merge of the LRGB and SHO projects).

- Top grid = one summary row per target: **Active** checkbox, Prio, Progress (share of desired exposure time accepted; `n/a` with nothing desired, green `✓ 100%` when complete), Hours desired, Hours remaining. Untick Active to disable a target in the scheduler (`target.active=0`, nothing deleted; `project.state` is untouched). "show inactive" lists them again, greyed.
- Select a target; the panel below has one row per filter (with its exposure length): Progress, Images (Desired, Remaining) and Hours (Desired, Remaining). **White boxes are editable** (Images > Desired, prefilled with 0 when there is no plan yet); everything else is calculated text. Numbers are right-justified. Enter moves to the next box; Enter in the grid starts at the first. Filters that cannot get a plan for this target are not listed.
- Changed targets are highlighted yellow and an "Unsaved changes" tag appears next to Save; Save and Discard are disabled until something changed. **Reload** (F5) re-reads the database (after the NINA import script ran, for example).
- Nothing is written until **Save**: one transaction, bumps your `db_changes` counter. Refuses to save on an unverified `user_version` (only 23 verified; `--force`).
- Only projects in state 0/1 are listed. A count for a filter with no plan yet creates one (`exposure=-1`, default exposure from the template) on the target's project.
- Not included: priority/rule-weight editing (shown read-only), rename, drop, creating targets (still `scheduledb-update-targets`), accepted counts (still `scheduledb-update-accepted`).

## Sync from NINA
**Sync from NINA...** (toolbar) replaces `scheduledb-update-targets.py` for the selected profile. It reads that NINA profile's `SequencerTargetsFolder` (profile found by the `Id` inside the `.profile` file; default folder `%LocalAppData%\NINA\Profiles`, `--nina-profiles PATH` overrides) and lists, with tick boxes:
- **New target** (ticked): creates one project named after the target (a mosaic's panels share one project, named without the ` Panel n` suffix), created Active with a guid and your standard rule weights, plus the active target. The project copies the profile's most recent project (minimum altitude, horizon etc.), priority 0. Dither lives on the exposure templates, so there is no per-group project any more.
- **Coordinates changed** (ticked): RA, Dec and rotation are updated.
- **Not in NINA** (unticked): active in the scheduler but absent from the folder; tick to make it inactive. Nothing is ever deleted.

If no `.profile` file with that id is found (or its targets folder is missing) you are offered a folder picker for the `Targets` folder instead. Names are matched ignoring quote characters and case, and new names have quotes stripped, as your script did. Applying writes immediately (one transaction); save or discard pending count edits first. **Fill N missing guids** gives every row without a guid a new one (what the plugin's own migration did once at schema 22).

## Config
`%LocalAppData%\nina-scheduler-ui\config.json` (created with defaults on first start; `--config PATH` to use another; `--db` / `--nina-profiles` override for one run). Edit it in the app: **Settings...**.

| key | default | meaning |
|---|---|---|
| `scheduler_db` | `%LocalAppData%\NINA\SchedulerPlugin\schedulerdb.sqlite` | the plugin's database |
| `nina_profiles_dir` | `%LocalAppData%\NINA\Profiles` | `*.profile` files: profile names and each profile's saved-targets folder |
| `profiles` | `{}` | per profile id `{"enabled": false}` hides the profile from the drop-down and disables syncing it; unlisted profiles are on |

Profile names come from the NINA profile files (the id if a profile has none). `state.json` (same folder) holds sort order, window size and the last profile; it is not configuration.

## Keyboard
- Click a target: the cursor stays in the list (no text cursor in the boxes). **Space** toggles Active. Up/Down move between targets.
- **Tab** or **Enter** from the list enters the first filter's Desired box with its text selected. Tab / Shift-Tab move between the boxes (selecting the text); Tab past the last box (or Shift-Tab before the first) returns to the list.
- **Enter** or **Esc** in a box returns to the list with the same target selected. Esc does not undo anything; typed numbers are already staged. Up/Down inside a box do nothing, Left/Right move the text cursor.
- Every column header sorts (click again to reverse). Sort, profile, filters and window size are remembered in `%LocalAppData%\nina-scheduler-ui\state.json` (`--state PATH` overrides). Closing with unsaved changes asks first. A target whose Active state you just changed stays listed (inactive or active, whatever the *show inactive* setting) until you Save, so Space can undo it.

## Development
Tests need no extra packages: `py -m unittest test_store test_config test_cli`.
