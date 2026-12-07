# nina-scheduler-ui

Tkinter app (stdlib only, Python 3.8+) to manage NINA Target Scheduler targets by **exposure count** and **hide** them.

    py app.py [--db PATH] [--config PATH] [--force]

Defaults: `%LocalAppData%\NINA\SchedulerPlugin\schedulerdb.sqlite` and `%Dropbox%\Family Room\Astrophotography\Data\database-config.json` (profile names, filter order, filter groups).

- Pick a profile; one row per target, one column per filter showing `desired/accepted`. Double-click a cell to edit the desired count.
- **Hide** (click the box or press space; multi-select works) sets `target.active=0`; show again with "show hidden". `project.state` is not touched (your accepted-update script owns it).
- Nothing is written until **Save**: one transaction, a backup copy first (`schedulerdb-ui-backups\`, last 20), bumps your `db_changes` counter. Refuses to save on an unverified `user_version` (only 23 verified; `--force`).
- Only projects in state 0/1 are listed. A count for a filter with no plan yet creates one (`exposure=-1`, default exposure from the template) in the project whose name ends with the filter's group (`+LRGB`, `+SHO`), from the config's `filter_groups`.
- Not included: priority/rule-weight editing (shown read-only), rename, drop, creating targets (still `scheduledb-update-targets`), accepted counts (still `scheduledb-update-accepted`).

Screenshots: `docs/`. Tests: `py -m unittest test_store`.

## Short subs (HDR)
The scheduler allows one plan per target + exposure template (unique index `exposureplan_uk1`), so a second exposure length of the same filter needs its own template. **Add short-sub column...** copies a filter's template (gain, offset, moon avoidance...) as e.g. `L HDR` with its own default exposure (5 s) and shows it as a new column next to its base filter. It joins the same filter group/project as the base filter. Cell syntax: `30` = 30 subs, `30@3` = 30 subs at 3 s for that target only, `30@` = back to the template default.

**Required change to `scheduledb-update-accepted.py`:** it matches accepted data by `exposuretemplate.name`; for `L HDR` that finds no filter and would reset the plan's accepted count to 0. Apply `update-accepted-hdr.patch` (one line: use `et.filtername`).
