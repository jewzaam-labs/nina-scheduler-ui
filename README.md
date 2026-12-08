# nina-scheduler-ui

Tkinter app (stdlib only, Python 3.8+) to manage NINA Target Scheduler targets by **exposure count** and **hide** them.

    py app.py [--db PATH] [--config PATH] [--force]

Defaults: `%LocalAppData%\NINA\SchedulerPlugin\schedulerdb.sqlite` and `%Dropbox%\Family Room\Astrophotography\Data\database-config.json` (profile names, filter order, filter groups).

- Top grid = one summary row per target: Progress (share of desired exposure time already accepted), Hours desired, Hours remaining. Select a target; the panel below lists its filters (with exposure length) with Progress and, grouped, Images (Desired, Remaining) and Hours (Desired, Remaining). Double-click *Images > Desired* (or press Enter in the grid to start on the first filter; Enter moves down) to change it. Filters that cannot get a plan for this target are not listed.
- **Hide** (click the box or press space; multi-select works) sets `target.active=0`; show again with "show hidden". `project.state` is not touched (your accepted-update script owns it).
- Nothing is written until **Save**: one transaction, a backup copy first (`schedulerdb-ui-backups\`, last 20), bumps your `db_changes` counter. Refuses to save on an unverified `user_version` (only 23 verified; `--force`).
- Only projects in state 0/1 are listed. A count for a filter with no plan yet creates one (`exposure=-1`, default exposure from the template) in the project whose name ends with the filter's group (`+LRGB`, `+SHO`), from the config's `filter_groups`.
- Not included: priority/rule-weight editing (shown read-only), rename, drop, creating targets (still `scheduledb-update-targets`), accepted counts (still `scheduledb-update-accepted`).

Screenshots: `docs/`. Tests: `py -m unittest test_store`.
