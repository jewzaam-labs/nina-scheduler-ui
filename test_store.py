import sqlite3, tempfile, unittest, os
from store import Store

DDL = """
create table project (Id integer primary key, profileId text, name text, state integer, priority integer);
create table target (Id integer primary key, name text, active integer, projectid integer);
create table exposuretemplate (Id integer primary key, profileId text, name text, defaultexposure real);
create table exposureplan (Id integer primary key, profileId text, exposure real, desired integer, acquired integer,
  accepted integer, targetid integer, exposureTemplateId integer, enabled integer default 1, guid text);
create table ruleweight (Id integer primary key, name text, weight real, projectid integer);
pragma user_version=23;
insert into exposuretemplate values (1,'P','L',15),(2,'P','R',60),(3,'P','S',300);
insert into project values (1,'P','M1+LRGB',1,0),(2,'P','M1+SHO',1,0),(3,'P','M2+LRGB',3,0);
insert into target values (1,'M1',1,1),(2,'M1',1,2),(3,'M2',1,3);
insert into exposureplan values (1,'P',-1,100,0,40,1,1,1,'g1');
"""

class T(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp(); self.path = os.path.join(d, "s.sqlite")
        c = sqlite3.connect(self.path); c.executescript(DDL); c.commit(); c.close()
        self.s = Store(self.path)
    def q(self, sql): return [tuple(r) for r in self.s.conn.execute(sql).fetchall()]

    def test_rows_filters_states(self):
        r = self.s.rows("P")
        self.assertEqual([x["name"] for x in r], ["M1"])           # M2 is state 3
        self.assertEqual(r[0]["cells"]["L"], (100, 40, 15))
    def test_hide_and_show(self):
        self.s.apply("P", {"M1": {"hidden": True}})
        self.assertEqual(self.q("select active from target where name='M1'"), [(0,), (0,)])
        self.assertEqual(self.s.rows("P"), [])
        self.assertEqual(len(self.s.rows("P", show_hidden=True)), 1)
        self.s.apply("P", {"M1": {"hidden": False}})
        self.assertEqual(len(self.s.rows("P")), 1)
    def test_counts_update_insert_group(self):
        self.s.apply("P", {"M1": {"counts": {"L": 120}}})
        self.assertEqual(self.q("select desired from exposureplan where Id=1"), [(120,)])
        # S has no plan and no config: group unknown -> must fail, nothing written
        with self.assertRaises(ValueError):
            self.s.apply("P", {"M1": {"counts": {"L": 5, "S": 30}}})
        self.assertEqual(self.q("select desired from exposureplan where Id=1"), [(120,)])
        self.assertEqual(self.q("select count(*) from exposureplan"), [(1,)])
    def test_insert_with_config_group(self):
        self.s.config = {"P": {"filter_groups": [{"name": "SHO", "filters": ["S"]}, {"name": "LRGB", "filters": ["L", "R"]}]}}
        self.s.apply("P", {"M1": {"counts": {"S": 30, "R": 0}}})
        self.assertEqual(self.q("select targetid, desired, exposure from exposureplan where Id>1"), [(2, 30, -1.0)])
        self.assertEqual(self.q("select change_count from db_changes"), [(1,)])
    def test_closed_group_project_refused(self):
        self.s.conn.execute("update project set state=3 where name='M1+SHO'")
        self.s.config = {"P": {"filter_groups": [{"name": "SHO", "filters": ["S"]}]}}
        with self.assertRaises(ValueError): self.s.plan_target("P", "M1", "S")
    def test_negative_rolls_back(self):
        with self.assertRaises(ValueError):
            self.s.apply("P", {"M1": {"hidden": True, "counts": {"L": -1}}})
        self.assertEqual(self.q("select active from target where Id=1"), [(1,)])
    def test_unknown_version_refused(self):
        self.s.conn.execute("pragma user_version=99"); self.s.conn.commit()
        with self.assertRaises(RuntimeError): Store(self.path)




class SyncTests(unittest.TestCase):
    """NINA saved-target sync and guid backfill, on a minimal schema."""
    def setUp(self):
        import json, tempfile
        d = tempfile.mkdtemp()
        self.path = os.path.join(d, "s.sqlite")
        c = sqlite3.connect(self.path)
        c.executescript("""
            create table project (Id integer primary key, profileId text, name text, state integer, priority integer, createdate integer,
              activedate integer, inactivedate integer, ditherevery integer, isMosaic integer default 0, guid text);
            create table target (Id integer primary key, name text, active integer, projectid integer, ra real, dec real, epochcode integer,
              rotation real, roi real, guid text);
            create table exposuretemplate (Id integer primary key, profileId text, name text, filtername text, defaultexposure real, guid text);
            create table exposureplan (Id integer primary key, profileId text, exposure real, desired integer, acquired integer, accepted integer,
              targetid integer, exposureTemplateId integer, enabled integer default 1, guid text);
            create table ruleweight (Id integer primary key, name text, weight real, projectid integer);
            pragma user_version=23;
            insert into project (Id,profileId,name,state,priority,ditherevery,guid) values (1,'P','M1+LRGB',1,0,7,'p1'),(2,'P','M1+SHO',1,0,3,'p2'),
              (3,'P','M2+LRGB',3,0,7,null),(4,'P','M9+LRGB',1,0,7,null),(5,'P','M9+SHO',1,0,3,null);
            insert into target (Id,name,active,projectid,ra,dec,rotation,epochcode,roi) values (1,'M1',1,1,1.0,2.0,0,2,100),(2,'M1',1,2,1.0,2.0,0,2,100),
              (3,'M2',1,3,5,5,0,2,100),(4,'M9',1,4,3.0,3.0,0,2,100),(5,'M9',1,5,3.0,3.0,0,2,100);
        """)
        c.commit(); c.close()
        cfg = os.path.join(d, "c.json")
        json.dump({"scheduler": {}, "profiles": [{"profile_id": "P", "profile_name": "P", "filter_groups": [
            {"name": "LRGB", "priority": 0, "ditherevery": 15, "filters": ["L", "R"]}, {"name": "SHO", "priority": 0, "ditherevery": 5, "filters": ["S"]}]}]}, open(cfg, "w"))
        self.s = Store(self.path, cfg)

    def q(self, sql): return [tuple(r) for r in self.s.conn.execute(sql).fetchall()]

    def test_plan_new_changed_gone(self):
        found = [{"name": "M1", "ra": 1.0, "dec": 2.0, "rotation": 0},          # unchanged
                 {"name": "M9", "ra": 3.5, "dec": 3.0, "rotation": 0},          # moved
                 {"name": "Bobs Nebula", "ra": 9, "dec": 9, "rotation": 0}]     # new
        p = self.s.sync_plan("P", found)
        self.assertEqual([t["name"] for t in p["new"]], ["Bobs Nebula"])
        self.assertEqual([t["name"] for t in p["changed"]], ["M9"])
        self.assertEqual(p["gone"], [])        # M2 is in a closed project (state 3), so not offered
        self.s.conn.execute("update project set state=1 where Id=3"); self.s.conn.commit()
        self.assertEqual(self.s.sync_plan("P", found)["gone"], ["M2"])

    def test_quote_insensitive_match(self):
        self.s.conn.execute("update target set name='Cat''s Paw' where Id=1"); self.s.conn.commit()
        self.assertEqual(self.s.sync_plan("P", [{"name": "Cats Paw", "ra": 1.0, "dec": 2.0, "rotation": 0}])["new"], [])

    def test_apply_creates_projects_targets_weights(self):
        t = {"name": "Mosaic Panel 1", "ra": 9.0, "dec": -9.0, "rotation": 12.0}
        log = self.s.apply_sync("P", create=[t, {**t, "name": "Mosaic Panel 2"}])
        self.assertEqual(self.q("select name, state, priority, ditherevery, isMosaic, length(guid) from project where name like 'Mosaic+%' order by name"),
                         [("Mosaic+LRGB", 1, 0, 15, 1, 36), ("Mosaic+SHO", 1, 0, 5, 1, 36)])        # config dither wins; one project per group, shared by panels
        self.assertEqual(self.q("select count(*), min(active), min(length(guid)), min(epochcode), min(roi) from target where name like 'Mosaic Panel%'"), [(4, 1, 36, 2, 100)])
        self.assertEqual(self.q("select count(*) from ruleweight"), [(16,)])
        self.assertEqual(self.q("select change_count from db_changes"), [(1,)])
        again = self.s.apply_sync("P", create=[t])                                                  # idempotent
        self.assertEqual(self.q("select count(*) from target where name='Mosaic Panel 1'"), [(2,)])

    def test_update_and_deactivate(self):
        self.s.apply_sync("P", update=[{"name": "M9", "ra": 4.0, "dec": 4.5, "rotation": 30}], deactivate=["M1"])
        self.assertEqual(self.q("select ra, dec, rotation from target where name='M9'"), [(4.0, 4.5, 30.0), (4.0, 4.5, 30.0)])
        self.assertEqual(self.q("select active from target where name='M1'"), [(0,), (0,)])

    def test_no_groups_refuses(self):
        self.s.config = {}
        self.s.conn.execute("delete from project where name like 'M9+%'"); self.s.conn.commit()
        with self.assertRaises(ValueError): self.s.apply_sync("P", create=[{"name": "X", "ra": 1, "dec": 1, "rotation": 0}])

    def test_guid_backfill(self):
        before = self.s.missing_guids(); self.assertGreater(sum(before.values()), 0)
        n = self.s.backfill_guids()
        self.assertEqual(n, sum(before.values())); self.assertEqual(self.s.missing_guids(), {})
        self.assertEqual(self.q("select guid from project where Id=1"), [("p1",)])                  # existing guids kept

class NinaTests(unittest.TestCase):
    def test_discover_and_parse(self):
        import json, tempfile, nina_targets as nt
        d = tempfile.mkdtemp(); tdir = os.path.join(d, "Targets"); os.makedirs(tdir)
        open(os.path.join(d, "abc.profile"), "w", encoding="utf-8").write(
            f'<Profile xmlns="http://schemas.datacontract.org/2004/07/NINA.Profile"><Id>abc</Id><Name>Rig</Name>'
            f'<SequenceSettings><SequencerTargetsFolder>{tdir}</SequencerTargetsFolder></SequenceSettings></Profile>')
        json.dump({"Target": {"TargetName": "Cat's \"Paw\" Panel 2", "PositionAngle": 15, "InputCoordinates": {
            "RAHours": 17, "RAMinutes": 30, "RASeconds": 36, "DecDegrees": -35, "DecMinutes": 30, "DecSeconds": 0, "NegativeDec": True}}},
            open(os.path.join(tdir, "a.json"), "w", encoding="utf-8"))
        open(os.path.join(tdir, "bad.json"), "w").write("{nope")
        r = nt.discover(d)["abc"]
        self.assertEqual(r["name"], "Rig"); self.assertEqual(len(r["errors"]), 1)
        t = r["targets"][0]
        self.assertEqual((t["name"], round(t["ra"], 4), round(t["dec"], 4), t["rotation"]), ("Cats Paw Panel 2", 17.51, -35.5, 15.0))
        self.assertEqual(nt.split_panel(t["name"]), ("Cats Paw", "2"))
if __name__ == "__main__": unittest.main()
