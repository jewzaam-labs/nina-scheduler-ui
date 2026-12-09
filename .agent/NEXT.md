status: done
next: wait for the user's review; candidates: try --scale on the real laptop display, Sync "one project per target" check on a real NINA profile file, optional priority/rule-weight editing.

# Context
- project: nina-scheduler-ui (repo thelenorith/nina-scheduler-ui, private, main)
- baseline DB: merged scheduler DB the user produced with a one-time merge script on 2026-12-08 (script deleted, in git history) (copy in C:\quarantine\merged, original in drop in\data-management)
- standards audit (Findings-standards.*) fully applied 2026-12-08: layout nina_scheduler_ui/, CLI flags, model/controller/windows, DPI, complexity, black/flake8/mypy/xenon, coverage > 80 %
- checks: `make check` (needs `make`; or run the commands in make/test.mk with `.venv\Scripts\python -m ...`)
- e2e: C:\quarantine\e2e.py drives the real UI against a COPY (copy C:\quarantine\merged\schedulerdb-merged.sqlite to C:\quarantine\uitest\schedulerdb.sqlite first; `bash C:\quarantine\rune2e.sh` does both). Expected: edit/discard/save work, Sync creates 4 targets with 8 rule weights each, guid fill 418 then 0, disabling a profile hides it
- known flake: Tk intermittently fails to read its own tcl files (Defender-like lock) when many Tk() are created; GUI tests share one root to avoid it
- deviations from the standards: see decisions.md
- do not forget: never run the old scripts 4a-4d on the merged DB; UI and Sync assume one project per target; push after every commit
