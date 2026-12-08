status: done
next: wait for the user's review of the merged-DB UI; candidates: Sync "one project per target" check on a real NINA profile file, fill missing guids on the host DB, optional priority/rule-weight editing.

# Context
- project: nina-scheduler-ui (repo thelenorith/nina-scheduler-ui, private, main)
- baseline DB: merged scheduler DB the user produced with merge_projects.py on 2026-12-08 (copy in C:\quarantine\merged, original in drop in\data-management)
- tests: py -m unittest test_store test_merge_projects (28 pass)
- do not forget: never run the old scripts 4a-4d on the merged DB; UI and Sync assume one project per target; push after every commit
