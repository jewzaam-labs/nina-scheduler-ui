import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from nina_scheduler_ui.config import AppConfig
from nina_scheduler_ui.store import NewSchemaVersion, Store
from tests.dbdiff import diff, snapshot
from tests.schema import EXPOSURETEMPLATE

DDL = (
    """
create table project (Id integer primary key, profileId text, name text, state
  integer, priority integer, createdate integer, activedate integer,
  inactivedate integer, isMosaic integer, guid text);
create table target (Id integer primary key, name text, active integer, projectid
  integer, ra real, dec real, epochcode integer, rotation real, roi real,
  guid text);
"""
    + EXPOSURETEMPLATE
    + """
create table exposureplan (Id integer primary key, profileId text, exposure real,
  desired integer, acquired integer,
  accepted integer, targetid integer, exposureTemplateId integer, enabled integer
  default 1, guid text);
create table ruleweight (Id integer primary key, name text, weight real, projectid
  integer);
pragma user_version=23;
insert into exposuretemplate (Id,profileId,name,filtername,defaultexposure)
  values (1,'P','L','L',15),(2,'P','R','R',60),(3,'P','S','S',300);
insert into project (Id,profileId,name,state,priority) values
  (1,'P','M1',1,0),(3,'P','M2',3,0);
insert into target (Id,name,active,projectid) values (1,'M1',1,1),(3,'M2',1,3);
insert into exposureplan values (1,'P',-1,100,0,40,1,1,1,'g1');
"""
)


class T(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.path = os.path.join(d, "s.sqlite")
        c = sqlite3.connect(self.path)
        c.executescript(DDL)
        c.commit()
        c.close()
        self.s = Store(self.path)
        self.addCleanup(self.s.close)

    def q(self, sql):
        return [tuple(r) for r in self.s.conn.execute(sql).fetchall()]

    def test_rows_filters_states(self):
        r = self.s.rows("P")
        self.assertEqual([x["name"] for x in r], ["M1"])  # M2 is state 3
        self.assertEqual(r[0]["cells"]["L"], (100, 40, 15))

    def test_hide_and_show(self):
        self.s.apply("P", {"M1": {"hidden": True}})
        self.assertEqual(self.q("select active from target where name='M1'"), [(0,)])
        self.assertEqual(self.s.rows("P"), [])
        self.assertEqual(len(self.s.rows("P", show_hidden=True)), 1)
        self.s.apply("P", {"M1": {"hidden": False}})
        self.assertEqual(len(self.s.rows("P")), 1)

    def test_hiding_leaves_a_same_named_target_in_a_closed_project_alone(self):
        self.s.conn.execute(
            "insert into target (Id,name,active,projectid) values (9,'M1',1,3)"
        )  # project 3 is closed: its targets are not listed
        self.s.conn.commit()
        before = snapshot(self.path)
        self.s.apply("P", {"M1": {"hidden": True}})
        changed = diff(before, snapshot(self.path))
        changed.pop(("db_changes", 1))
        self.assertEqual(changed, {("target", 1): {"active": (1, 0)}})

    def test_a_count_the_plugin_cannot_hold_is_refused(self):
        before = snapshot(self.path)
        with self.assertRaises(ValueError):
            self.s.apply("P", {"M1": {"counts": {"L": 2**31}}})
        self.assertEqual(diff(before, snapshot(self.path)), {})

    def test_counts_update_and_insert(self):
        self.s.apply("P", {"M1": {"counts": {"L": 120, "S": 30}}})
        self.assertEqual(
            self.q("select desired from exposureplan where Id=1"), [(120,)]
        )
        self.assertEqual(
            self.q(
                "select targetid, desired, exposure, length(guid) "
                "from exposureplan where Id>1"
            ),
            [(1, 30, -1.0, 36)],
        )  # new plan on the one target
        self.assertEqual(self.q("select change_count from db_changes"), [(1,)])
        with self.assertRaises(ValueError):  # unknown template: nothing written
            self.s.apply("P", {"M1": {"counts": {"L": 5, "X": 30}}})
        self.assertEqual(
            self.q("select desired from exposureplan where Id=1"), [(120,)]
        )

    def test_new_plans_follow_the_template_order_not_the_typing_order(self):
        before = snapshot(self.path)
        self.s.apply("P", {"M1": {"counts": {"S": 30, "R": 20}}})  # S typed first
        changed = diff(before, snapshot(self.path))
        self.assertEqual(
            {table for table, _ in changed}, {"exposureplan", "db_changes"}
        )
        new_plans = sorted(rowid for table, rowid in changed if table == "exposureplan")
        self.assertEqual(
            [changed["exposureplan", i]["exposureTemplateId"][1] for i in new_plans],
            [
                2,
                3,
            ],  # R (template 2) gets the lower plan id, so the plugin takes it first
        )

    def test_target_must_be_unique_and_open(self):
        with self.assertRaises(ValueError):
            self.s.plan_target("P", "M2", "L")  # M2 sits in a closed project
        self.s.conn.executescript(
            "insert into project (Id,profileId,name,state,priority) "
            "values (9,'P','M1 again',1,0); "
            "insert into target (Id,name,active,projectid) values (9,'M1',1,9);"
        )
        with self.assertRaises(ValueError):
            self.s.plan_target("P", "M1", "L")  # two projects hold an 'M1'

    def test_negative_rolls_back(self):
        with self.assertRaises(ValueError):
            self.s.apply("P", {"M1": {"hidden": True, "counts": {"L": -1}}})
        self.assertEqual(self.q("select active from target where Id=1"), [(1,)])

    def set_version(self, v):
        self.s.conn.execute(f"pragma user_version={v}")
        self.s.conn.commit()

    def test_new_version_with_the_structure_needs_the_users_say(self):
        self.set_version(99)
        with self.assertRaises(NewSchemaVersion) as cm:
            Store(self.path)
        self.assertEqual(cm.exception.version, 99)

    def test_an_accepted_version_opens(self):
        self.set_version(99)
        s = Store(self.path, settings=AppConfig({"accepted_schema_versions": [99]}))
        self.addCleanup(s.conn.close)

    def test_missing_structure_is_refused_even_for_a_known_version(self):
        self.s.conn.execute("alter table target drop column roi")
        self.s.conn.commit()
        with self.assertRaisesRegex(RuntimeError, "target.roi") as cm:
            Store(self.path)
        self.assertNotIsInstance(cm.exception, NewSchemaVersion)

    def test_missing_structure_is_refused_for_a_new_version_too(self):
        self.s.conn.execute("alter table exposureplan drop column desired")
        self.set_version(99)
        with self.assertRaisesRegex(RuntimeError, "exposureplan.desired") as cm:
            Store(self.path)
        self.assertNotIsInstance(cm.exception, NewSchemaVersion)


class SyncTests(unittest.TestCase):
    """NINA saved-target sync and guid backfill, on a minimal schema."""

    def setUp(self):
        import tempfile

        d = tempfile.mkdtemp()
        self.path = os.path.join(d, "s.sqlite")
        c = sqlite3.connect(self.path)
        c.executescript(
            """
            create table project (Id integer primary key, profileId text, name text,
  state integer, priority integer, createdate integer,
              activedate integer, inactivedate integer, ditherevery integer, isMosaic
  integer default 0, guid text);
            create table target (Id integer primary key, name text, active integer,
  projectid integer, ra real, dec real, epochcode integer,
              rotation real, roi real, guid text);
"""
            + EXPOSURETEMPLATE
            + """
            create table exposureplan (Id integer primary key, profileId text,
  exposure real, desired integer, acquired integer, accepted integer,
              targetid integer, exposureTemplateId integer, enabled integer default 1,
  guid text);
            create table ruleweight (Id integer primary key, name text, weight real,
  projectid integer);
            pragma user_version=23;
            insert into project (Id,profileId,name,state,priority,ditherevery,guid)
  values (1,'P','M1+LRGB',1,0,7,'p1'),(2,'P','M1+SHO',1,0,3,'p2'),
  (3,'P','M2+LRGB',3,0,7,null),(4,'P','M9+LRGB',1,0,7,null),(5,'P','M9+SHO',1,0,3,null);
            insert into target
  (Id,name,active,projectid,ra,dec,rotation,epochcode,roi) values
  (1,'M1',1,1,1.0,2.0,0,2,100),(2,'M1',1,2,1.0,2.0,0,2,100),
              (3,'M2',1,3,5,5,0,2,100),(4,'M9',1,4,3.0,3.0,0,2,100),(5,'M9',1,5,3.0,3.0,0,2,100);
        """
        )
        c.commit()
        c.close()
        self.s = Store(self.path)
        self.addCleanup(self.s.close)

    def q(self, sql):
        return [tuple(r) for r in self.s.conn.execute(sql).fetchall()]

    def test_plan_new_changed_gone(self):
        found = [
            {"name": "M1", "ra": 1.0, "dec": 2.0, "rotation": 0},  # unchanged
            {"name": "M9", "ra": 3.5, "dec": 3.0, "rotation": 0},  # moved
            {"name": "Bobs Nebula", "ra": 9, "dec": 9, "rotation": 0},
        ]  # new
        p = self.s.sync_plan("P", found)
        self.assertEqual([t["name"] for t in p["new"]], ["Bobs Nebula"])
        self.assertEqual([t["name"] for t in p["changed"]], ["M9"])
        self.assertEqual(
            p["gone"], []
        )  # M2 is in a closed project (state 3), so not offered
        self.s.conn.execute("update project set state=1 where Id=3")
        self.s.conn.commit()
        self.assertEqual(self.s.sync_plan("P", found)["gone"], ["M2"])

    def test_quote_insensitive_match(self):
        self.s.conn.execute("update target set name='Cat''s Paw' where Id=1")
        self.s.conn.commit()
        self.assertEqual(
            self.s.sync_plan(
                "P", [{"name": "Cats Paw", "ra": 1.0, "dec": 2.0, "rotation": 0}]
            )["new"],
            [],
        )

    def test_apply_creates_one_project_per_target(self):
        t = {"name": "Mosaic Panel 1", "ra": 9.0, "dec": -9.0, "rotation": 12.0}
        self.s.apply_sync(
            "P",
            create=[
                t,
                {**t, "name": "Mosaic Panel 2"},
                {"name": "Solo", "ra": 1, "dec": 2, "rotation": 0},
            ],
        )
        self.assertEqual(
            self.q(
                "select name, state, priority, isMosaic, length(guid) "
                "from project where Id>5 order by name"
            ),
            [("Mosaic", 1, 0, 1, 36), ("Solo", 1, 0, 0, 36)],
        )  # panels share a project; named without the panel suffix
        self.assertEqual(
            self.q(
                "select count(*), min(active), min(length(guid)), "
                "min(epochcode), min(roi) from target where Id>5"
            ),
            [(3, 1, 36, 2, 100)],
        )
        self.assertEqual(self.q("select count(*) from ruleweight"), [(16,)])
        self.assertEqual(self.q("select change_count from db_changes"), [(1,)])
        self.s.apply_sync("P", create=[t])  # idempotent
        self.assertEqual(
            self.q("select count(*) from target where name='Mosaic Panel 1'"), [(1,)]
        )

    def test_a_new_target_does_not_go_into_a_closed_project_of_that_name(self):
        before = snapshot(self.path)
        self.s.apply_sync(
            "P", create=[{"name": "M2+LRGB", "ra": 1, "dec": 2, "rotation": 0}]
        )  # project 3 is called M2+LRGB and is closed
        changed = diff(before, snapshot(self.path))
        (target,) = [cells for (t, _), cells in changed.items() if t == "target"]
        (project,) = [cells for (t, _), cells in changed.items() if t == "project"]
        self.assertEqual(project["state"], (None, 1))  # a new, active project
        self.assertNotEqual(target["projectid"][1], 3)

    def test_deactivate_leaves_a_closed_projects_target_alone(self):
        before = snapshot(self.path)
        self.s.apply_sync("P", deactivate=["M2"])  # M2 is only in closed project 3
        self.assertEqual(diff(before, snapshot(self.path)), {})

    def test_update_and_deactivate(self):
        self.s.apply_sync(
            "P",
            update=[{"name": "M9", "ra": 4.0, "dec": 4.5, "rotation": 30}],
            deactivate=["M1"],
        )
        self.assertEqual(
            self.q("select ra, dec, rotation from target where name='M9'"),
            [(4.0, 4.5, 30.0), (4.0, 4.5, 30.0)],
        )
        self.assertEqual(
            self.q("select active from target where name='M1'"), [(0,), (0,)]
        )

    def test_guid_backfill(self):
        before = self.s.missing_guids()
        self.assertGreater(sum(before.values()), 0)
        n = self.s.backfill_guids()
        self.assertEqual(n, sum(before.values()))
        self.assertEqual(self.s.missing_guids(), {})
        self.assertEqual(
            self.q("select guid from project where Id=1"), [("p1",)]
        )  # existing guids kept


class DryrunTests(unittest.TestCase):
    def setUp(self):
        base = SyncTests("test_guid_backfill")
        base.setUp()
        self.addCleanup(base.s.close)
        self.path = base.path
        self.s = Store(self.path, dryrun=True)
        self.addCleanup(self.s.close)
        self.q = base.q.__func__.__get__(self)

    def test_nothing_is_written(self):
        tables = ("target", "project", "exposureplan", "ruleweight")
        before = [self.q(f"select * from {t}") for t in tables]
        with self.assertLogs("nina_scheduler_ui.store", level="WARNING") as cm:
            lines = self.s.apply("P", {"M1": {"hidden": True}})
            sync = self.s.apply_sync("P", create=[{"name": "N"}])
            self.assertEqual(self.s.backfill_guids(), 0)
        self.assertEqual(lines, ["[DRYRUN] Would write M1: {'hidden': True}"])
        self.assertEqual(sync, ["[DRYRUN] Would sync 1 new, 0 moved, 0 inactive"])
        self.assertTrue(any("missing guids" in o for o in cm.output))
        self.assertEqual([self.q(f"select * from {t}") for t in tables], before)
        self.assertEqual(
            self.q("select name from sqlite_master where name='db_changes'"), []
        )


class NinaTests(unittest.TestCase):
    def test_a_negative_declination_keeps_its_sign_without_the_flag(self):
        import json
        import tempfile

        from nina_scheduler_ui import nina_targets as nt

        coords = {
            "RAHours": 1,
            "RAMinutes": 0,
            "RASeconds": 0,
            "DecDegrees": -18,
            "DecMinutes": 30,
            "DecSeconds": 0,
        }
        path = os.path.join(tempfile.mkdtemp(), "t.json")
        for flagged, expected in (
            (coords, -18.5),
            ({**coords, "NegativeDec": True}, -18.5),
        ):
            target = {"Target": {"TargetName": "T", "InputCoordinates": flagged}}
            Path(path).write_text(json.dumps(target))
            self.assertEqual(nt.parse_target(path)["dec"], expected)

    def test_discover_and_parse(self):
        import json
        import tempfile

        from nina_scheduler_ui import nina_targets as nt

        d = tempfile.mkdtemp()
        tdir = os.path.join(d, "Targets")
        os.makedirs(tdir)
        Path(os.path.join(d, "abc.profile")).write_text(
            '<Profile xmlns="http://schemas.datacontract.org/2004/07/NINA.Profile">'
            "<Id>abc</Id><Name>Rig</Name>"
            f"<SequenceSettings><SequencerTargetsFolder>{tdir}"
            "</SequencerTargetsFolder></SequenceSettings></Profile>"
        )
        Path(os.path.join(tdir, "a.json")).write_text(
            json.dumps(
                {
                    "Target": {
                        "TargetName": 'Cat\'s "Paw" Panel 2',
                        "PositionAngle": 15,
                        "InputCoordinates": {
                            "RAHours": 17,
                            "RAMinutes": 30,
                            "RASeconds": 36,
                            "DecDegrees": -35,
                            "DecMinutes": 30,
                            "DecSeconds": 0,
                            "NegativeDec": True,
                        },
                    }
                }
            )
        )
        Path(os.path.join(tdir, "bad.json")).write_text("{nope")
        r = nt.discover(d)["abc"]
        self.assertEqual(r["name"], "Rig")
        self.assertEqual(len(r["errors"]), 1)
        t = r["targets"][0]
        self.assertEqual(
            (t["name"], round(t["ra"], 4), round(t["dec"], 4), t["rotation"]),
            ("Cats Paw Panel 2", 17.51, -35.5, 15.0),
        )
        self.assertEqual(nt.split_panel(t["name"]), ("Cats Paw", "2"))


if __name__ == "__main__":
    unittest.main()
