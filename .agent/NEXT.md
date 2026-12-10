status: done
next: wait for the user's review of the two draft PRs (plan order + stray window; template editor). Candidates after that: reorder a target's plans, meta templates.

# Context
- project: nina-scheduler-ui (upstream jewzaam/nina-scheduler-ui, my fork thelenorith/nina-scheduler-ui is the `fork` remote; PRs go from the fork, as drafts)
- work happens in a worktree under `.worktrees/` (own .venv, made with `py -3.14 -m venv .venv` then `make install-dev`; `python3` does not exist on this machine)
- commits only through `bash ~/.claude/skills/commit/scripts/commit "guidance"` after staging explicit paths (it runs `make check`; slow, run it in the background)
- baseline DB copy for trying things: C:\quarantine\merged\schedulerdb-merged.sqlite (never the original)
- plugin source (5.9.6.1, commit 8c0c753) is in C:\quarantine\nina-ts\src; NINA profiles copies in C:\quarantine\nina-profiles-20261206

# Work of 2026-12-10 (both in draft PRs)
1. branch claude/plan-order: two fixes, each with a test that fails on the old code
   - new exposure plans are created in template order (the plugin works through a target's plans by plan Id)
   - the version question at start-up left a blank Tk window behind
2. branch claude/templates (stacked on 1): template editor
   - requirements (user, voice, 2026-12-10): all templates of a profile in one table, every plugin field editable at once; add a template; copy from another profile (new profile: all templates; existing: chosen settings, e.g. moon avoidance); no special handling when the default exposure changes; HDR is just another template (e.g. "L HDR"); no delete, no reorder, no meta templates
   - field list and ranges come from the plugin's own form: Controls/DatabaseManager/ExposureTemplateView.xaml and Database/Schema/ExposureTemplate.cs
   - a new row must fill every column (the plugin's C# properties are not nullable)

# How the work is checked (use this again)
- tests state every database change an action may make: `tests/dbdiff.py` (snapshot, diff, report)
- a run of the real app on a copy of the real database, with screenshots and a whole-database diff: C:\quarantine\tpl-e2e\run.py writes report.md and shots\
- the real plugin as the judge: the verified plugin zip is in C:\quarantine\ts-plugin-5.9.6.1. Copy `x\*` to `%LOCALAPPDATA%\NINA\Plugins\3.0.0\Target Scheduler`, put a database copy at `%LOCALAPPDATA%\NINA\SchedulerPlugin\schedulerdb.sqlite` (profile ids remapped to the laptop's NINA profiles, `enableAPI=1` in profilepreference), start NINA, ask `http://localhost:8188/ts/v0/...`, then remove both folders. Scripts and results: C:\quarantine\tpl-plugin. Windows shows a firewall prompt for NINA when the API starts: dismiss it, never allow.

# Findings
- order: Target.OrderExposurePlans sorts a target's plans by plan Id (Target.cs:294); with filter switch frequency 0 (all 276 of the user's projects) RepeatUntilDoneExposureSelector takes the first plan that is not finished. So priority = order the plans were created on the target, not template order. 62 of 323 targets have plans in a different order than the templates. The planner's own load path (SchedulerPlanLoader -> GetActiveProjects) has no explicit sort, but the plugin's plan preview confirmed it on the user's data: LeXtr (plan 902) before UVIR (plan 908) although UVIR is the earlier template, no rejections.
- the plugin cannot renumber plans, but a target's Override Exposure Order (explicit repeating sequence, set per target in the plugin) and a project's Smart Exposure Order change the order; the user's DB uses neither. Reordering in our app would mean renumbering plan ids (acquired images refer to them) or writing override rows: not built
