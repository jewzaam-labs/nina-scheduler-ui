status: done
next: wait for the user's review of the merged-DB UI; candidates: Sync "one project per target" check on a real NINA profile file, fill missing guids on the host DB, optional priority/rule-weight editing.

# Context
- project: nina-scheduler-ui (repo thelenorith/nina-scheduler-ui, private, main)
- baseline DB: merged scheduler DB the user produced with a one-time merge script on 2026-12-08 (script deleted, in git history before 'remove merge_projects.py') (copy in C:\quarantine\merged, original in drop in\data-management)
- tests: py -m unittest test_store test_config test_cli
- do not forget: never run the old scripts 4a-4d on the merged DB; UI and Sync assume one project per target; push after every commit
