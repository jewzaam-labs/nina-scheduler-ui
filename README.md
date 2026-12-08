# nina-scheduler-ui

Tkinter app (stdlib only, Python 3.8+) to manage NINA Target Scheduler targets by **exposure count** and **hide** them.

    py app.py [--db PATH] [--config PATH] [--force]

Defaults: `%LocalAppData%\NINA\SchedulerPlugin\schedulerdb.sqlite` and `%Dropbox%\Family Room\Astrophotography\Data\database-config.json` (profile names, filter order, filter groups).

- Top grid = one summary row per target: **Active** checkbox, Prio, Progress (share of desired exposure time accepted; `n/a` with nothing desired, green `✓ 100%` when complete), Hours desired, Hours remaining. Untick Active to disable a target in the scheduler (`target.active=0`, nothing deleted; `project.state` is untouched). "show inactive" lists them again, greyed.
- Select a target; the panel below has one row per filter (with its exposure length): Progress, Images (Desired, Remaining) and Hours (Desired, Remaining). **White boxes are editable** (Images > Desired, prefilled with 0 when there is no plan yet); grey values are calculated. Enter moves to the next box; Enter in the grid starts at the first. Filters that cannot get a plan for this target are not listed.
- Changed targets are highlighted yellow and counted next to Save; Save and Discard are disabled until something changed.
- Nothing is written until **Save**: one transaction, a backup copy first (`schedulerdb-ui-backups\`, last 20), bumps your `db_changes` counter. Refuses to save on an unverified `user_version` (only 23 verified; `--force`).
- Only projects in state 0/1 are listed. A count for a filter with no plan yet creates one (`exposure=-1`, default exposure from the template) in the project whose name ends with the filter's group (`+LRGB`, `+SHO`), from the config's `filter_groups`.
- Not included: priority/rule-weight editing (shown read-only), rename, drop, creating targets (still `scheduledb-update-targets`), accepted counts (still `scheduledb-update-accepted`).

Screenshots: `docs/`. Tests: `py -m unittest test_store`.
