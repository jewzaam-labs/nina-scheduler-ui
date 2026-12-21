# nina-scheduler-ui: user guide

The app edits two things in the NINA Target Scheduler plugin's database: how many images you want of each filter on each target, and whether the target is active. This guide covers the daily routine, every part of the window, Sync from NINA, exposure templates, Settings and the keyboard. How the app maps this onto the database is in [how-it-works.md](how-it-works.md).

## Before you start

- NINA does not need to be stopped. The app keeps the database open, so do not run another tool that rewrites the same file while you have unsaved edits.
- The database must have one project per target, with dither set on the exposure templates. Targets with the same name in several projects show up as one row whose counts cannot be saved.
- Only schema `user_version` 23 is verified. For a newer version the app checks that every table and column it needs is there and asks whether to use it; see [Schema version](#schema-version).
- To try it safely, start with `--dryrun`: everything works, nothing is written, and each write is logged as `[DRYRUN] Would ...`.

## The routine

1. Pick the NINA profile in the drop-down at the top left.
2. Select a target, type the number of images you want for each filter, press Enter.
3. Untick **Active** for targets the scheduler should stop imaging.
4. Press **Save**. Nothing is written before this.

A count is the total you want for the plugin to reach, not extra frames: the scheduler subtracts what is already accepted. Raising it adds work; setting it at or below the accepted count finishes the filter.

## The target list

One row per target in the selected profile:

| Column | Meaning |
|---|---|
| Active | Whether the scheduler may image the target. Unticking sets `target.active = 0`; nothing is deleted and the project state is untouched. |
| Target | Target name. |
| Prio | Project priority. Read-only. |
| Progress | Share of the desired exposure time that is accepted. `n/a` when nothing is desired, a green `✓ 100%` when complete. |
| Hours desired | Desired images times exposure length, in hours. |
| Hours remaining | The same, minus what is accepted. |

Click a header to sort, click again to reverse. Only projects in state draft or active are listed. **View > Show inactive** lists inactive targets again, greyed. **View > With plans only** hides targets with no desired images in any filter. The box next to the profile drop-down filters the list by target name.

## The filter panel

Select a target and the panel below shows one row per filter with the exposure length of that filter's template: Progress, Images (Desired, Remaining) and Hours (Desired, Remaining).

Only **Images > Desired** is editable (the white boxes). It starts at 0 when the target has no plan for that filter. Everything else is calculated. A filter that cannot get a plan on this target is not listed. Setting a count on a filter without a plan creates one that uses the template's default exposure.

## Unsaved changes

Edited targets turn yellow and an "Unsaved changes" tag appears next to the buttons. **Save** and **Discard** are enabled only while something is pending. Closing the window or reloading with pending changes asks first.

A target whose Active box you just changed stays in the list, whatever the *Show inactive* setting says, until you Save. That makes an accidental click undoable with Space.

Save writes everything in one transaction and bumps the change counter in the `db_changes` table. If anything fails, nothing is written.

## Sync from NINA

**File > Sync from NINA...** compares the selected profile's saved targets in NINA with the scheduler and lists what differs. Each line has a tick box:

| Change | Ticked by default | What applying does |
|---|---|---|
| New target | yes | Creates a project named after the target, with the target, a guid and the rule weights listed in [how it works](how-it-works.md#what-the-app-writes). Mosaic panels share one project, named without the ` Panel n` suffix. A project of that name is reused only when it is draft or active; an inactive or closed one is left alone and a new project is created. The project copies the profile's most recent project (minimum altitude, horizon and so on), with priority 0. |
| Coordinates changed | yes | Updates RA, Dec and rotation. |
| Not in NINA | no | The target is active in a draft or active project but missing from NINA. Tick it to make it inactive. |

Nothing is ever deleted. Save or discard pending count edits first: applying writes immediately.

The profile is found by the `Id` inside its `.profile` file and that file's `SequencerTargetsFolder` is read. If it cannot be found you are offered a folder picker for the `Targets` folder. Names are matched ignoring case and quote characters, and new names have quotes stripped.

**Fill N missing guids** gives every row that lacks one a new guid (projects, targets, plans, templates, acquired images and profile preferences). It is what the plugin's own migration did once at schema 22; run it on a database that still has empty guids.

## Exposure templates

**File > Templates...** shows every exposure template of a profile side by side, one column per template, in the order they were created (the order the plugin lists them). Every setting of the plugin's own template form is there and editable at once, so the templates can be compared and changed without opening them one at a time.

| Setting | Allowed |
|---|---|
| Name, Filter | Required. Names must be unique in a profile. Filter offers the names in the profile's filter wheel in NINA, when its profile file is found; other text can be typed as well, so check the spelling against the wheel. |
| Default exposure (s) | 0 to 32767. |
| Gain, Offset, Readout mode | A whole number, 0 or more. Blank uses the camera's setting; an empty cell shows a grey `(camera)`. |
| Binning | 1x1 to 4x4. |
| Acceptable twilight, Twilight offset (min) | Nighttime, Astronomical, Nautical or Civil; -999 to 999. |
| Dither after every | A whole number, 0 or more. Blank uses the project's setting; an empty cell shows a grey `(project)`. |
| Maximum humidity (%) | 0 to 100; 0 ignores humidity. |
| Enable classic avoidance, Classic separation (°), Classic width (days) | 0 to 180; 1 to 14. |
| Relaxation scale, Minimum altitude (°), Maximum altitude (°), Moon must be down | Off or 1 to 8; -90 to 0; 0 to 30. |

When the templates are wider than the window, a blue band with an arrow appears on the side where more templates are hidden. Click the band, drag the scrollbar under the table or use Shift + mouse wheel to move sideways; the setting names stay in place, and Tab brings the next template into view.

A changed cell turns yellow. A cell that cannot be saved turns red, the status line says what is allowed, and Save stays disabled. Nothing is written until **Save**; **Discard** drops the staged changes. Open the window with no unsaved count edits in the main window.

- **New template** adds a column with the plugin's own defaults. Give it a name and a filter. A second template on the same filter is how to plan shorter exposures for a bright core: add for example `L HDR` on filter `L` with a short exposure, and it appears as one more row in the filter panel.
- **Copy from profile...** takes settings from another profile's templates. Templates with the same name get the settings you tick (moon avoidance by default; also exposure, camera, twilight, dither, humidity). Tick *Add the templates this profile does not have* to bring over the others whole; for a profile with no templates yet it is ticked, which gives a new rig all templates of an existing one. The result is staged, so you can review and adjust it before Save.
- **Delete** under a template marks it for deletion (grey; **Undo** takes it back) and Save removes it. The two grey rows above the button show how many exposure plans use the template and how many of those have frames taken. Plans without frames are deleted with the template. A template whose plans have frames cannot be deleted here.
- The profile drop-down in this window also lists NINA profiles that have nothing in the scheduler yet.
- Changing a default exposure changes the hours shown for every target that uses the template; frames already taken are not touched.

Templates cannot be reordered here. Their order does not set the filter priority anyway: see [how it works](how-it-works.md#filter-order).

## Schema version

The plugin sets the database's `user_version` and raises it when it is upgraded. On every start the app checks the version and that the database has all the tables and columns it reads and writes.

- Verified version (23) or one you accepted before: opens.
- Newer or unknown version with all the required structure: the app asks whether to use it. **Yes** is remembered under `accepted_schema_versions` in `config.json` and it is not asked again. **No** exits without opening the database.
- Required structure missing, whatever the version: the app lists what is missing and exits.

Accepting a version means the app has not been tested against it; try a copy first if the database matters.

## Settings

**File > Settings...** edits the config file:

- **Scheduler database**: the plugin's `schedulerdb.sqlite`.
- **NINA profiles folder**: where the `*.profile` files are. Profile names in the drop-down come from them.
- **Profiles**: untick a profile to hide it from the drop-down and from Sync.

Applying switches to the new database at once. If the config file cannot be written, the change still applies for this session and you are told.

## Keyboard

| Key | Where | Effect |
|---|---|---|
| Up / Down | list | Move between targets. |
| Space | list | Toggle Active. |
| Ctrl+C / Ctrl+V | list | Copy the desired images per filter of the selected target / paste them onto the selected targets (staged until Save). A filter that cannot get a plan on a target is skipped. |
| Tab or Enter | list | Enter the first Desired box, text selected. |
| Tab / Shift-Tab | boxes | Next / previous box; past the ends it returns to the list. |
| Enter or Esc | box | Back to the list on the same target. Esc does not undo; typed numbers are already staged. |
| F5 | anywhere | Reload from the database. |
| Tab / Enter | Templates window | Tab moves across the templates, Enter moves down one setting. |

## Files

| File | Holds |
|---|---|
| `%LocalAppData%\nina-scheduler-ui\config.json` | Database path, profiles folder, per-profile enable, accepted schema versions. Created with defaults on first start. |
| `%LocalAppData%\nina-scheduler-ui\state.json` | Sort order, window size, last profile. Not configuration; safe to delete. |

`--config` and `--state` use other paths; `--db` and `--nina-profiles` override the locations for one run. All options are in the [README](../README.md#usage).

## Problems

| Symptom | Cause and fix |
|---|---|
| "scheduler DB not found" | The path in Settings is wrong. The app never creates an empty database. |
| "lacks what this app needs: ..." | The database is missing tables or columns the app uses. It cannot be used. |
| A target is missing from the list | It is inactive (Show inactive), its project is not draft or active, or With plans only is on. |
| Profile missing from the drop-down | Disabled in Settings, or no `.profile` file with that id. |
| Text is tiny or oversized | Start with `--scale 1.5` (150 %), or set `NINA_SCHEDULER_UI_SCALE`. |
| Something odd | `--debug --log-file run.log` records what it did, including uncaught exceptions. |

Not included: editing priority or rule weights, renaming, dropping targets, creating targets by hand, accepted counts, and reordering templates.
