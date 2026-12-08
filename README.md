# nina-scheduler-ui

Tkinter app (stdlib only, Python 3.8+) to manage NINA Target Scheduler targets by **exposure count** and **hide** them.

    py app.py [--db PATH] [--config PATH] [--force]

Defaults: `%LocalAppData%\NINA\SchedulerPlugin\schedulerdb.sqlite` and `%Dropbox%\Family Room\Astrophotography\Data\database-config.json` (profile names, filter order, filter groups).

- Pick a profile; one row per target, one column per filter showing how many subs you want (plain numbers). Double-click a number to edit it; Enter moves to the next row. **Done** is the share of wanted exposure time already accepted.
- Select a target to see the panel below the grid: wanted, exposure length, accepted, still needed.
- **Hide** (click the box or press space; multi-select works) sets `target.active=0`; show again with "show hidden". `project.state` is not touched (your accepted-update script owns it).
- Nothing is written until **Save**: one transaction, a backup copy first (`schedulerdb-ui-backups\`, last 20), bumps your `db_changes` counter. Refuses to save on an unverified `user_version` (only 23 verified; `--force`).
- Only projects in state 0/1 are listed. A count for a filter with no plan yet creates one (`exposure=-1`, default exposure from the template) in the project whose name ends with the filter's group (`+LRGB`, `+SHO`), from the config's `filter_groups`.
- Not included: priority/rule-weight editing (shown read-only), rename, drop, creating targets (still `scheduledb-update-targets`), accepted counts (still `scheduledb-update-accepted`).

Screenshots: `docs/`. Tests: `py -m unittest test_store`.
