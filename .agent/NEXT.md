status: working
next: build the exposure template editor on branch claude/templates (worktree .worktrees/templates), then the evidence run and the draft PR.

# Context
- project: nina-scheduler-ui (upstream jewzaam/nina-scheduler-ui, my fork thelenorith/nina-scheduler-ui is the `fork` remote; PRs go from the fork, as drafts)
- work happens in the worktree `.worktrees/templates` (own .venv, made with `py -3.14 -m venv .venv` then `make install-dev`; `python3` does not exist on this machine)
- commits only through `bash ~/.claude/skills/commit/scripts/commit "guidance"` after staging explicit paths (it runs `make check`; slow, run it in the background)
- baseline DB copy for trying things: C:\quarantine\merged\schedulerdb-merged.sqlite (never the original)
- plugin source (5.9.6.1, commit 8c0c753) is in C:\quarantine\nina-ts\src; NINA profiles copies in C:\quarantine\nina-profiles-20261206

# Open work (2026-12-10)
1. branch claude/plan-order: two fixes, each with a test that fails on the old code
   - new exposure plans are created in template order (the plugin works through a target's plans by plan Id)
   - the version question at start-up left a blank Tk window behind
2. branch claude/templates (stacked on 1): template editor
   - requirements (user, voice, 2026-12-10): all templates of a profile in one table, every plugin field editable at once; add a template; copy from another profile (new profile: all templates; existing: chosen settings, e.g. moon avoidance); no special handling when the default exposure changes; HDR is just another template (e.g. "L HDR"); no delete, no reorder, no meta templates
   - field list and ranges come from the plugin's own form: Controls/DatabaseManager/ExposureTemplateView.xaml and Database/Schema/ExposureTemplate.cs
   - a new row must fill every column (the plugin's C# properties are not nullable)
3. evidence for the user: whole-database diff (tests/dbdiff.py) of a run on a copy of the real DB, screenshots, and if possible the real plugin (not installed on this laptop yet) reading the result

# Findings to report
- order: Target.OrderExposurePlans sorts a target's plans by plan Id (Target.cs:294); with filter switch frequency 0 (all 276 of the user's projects) RepeatUntilDoneExposureSelector takes the first plan that is not finished. So priority = order the plans were created on the target, not template order. 62 of 323 targets have plans in a different order than the templates. The planner's own load path (SchedulerPlanLoader -> GetActiveProjects) has no explicit sort; not proven there.
- the plugin has no way to reorder plans; reordering in our app would mean renumbering plan ids (acquired images refer to them): not built
