# nina-scheduler-ui

[![test](https://github.com/thelenorith/nina-scheduler-ui/actions/workflows/test.yml/badge.svg)](https://github.com/thelenorith/nina-scheduler-ui/actions/workflows/test.yml)
![Python 3.13+](https://img.shields.io/badge/python-3.13%2B-blue)
[![Code style: black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)

Desktop app to manage NINA Target Scheduler targets by **exposure count** and **active** state.

## Documentation
- [STATUS.md](STATUS.md): current state. [CLAUDE.md](CLAUDE.md): notes for agents working in the repo.
- [docs/README.md](docs/README.md): screenshots, for example [selecting a target](docs/1-selected-list-focus.jpg), [Settings](docs/13-settings.jpg) and [Sync from NINA](docs/11-merged-db-sync.jpg).

## Overview
You set how many images you want per filter for each target and switch targets active or inactive; the app writes that to the scheduler plugin's SQLite database. **File > Sync from NINA...** brings new targets and changed coordinates over from the profile's saved targets. The UI expects one project per target (the layout your database has after the one-time merge of the LRGB and SHO projects).

## Installation
### From Git
No runtime dependencies: Python 3.13 or newer with tkinter (the standard Windows installer includes it; on Debian/Ubuntu `sudo apt install python3-tk`). Clone the repo, then:

    python -m venv .venv
    .venv\Scripts\python -m pip install .

### Usage
Start it with `python -m nina_scheduler_ui` (it also runs straight from the checkout without installing), for example `python -m nina_scheduler_ui --dryrun --log-file run.log` to look around without writing anything:

    python -m nina_scheduler_ui [--config PATH] [--db PATH] [--nina-profiles PATH] [--force] [--state PATH]
                                [--debug] [--dryrun] [--quiet] [--log-file PATH] [--scale FACTOR] [--version]

| option | meaning |
|---|---|
| `--config PATH` | app config file, created with defaults on first run |
| `--db PATH`, `--nina-profiles PATH` | scheduler database / NINA profiles folder for this run only |
| `--force` | open a scheduler database whose schema version is not verified |
| `--state PATH` | state file with sort order, window size and last profile |
| `--debug` | debug logging |
| `--dryrun` | write nothing: Save, Sync, guid fill, config and state are skipped and logged as `[DRYRUN] Would ...` |
| `--quiet`, `-q` | only warnings and errors (dry-run lines are always shown) |
| `--log-file PATH` | log to this file (appended, rotated at 2 MB, one backup) instead of stderr; uncaught exceptions go there too |
| `--scale FACTOR` | display scale, `1.5` = 150 %; default is detected, or set `NINA_SCHEDULER_UI_SCALE` |


Locations and profile settings are in the config file (see Config below). The UI expects one project per target (the layout your database has after the one-time merge of the LRGB and SHO projects).

- Top grid = one summary row per target: **Active** checkbox, Prio, Progress (share of desired exposure time accepted; `n/a` with nothing desired, green `✓ 100%` when complete), Hours desired, Hours remaining. Untick Active to disable a target in the scheduler (`target.active=0`, nothing deleted; `project.state` is untouched). View > Show inactive lists them again, greyed.
- Select a target; the panel below has one row per filter (with its exposure length): Progress, Images (Desired, Remaining) and Hours (Desired, Remaining). **White boxes are editable** (Images > Desired, prefilled with 0 when there is no plan yet); everything else is calculated text. Numbers are right-justified. Enter moves to the next box; Enter in the grid starts at the first. Filters that cannot get a plan for this target are not listed.
- Changed targets are highlighted yellow and an "Unsaved changes" tag appears next to Save; Save and Discard are disabled until something changed. The **File** menu holds the occasional actions: **Reload** (F5, re-reads the database), **Sync from NINA...** and **Settings...**. The **View** menu has the check items *With plans only* and *Show inactive*.
- Nothing is written until **Save**: one transaction, bumps your `db_changes` counter. Refuses to save on an unverified `user_version` (only 23 verified; `--force`).
- Only projects in state 0/1 are listed. A count for a filter with no plan yet creates one (`exposure=-1`, default exposure from the template) on the target's project.
- Not included: priority/rule-weight editing (shown read-only), rename, drop, creating targets (still `scheduledb-update-targets`), accepted counts (still `scheduledb-update-accepted`).

## Sync from NINA
**File > Sync from NINA...** replaces `scheduledb-update-targets.py` for the selected profile. It reads that NINA profile's `SequencerTargetsFolder` (profile found by the `Id` inside the `.profile` file; default folder `%LocalAppData%\NINA\Profiles`, `--nina-profiles PATH` overrides) and lists, with tick boxes:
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
Python 3.13+. `make install-dev` creates `.venv` and installs the dev tools (pytest, pytest-cov, black, flake8, mypy, xenon); `make check` runs the whole gate: black, flake8, mypy, xenon (complexity), pytest and the 80 % coverage threshold. `make run` starts the app. The GUI tests need a display (on Linux CI they run under `xvfb-run`) and skip when there is none.

Layout: `nina_scheduler_ui/model.py` holds the staged edits, totals, sorting and filtering without tkinter; `controller.py` owns the hidden Tk root and coordinates `main_window.py`, `sync_window.py` and `settings_window.py` (Toplevel windows held by composition); `store.py` is the SQLite layer; `config.py` the settings; `dpi.py` the display scaling; `log.py` the command-line logging.
