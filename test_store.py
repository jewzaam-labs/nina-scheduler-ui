import sqlite3, tempfile, unittest, os
from store import Store

DDL = """
create table project (Id integer primary key, profileId text, name text, state integer, priority integer);
create table target (Id integer primary key, name text, active integer, projectid integer);
create table exposuretemplate (Id integer primary key, profileId text, name text, filtername text, defaultexposure real, gain integer, guid text);
create table exposureplan (Id integer primary key, profileId text, exposure real, desired integer, acquired integer,
  accepted integer, targetid integer, exposureTemplateId integer, enabled integer default 1, guid text);
create unique index exposureplan_uk1 on exposureplan (profileid, targetid, exposuretemplateid);
create table ruleweight (Id integer primary key, name text, weight real, projectid integer);
pragma user_version=23;
insert into exposuretemplate values (1,'P','L','L',15,100,'a'),(2,'P','R','R',60,100,'b'),(3,'P','S','S',300,100,'c');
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
        self.assertEqual(r[0]["cells"]["L"], (100, 40, 15.0, -1))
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
    def test_hdr_template_and_plan(self):
        self.s.config = {"P": {"filter_order": "L,R,S", "filter_groups": [{"name": "LRGB", "filters": ["L", "R"]}, {"name": "SHO", "filters": ["S"]}]}}
        self.assertEqual(self.s.add_template("P", "L", "L HDR", 5), "L HDR")
        self.assertEqual(self.q("select filtername, defaultexposure, gain from exposuretemplate where name='L HDR'"), [("L", 5.0, 100)])
        self.assertEqual(self.s.filters("P"), ["L", "L HDR", "R", "S"])        # variant right after its base
        self.assertEqual(self.s.base_templates("P"), ["L", "R", "S"])
        with self.assertRaises(ValueError): self.s.add_template("P", "L", "L HDR", 5)   # duplicate name
        with self.assertRaises(ValueError): self.s.add_template("P", "L", "L other", 5)   # same filter+length would double count
        with self.assertRaises(ValueError): self.s.add_template("P", "L", "L zero", 0)
        # plan on the variant goes to the LRGB project, same target as L; template default exposure
        self.s.apply("P", {"M1": {"counts": {"L HDR": 30}}})
        self.assertEqual(self.q("select desired, exposure, targetid from exposureplan where exposureTemplateId=4"), [(30, -1.0, 1)])
        self.assertEqual(self.s.rows("P")[0]["cells"]["L HDR"], (30, 0, 5.0, -1))
        # per-target override of the exposure, count unchanged elsewhere
        self.s.apply("P", {"M1": {"counts": {"L HDR": (30, 3)}}})
        self.assertEqual(self.s.rows("P")[0]["cells"]["L HDR"], (30, 0, 3.0, 3.0))
        # plain int keeps the override
        self.s.apply("P", {"M1": {"counts": {"L HDR": 40}}})
        self.assertEqual(self.s.rows("P")[0]["cells"]["L HDR"][3], 3.0)
        # back to the template default
        self.s.apply("P", {"M1": {"counts": {"L HDR": (40, -1)}}})
        self.assertEqual(self.s.rows("P")[0]["cells"]["L HDR"], (40, 0, 5.0, -1))
        self.assertEqual(self.q("select change_count from db_changes"), [(5,)])
    def test_negative_rolls_back(self):
        with self.assertRaises(ValueError):
            self.s.apply("P", {"M1": {"hidden": True, "counts": {"L": -1}}})
        self.assertEqual(self.q("select active from target where Id=1"), [(1,)])
    def test_unknown_version_refused(self):
        self.s.conn.execute("pragma user_version=99"); self.s.conn.commit()
        with self.assertRaises(RuntimeError): Store(self.path)

if __name__ == "__main__": unittest.main()
