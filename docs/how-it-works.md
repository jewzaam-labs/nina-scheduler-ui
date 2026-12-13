# nina-scheduler-ui: how it works

What the app reads and writes in the scheduler database, the assumptions behind it and how the code is laid out.

## The data model it relies on

The Target Scheduler plugin keeps its plan in SQLite (`schedulerdb.sqlite`):

```mermaid
graph LR
    profile["NINA profile (id)"]
    project["project (priority, state)"]
    target["target (active, coordinates)"]
    plan["exposureplan (desired, accepted)"]
    template["exposuretemplate (filter, exposure, dither)"]
    weight["ruleweight (per project)"]

    profile --> project
    project --> target
    target --> plan
    template --> plan
    project --> weight
```

- A project belongs to a profile. The app lists projects in state 0 (draft) and 1 (active).
- One project holds one target, or the panels of one mosaic.
- An exposure plan says how many frames (`desired`) of one filter, taken with one template, the target should get. `exposure = -1` means "use the template's default exposure".
- "Dither after every" is set on the exposure template (`-1` means use the project's setting). The app therefore expects one project per target.

## What the app writes

| Action | Writes |
|---|---|
| Change a desired count | Updates `exposureplan.desired`; inserts a plan (`exposure = -1`, nothing acquired or accepted) when the filter has none. |
| Untick / tick Active | `target.active` 0 / 1 for the target in draft and active projects. The project is not touched, and neither is a target of the same name in an inactive or closed project. |
| Edit a template | Only the changed columns of that `exposuretemplate` row. |
| New or copied template | One `exposuretemplate` row with a value in every column (the plugin cannot load a null in a numeric column) and a new guid. |
| Delete a template | The `exposuretemplate` row, the exposure plans that use it, and the override order and filter cadence rows of those plans' targets (they point at plans by position; the plugin clears them the same way). Refused when one of the plans has frames acquired or accepted. |
| Sync, new target | A `target`, in the draft or active project of that name if there is one. Otherwise a new `project` (copy of the profile's latest, priority 0, state active, new guid) with its eight `ruleweight` rows; a project of the same name that is inactive or closed is not reused. No plans. |
| Sync, coordinates | RA, Dec and rotation of every target of that name in the profile, whatever the state of its project. |
| Sync, not in NINA | `target.active = 0` for ticked rows, in draft and active projects only. |
| Fill guids | A new guid on every empty one in project, target, exposureplan, exposuretemplate, acquiredimage and profilepreference. |

Rule weights for a new project are (stored times 100): Meridian Window Priority 75, Mosaic Completion 0, Percent Complete 20, Project Priority 100, Setting Soonest 50, Target Switch Penalty 33, Meridian Flip Penalty 0, Smart Exposure Order 0.

Hours are `desired * exposure / 3600`, using the template's default exposure when the plan has `-1`.

## Filter order

By default the plugin works through a target's exposure plans in the order they were created (plan Id). With a project's filter switch frequency at 0 it takes the first plan that is not finished, so that order is the filter priority. The order of the templates has no effect by itself.

The app creates new plans in template order, whatever order the counts were typed in. A plan added to a target later still comes after the plans the target already has; the app does not reorder existing plans.

The plugin has two ways to get a different order, neither of which the app touches: a target's **Override Exposure Order** (an explicit repeating sequence of exposures and dithers, set per target in the plugin) and a project's **Smart Exposure Order** (the filter with the best moon avoidance score goes first).

## Safety

- Every write is one transaction that also increments the counter in the `db_changes` table. A failure rolls everything back.
- On every start the app checks `user_version` and that the database has every table and column the app reads or writes (`REQUIRED_COLUMNS` in `store.py`). Missing structure always stops the app. A verified version (23) or one you accepted before opens; any other version with the full structure is opened only after you agree.
- The app never creates a database. The only rows it deletes are a template you delete and that template's exposure plans without frames.
- Count and Active edits are staged in memory and reach the database on Save. Sync and guid fill apply immediately.
- `--dryrun` logs every write as `[DRYRUN] Would ...` and skips it, including config and state files.

## Matching NINA targets to scheduler targets

NINA's saved-target files carry no stable id, so Sync matches by name, ignoring case and quote characters. Mosaic panels (` Panel n`) collapse to one project. Coordinates come from the file's `InputCoordinates` (hours, minutes, seconds for RA; degrees, minutes, seconds and sign for Dec) and `PositionAngle`.

If two profiles have the same name, the drop-down shows the start of the id in brackets after it.

## Code layout

```mermaid
graph TD
    main["__main__.py: CLI, opens the Store"]
    controller["controller.py: owns the Tk root"]
    windows["main_window, sync_window, templates_window, settings_window"]
    model["model.py: staged edits, totals, sort, filter"]
    templates["templates.py: template fields, checks, staged edits"]
    store["store.py: SQLite layer"]
    nina["nina_targets.py: .profile and target JSON"]
    config["config.py: config and state files"]

    main --> controller
    controller --> windows
    windows --> templates
    store --> templates
    controller --> model
    controller --> store
    controller --> config
    model --> store
    store --> nina
```

The root is a hidden `tk.Tk` owned by the controller; each window is a `Toplevel` it holds. `model.py` and `templates.py` have no tkinter, so the edit logic is tested without a display. The template fields and their ranges mirror the plugin's own form (`ExposureTemplateView.xaml`, plugin 5.9.6.1). `dpi.py` scales fonts and sizes, `log.py` sets up command-line logging.

`make check` runs black, flake8, mypy, xenon (complexity), pytest with an 80 % coverage floor and the reachability check. GUI tests need a display (CI uses `xvfb-run`) and skip without one unless `NINA_SCHEDULER_UI_REQUIRE_DISPLAY` is set.
