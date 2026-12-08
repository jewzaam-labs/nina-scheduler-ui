import hashlib, os, sqlite3, tempfile, unittest

import merge_projects as mp

DDL = """
create table project (Id integer primary key, profileId text, name text, state integer, priority integer, ditherevery integer,
  isMosaic integer default 0, minimumtime integer default 30, minimumaltitude real default 0, maximumAltitude real default 0, meridianwindow integer default 0,
  filterswitchfrequency integer default 0, usecustomhorizon integer default 1, horizonoffset real default 0, enablegrader integer default 0, smartexposureorder integer default 0);
create table target (Id integer primary key, name text, active integer, projectid integer, ra real, dec real, rotation real);
create table exposuretemplate (Id integer primary key, profileId text, name text, filtername text, ditherevery integer default -1);
create table exposureplan (Id integer primary key, profileId text, exposure real default -1, desired integer, acquired integer, accepted integer,
  targetid integer, exposureTemplateId integer, enabled integer default 1);
create unique index exposureplan_uk1 on exposureplan (profileid, targetid, exposuretemplateid);
create table ruleweight (Id integer primary key, name text, weight real, projectid integer);
create table acquiredimage (Id integer primary key, projectId integer, targetId integer, exposureId integer);
create table flathistory (Id integer primary key, targetId integer);
create table overrideexposureorderitem (Id integer primary key, targetid integer);
create table filtercadenceitem (Id integer primary key, targetid integer);
pragma user_version=23;
insert into exposuretemplate values (1,'P','L','L',-1),(2,'P','R','R',-1),(3,'P','S','S',-1),(4,'P','H','H',7);
"""


def make(extra=""):
    path = os.path.join(tempfile.mkdtemp(), "s.sqlite")
    c = sqlite3.connect(path); c.executescript(DDL + extra); c.commit(); c.close()
    return path


def q(path, sql):
    c = sqlite3.connect(path); r = c.execute(sql).fetchall(); c.close(); return r


# M1: LRGB (dither 15, 2 plans, Active) + SHO (dither 5, 1 plan, Draft); M2: only an LRGB project (lone); M3 mosaic: two panels in both groups
PAIR = """
insert into project values (1,'P','M1+LRGB',1,2,15,0,30,0,0,0,0,1,0,0,0),(2,'P','M1+SHO',0,1,5,0,30,0,0,0,0,1,0,0,0),
  (3,'P','M2+LRGB',3,0,15,0,30,0,0,0,0,1,0,0,0),(4,'P','M3+LRGB',1,0,15,1,30,0,0,0,0,1,0,0,0),(5,'P','M3+SHO',1,0,5,1,30,0,0,0,0,1,0,0,0),
  (6,'P','X+LRGB',1,0,15,0,30,0,0,0,0,1,0,0,0),(7,'P','Y+SHO',1,0,5,0,30,0,0,0,0,1,0,0,0);
insert into target values (1,'M1',1,1,1,2,0),(2,'M1',1,2,1,2,0),(3,'M2',1,3,5,5,0),(4,'M3 Panel 1',1,4,9,9,0),(5,'M3 Panel 2',1,4,9,9,0),
  (6,'M3 Panel 1',1,5,9,9,0),(7,'M3 Panel 2',0,5,9,9,0),(8,'X',1,6,0,0,0),(9,'Y',1,7,0,0,0);
insert into exposureplan (Id,profileId,desired,acquired,accepted,targetid,exposureTemplateId) values
  (1,'P',100,10,10,1,1),(2,'P',50,5,5,1,2),(3,'P',30,3,3,2,3),(4,'P',20,0,0,4,1),(5,'P',20,0,0,6,3),(6,'P',10,0,0,3,1);
insert into ruleweight (name,weight,projectid) select 'Project Priority',100,Id from project;
insert into acquiredimage values (1,2,2,3); insert into flathistory values (1,2);
insert into overrideexposureorderitem values (1,1),(2,2),(3,9); insert into filtercadenceitem values (1,2);
"""


class MergeTests(unittest.TestCase):
    def go(self, path, **kw):
        out = []
        rc = mp.run(path, out=out.append, **kw)
        return rc, "\n".join(out)

    def test_dry_run_writes_nothing(self):
        p = make(PAIR); h = hashlib.sha256(open(p, "rb").read()).hexdigest()
        rc, text = self.go(p)
        self.assertEqual(rc, 0); self.assertIn("DRY RUN", text)
        self.assertEqual(hashlib.sha256(open(p, "rb").read()).hexdigest(), h)

    def test_merge(self):
        p = make(PAIR); rc, text = self.go(p, apply=True)
        self.assertEqual(rc, 0, text)
        self.assertEqual(q(p, "select name, state, priority, isMosaic from project order by name"),
                         [("M1", 1, 2, 0), ("M2", 3, 0, 0), ("M3", 1, 0, 1), ("X", 1, 0, 0), ("Y", 1, 0, 0)])
        self.assertEqual(q(p, "select count(*) from target where name='M1'"), [(1,)])                   # twin targets joined
        self.assertEqual(q(p, "select count(*) from exposureplan where targetid=1"), [(3,)])            # plans of both groups on one target
        self.assertEqual(q(p, "select count(*), sum(active) from target where name like 'M3 Panel%'"), [(2, 2)])  # panels kept, active = any
        self.assertEqual(q(p, "select projectId, targetId from acquiredimage"), [(1, 1)])               # remapped to survivor
        self.assertEqual(q(p, "select targetId from flathistory"), [(1,)])
        self.assertEqual(q(p, "select count(*) from overrideexposureorderitem where targetid in (1,2)"), [(0,)])   # touched targets cleaned
        self.assertEqual(q(p, "select count(*) from overrideexposureorderitem where targetid=9"), [(1,)])         # untouched lone target kept
        self.assertEqual(q(p, "select count(*) from ruleweight"), [(5,)])
        self.assertEqual(q(p, "select change_count from db_changes"), [(1,)])
        self.assertEqual(sorted(f.rsplit(".", 1)[1] for f in os.listdir(os.path.join(os.path.dirname(p), "schedulerdb-backups"))), ["sql", "sqlite"])   # backup + the SQL that was applied

    def test_dither_moves_to_templates_and_is_preserved(self):
        p = make(PAIR); before = mp.effective_dither(sqlite3.connect(p))
        self.assertEqual(self.go(p, apply=True)[0], 0)
        self.assertEqual(q(p, "select name, ditherevery from exposuretemplate order by Id"), [("L", 15), ("R", 15), ("S", 5), ("H", 7)])   # H had a value: untouched
        c = sqlite3.connect(p); self.assertEqual(mp.effective_dither(c), before)

    def test_state_rules(self):
        p = make(PAIR); self.go(p, apply=True)
        # M1: Active with plans + Draft with plans -> Active; M2: lone Closed stays Closed
        self.assertEqual(q(p, "select state from project where name in ('M1','M2') order by name"), [(1,), (3,)])
        p = make(PAIR); sqlite3.connect(p).executescript("update project set state=3 where Id=1; update project set state=2 where Id=2;")
        c = sqlite3.connect(p); c.execute("update project set state=3 where Id=1"); c.execute("update project set state=2 where Id=2"); c.commit(); c.close()
        self.go(p, apply=True)
        self.assertEqual(q(p, "select state from project where name='M1'"), [(3,)])                      # highest of the projects that have plans

    def test_idempotent(self):
        p = make(PAIR); self.go(p, apply=True)
        rc, text = self.go(p, apply=True)
        self.assertEqual(rc, 0); self.assertIn("0 sets merged", text)

    def test_nonempty_plan_clash_aborts_and_rolls_back(self):
        p = make(PAIR); c = sqlite3.connect(p)
        c.execute("insert into exposureplan (Id,profileId,desired,acquired,accepted,targetid,exposureTemplateId) values (9,'P',5,0,0,2,1)"); c.commit(); c.close()   # SHO twin also plans L
        h = q(p, "select count(*) from project")
        rc, text = self.go(p, apply=True)
        self.assertEqual(rc, 3); self.assertIn("resolve by hand", text)
        self.assertEqual(q(p, "select count(*) from project"), h)

    def test_empty_clash_is_dropped(self):
        p = make(PAIR); c = sqlite3.connect(p)
        c.execute("insert into exposureplan (Id,profileId,desired,acquired,accepted,targetid,exposureTemplateId) values (9,'P',0,0,0,2,1)"); c.commit(); c.close()
        rc, _ = self.go(p, apply=True)
        self.assertEqual(rc, 0); self.assertEqual(q(p, "select count(*) from exposureplan where targetid=1 and exposureTemplateId=1"), [(1,)])

    def test_dither_conflict_majority_and_reported(self):
        extra = PAIR + "insert into project values (8,'P','Z+LRGB',1,0,10,0,30,0,0,0,0,1,0,0,0); insert into target values (10,'Z',1,8,1,1,0); insert into exposureplan (Id,profileId,desired,acquired,accepted,targetid,exposureTemplateId) values (11,'P',5,0,0,10,1);"
        extra += "insert into project values (9,'P','W+LRGB',1,0,10,0,30,0,0,0,0,1,0,0,0); insert into target values (11,'W',1,9,1,1,0); insert into exposureplan (Id,profileId,desired,acquired,accepted,targetid,exposureTemplateId) values (12,'P',5,0,0,11,1);"
        p = make(extra); rc, text = self.go(p, apply=True)
        self.assertEqual(rc, 0, text); self.assertIn("DITHER CONFLICTS", text)
        self.assertEqual(q(p, "select ditherevery from exposuretemplate where name='L'"), [(15,)])   # 3 projects use 15, 2 use 10
        self.assertIn("Z+LRGB", text); self.assertNotIn("M1+LRGB,", text)                                       # the losers are named

    def test_no_merge_and_unused_templates(self):
        p = make(PAIR); rc, text = self.go(p, apply=True, merge=False, unused_dither=9)
        self.assertEqual(rc, 0); self.assertEqual(q(p, "select count(*) from project"), [(7,)])
        self.assertEqual(q(p, "select ditherevery from exposuretemplate where name='R'"), [(15,)])
        p = make(PAIR); c = sqlite3.connect(p); c.execute("insert into exposuretemplate values (5,'P','B','B',-1)"); c.commit(); c.close()
        rc, text = self.go(p, apply=True, unused_dither=9); self.assertEqual(q(p, "select ditherevery from exposuretemplate where name='B'"), [(9,)])
        p = make(PAIR); c = sqlite3.connect(p); c.execute("insert into exposuretemplate values (5,'P','B','B',-1)"); c.commit(); c.close()
        rc, text = self.go(p, apply=True); self.assertEqual(q(p, "select ditherevery from exposuretemplate where name='B'"), [(-1,)]); self.assertIn("still at -1", text)

    def test_empty_name_projects_skipped(self):
        p = make(PAIR + "insert into project values (20,'P','+LRGB',0,0,15,0,30,0,0,0,0,1,0,0,0),(21,'P','+SHO',0,0,5,0,30,0,0,0,0,1,0,0,0);")
        rc, text = self.go(p, apply=True)
        self.assertEqual(rc, 0); self.assertIn("empty target name", text)
        self.assertEqual(q(p, "select count(*) from project where name in ('+LRGB','+SHO')"), [(2,)])

    def test_report_lists_before_and_after_by_project(self):
        p = make(PAIR); rc, text = self.go(p)
        self.assertIn("== ", text); self.assertIn("LRGB 15", text); self.assertIn("SHO 5", text)
        line = next(l for l in text.splitlines() if l.strip().startswith("M1 "))
        self.assertIn("LRGB 15   SHO 5", line); self.assertIn("->  LRGB 15   SHO 5", line)         # preserved, no asterisk

    def test_unused_template_inferred_from_sibling_and_group(self):
        # B2 is a second template of filter L (no plans): inherits L's value. Q-profile template R has no plans but its group is LRGB
        # (plans of filter R sit in LRGB projects of profile P), and Q's LRGB projects dither at 12.
        extra = ("insert into exposuretemplate values (5,'P','L2','L',-1),(6,'Q','R','R',-1);"
                 "insert into project values (30,'Q','A+LRGB',1,0,12,0,30,0,0,0,0,1,0,0,0),(31,'Q','B+LRGB',1,0,12,0,30,0,0,0,0,1,0,0,0),(32,'Q','C+LRGB',1,0,12,0,30,0,0,0,0,1,0,0,0);")
        p = make(PAIR + extra); rc, text = self.go(p, apply=True)
        self.assertEqual(rc, 0, text)
        self.assertEqual(q(p, "select name, profileId, ditherevery from exposuretemplate where Id in (5,6) order by Id"), [("L2", "P", 15), ("R", "Q", 12)])
        self.assertIn("no plans use it", text); self.assertNotIn("still at -1", text)

    def test_profile_without_projects(self):
        p = make(PAIR + "insert into exposuretemplate values (7,'EMPTY','L','L',-1);")
        rc, text = self.go(p, apply=True); self.assertEqual(rc, 0, text)
        self.assertEqual(q(p, "select ditherevery from exposuretemplate where Id=7"), [(-1,)]); self.assertIn("profile has no projects", text)
        rc, text = self.go(p, apply=True, unused_dither=6)
        self.assertEqual(q(p, "select ditherevery from exposuretemplate where Id=7"), [(6,)])

    def test_dry_run_sql_replays_to_the_same_result_as_apply(self):
        extra = "insert into exposuretemplate values (5,'P','L2','L',-1);"
        a, b = make(PAIR + extra), make(PAIR + extra)
        h = hashlib.sha256(open(a, "rb").read()).hexdigest()
        out = []; mp.run(a, out=out.append)                                        # dry run: prints the SQL
        text = chr(10).join(out); self.assertEqual(hashlib.sha256(open(a, "rb").read()).hexdigest(), h)
        sql = text[text.index("BEGIN;"):]; self.assertTrue(sql.rstrip().endswith("COMMIT;"))
        self.assertIn("-- merge: M1", sql)
        c = sqlite3.connect(a); c.executescript(sql); c.close()                   # replay the printed SQL on the untouched copy
        mp.run(b, apply=True, out=lambda *_: None)                                # versus the real apply on an identical copy
        for t in ("project", "target", "exposureplan", "exposuretemplate", "ruleweight", "acquiredimage", "flathistory", "overrideexposureorderitem", "db_changes"):
            self.assertEqual(q(a, f"select * from {t} order by 1"), q(b, f"select * from {t} order by 1"), t)

    def test_squash_keeps_literals(self):
        self.assertEqual(mp.squash("update  project\n   set name='a  b'  where Id=1"), "update project set name='a  b' where Id=1")
        self.assertEqual(mp.squash("x='it''s  ok'  and"), "x='it''s  ok' and")

    def test_unknown_schema_refused(self):
        p = make(PAIR); c = sqlite3.connect(p); c.execute("pragma user_version=99"); c.close()
        rc, text = self.go(p, apply=True); self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
