import json, os, sqlite3, tempfile, unittest

import appconfig
from store import Store

DB = """
create table project (Id integer primary key, profileId text, name text, state integer, priority integer);
create table target (Id integer primary key, name text, active integer, projectid integer);
create table exposuretemplate (Id integer primary key, profileId text, name text, filtername text, defaultexposure real);
create table exposureplan (Id integer primary key, profileId text, exposure real, desired integer, acquired integer, accepted integer, targetid integer, exposureTemplateId integer);
pragma user_version=23;
insert into project values (1,'A','M1',1,0),(2,'B','M2',1,0),(3,'A','M3',3,0);
insert into target values (1,'M1',1,1),(2,'M2',1,2),(3,'M3',1,3);
insert into exposuretemplate values (1,'A','L','L',15),(2,'C','L','L',15);
"""
XML = '<Profile xmlns="http://schemas.datacontract.org/2004/07/NINA.Profile"><Id>{i}</Id><Name>{n}</Name><SequenceSettings><SequencerTargetsFolder>{f}</SequencerTargetsFolder></SequenceSettings></Profile>'


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.db = os.path.join(self.d, "s.sqlite")
        c = sqlite3.connect(self.db); c.executescript(DB); c.commit(); c.close()
        self.nina = os.path.join(self.d, "Profiles"); os.makedirs(self.nina)
        for i, n in (("A", "Rig A"), ("D", "Only in NINA")):
            open(os.path.join(self.nina, i + ".profile"), "w", encoding="utf-8").write(XML.format(i=i, n=n, f=os.path.join(self.d, "T" + i)))
        self.path = os.path.join(self.d, "cfg", "config.json")

    def cfg(self, **kw):
        c = appconfig.AppConfig.load(self.path)
        c["scheduler_db"], c["nina_profiles_dir"] = self.db, self.nina
        for k, v in kw.items(): c[k] = v
        return c

    def test_first_run_creates_defaults(self):
        c = appconfig.AppConfig.load(self.path)
        self.assertTrue(os.path.isfile(self.path))
        self.assertTrue(c["scheduler_db"].endswith(os.path.join("NINA", "SchedulerPlugin", "schedulerdb.sqlite")))
        self.assertTrue(c["nina_profiles_dir"].endswith(os.path.join("NINA", "Profiles")))
        self.assertEqual((c["backups_to_keep"], c["states_shown"], c["profiles"]), (20, [0, 1], {}))

    def test_round_trip_and_partial_file(self):
        c = self.cfg(); c.set_profile("A", enabled=False, name="X"); c.save()
        c2 = appconfig.AppConfig.load(self.path)
        self.assertFalse(c2.enabled("A")); self.assertTrue(c2.enabled("B"))
        open(self.path, "w").write(json.dumps({"backups_to_keep": 3}))             # a hand-written file only needs the keys it changes
        c3 = appconfig.AppConfig.load(self.path); self.assertEqual((c3["backups_to_keep"], c3["states_shown"]), (3, [0, 1]))

    def test_profiles_enabled_and_labels(self):
        c = self.cfg(); s = Store(self.db, settings=c)
        self.assertEqual(s.profiles(), [("B", "B"), ("A", "Rig A")])               # sorted by label; NINA name, else the id
        c.set_profile("B", name="Rig B"); c.set_profile("A", enabled=False)
        self.assertEqual(s.profiles(), [("B", "Rig B")])                           # disabled profiles vanish from the list
        self.assertEqual(sorted((i, d, n) for i, _, d, n in s.all_profiles()), [("A", True, True), ("B", True, False), ("C", True, False), ("D", False, True)])

    def test_states_shown_and_filter_order(self):
        s = Store(self.db, settings=self.cfg())
        self.assertEqual([r["name"] for r in s.rows("A")], ["M1"])
        s2 = Store(self.db, settings=self.cfg(states_shown=[0, 1, 3]))
        self.assertEqual(sorted(r["name"] for r in s2.rows("A")), ["M1", "M3"])
        c = self.cfg(); c.set_profile("A", filter_order="R,L")
        self.assertEqual(Store(self.db, settings=c).filters("A"), ["L"])

    def test_backup_dir_and_keep(self):
        c = self.cfg(backup_dir=os.path.join(self.d, "bk"), backups_to_keep=2); s = Store(self.db, settings=c)
        for _ in range(4):
            s.backup(); import time; time.sleep(1.1)
        self.assertEqual(len(os.listdir(os.path.join(self.d, "bk"))), 2)


if __name__ == "__main__":
    unittest.main()
