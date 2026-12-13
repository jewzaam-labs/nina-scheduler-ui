import json
from pathlib import Path
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

from nina_scheduler_ui import config as appconfig
from nina_scheduler_ui import controller
from nina_scheduler_ui.store import Store
from tests.schema import EXPOSURETEMPLATE

DB = (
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
  desired integer, acquired integer, accepted integer, targetid integer,
  exposureTemplateId integer, enabled integer, guid text);
create table ruleweight (Id integer primary key, name text, weight real,
  projectid integer);
pragma user_version=23;
insert into project (Id,profileId,name,state,priority) values
  (1,'A','M1',1,0),(2,'B','M2',1,0),(3,'A','M3',3,0);
insert into target (Id,name,active,projectid) values
  (1,'M1',1,1),(2,'M2',1,2),(3,'M3',1,3);
insert into exposuretemplate (Id,profileId,name,filtername,defaultexposure)
  values (1,'A','L','L',15),(2,'C','L','L',15);
"""
)
XML = (
    '<Profile xmlns="http://schemas.datacontract.org/2004/07/NINA.Profile">'
    "<Id>{i}</Id><Name>{n}</Name><SequenceSettings>"
    "<SequencerTargetsFolder>{f}</SequencerTargetsFolder>"
    "</SequenceSettings></Profile>"
)


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.db = os.path.join(self.d, "s.sqlite")
        c = sqlite3.connect(self.db)
        c.executescript(DB)
        c.commit()
        c.close()
        self.nina = os.path.join(self.d, "Profiles")
        os.makedirs(self.nina)
        for i, n in (("A", "Rig A"), ("D", "Only in NINA")):
            Path(os.path.join(self.nina, i + ".profile")).write_text(
                XML.format(i=i, n=n, f=os.path.join(self.d, "T" + i))
            )
        self.path = os.path.join(self.d, "cfg", "config.json")

    def cfg(self, **kw):
        c = appconfig.AppConfig.load(self.path)
        c["scheduler_db"], c["nina_profiles_dir"] = self.db, self.nina
        for k, v in kw.items():
            c[k] = v
        return c

    def test_first_run_creates_defaults(self):
        c = appconfig.AppConfig.load(self.path)
        self.assertTrue(os.path.isfile(self.path))
        self.assertTrue(
            c["scheduler_db"].endswith(
                os.path.join("NINA", "SchedulerPlugin", "schedulerdb.sqlite")
            )
        )
        self.assertTrue(
            c["nina_profiles_dir"].endswith(os.path.join("NINA", "Profiles"))
        )
        self.assertEqual(c["profiles"], {})
        self.assertEqual(
            sorted(json.load(open(self.path))),
            [
                "accepted_schema_versions",
                "nina_profiles_dir",
                "profiles",
                "scheduler_db",
            ],
        )  # nothing else is configurable

    def test_round_trip_and_partial_file(self):
        c = self.cfg()
        c.set_enabled("A", False)
        c.save()
        c2 = appconfig.AppConfig.load(self.path)
        self.assertFalse(c2.enabled("A"))
        self.assertTrue(c2.enabled("B"))
        Path(self.path).write_text(
            json.dumps({"scheduler_db": "x"})
        )  # a hand-written file only needs the keys it changes
        c3 = appconfig.AppConfig.load(self.path)
        self.assertEqual(c3["scheduler_db"], "x")
        self.assertEqual(c3["profiles"], {})

    def test_profiles_enabled_and_labels(self):
        c = self.cfg()
        s = Store(self.db, settings=c)
        self.addCleanup(s.close)
        self.assertEqual(
            s.profiles(), [("B", "B"), ("A", "Rig A")]
        )  # sorted by label; NINA name, else the id
        c.set_enabled("A", False)
        self.assertEqual(
            s.profiles(), [("B", "B")]
        )  # disabled profiles vanish from the list
        self.assertEqual(
            sorted((i, d, n) for i, _, d, n in s.all_profiles()),
            [
                ("A", True, True),
                ("B", True, False),
                ("C", True, False),
                ("D", False, True),
            ],
        )

    def test_equal_labels_get_the_id(self):
        Path(os.path.join(self.nina, "B.profile")).write_text(
            XML.format(i="B", n="Rig A", f="")
        )  # same name as profile A
        s = Store(self.db, settings=self.cfg())
        self.addCleanup(s.close)
        self.assertEqual(
            s.profiles(),
            [("A", "Rig A (A)"), ("B", "Rig A (B)")],
        )

    def test_unusable_config_files_are_reported(self):
        os.makedirs(os.path.dirname(self.path))
        for text, part in (
            ("{nope", "cannot read"),
            ("[1]", "top level"),
            ('{"scheduler_db": 3}', "scheduler_db"),
            ('{"profiles": []}', "profiles"),
            ('{"accepted_schema_versions": [[23]]}', "accepted_schema_versions"),
        ):
            Path(self.path).write_text(text)
            with self.assertRaises(ValueError) as e:
                appconfig.AppConfig.load(self.path)
            self.assertIn(part, str(e.exception), text)

    def test_unknown_keys_are_dropped(self):
        os.makedirs(os.path.dirname(self.path))
        Path(self.path).write_text(json.dumps({"scheduler_db": "x", "junk": 1}))
        self.assertNotIn("junk", appconfig.AppConfig.load(self.path).data)

    def test_dryrun_creates_and_writes_nothing(self):
        with self.assertLogs("nina_scheduler_ui.config", level="WARNING") as cm:
            c = appconfig.AppConfig.load(self.path, dryrun=True)
            c.save()
            appconfig.write_json(self.path, {}, dryrun=True)
        self.assertFalse(os.path.exists(os.path.dirname(self.path)))
        self.assertIn("[DRYRUN] Would write", cm.output[0])
        self.assertEqual(c["profiles"], {})

    def test_save_is_atomic(self):
        c = self.cfg()
        c.save()
        self.assertEqual(
            os.listdir(os.path.dirname(self.path)), ["config.json"]
        )  # no temp file left behind
        with mock.patch("os.replace", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                c.save()
        self.assertEqual(
            json.load(open(self.path))["scheduler_db"], c["scheduler_db"]
        )  # the old file is intact

    def test_defaults_are_sandboxed(self):
        sandbox = os.environ["LOCALAPPDATA"]
        self.assertTrue(appconfig.DEFAULT_PATH.startswith(sandbox))
        self.assertTrue(appconfig.DEFAULTS["scheduler_db"].startswith(sandbox))

    def test_failed_write_removes_its_temp_file(self):
        os.makedirs(os.path.dirname(self.path))
        with mock.patch("os.replace", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                appconfig.write_json(self.path, {"a": 1})
        self.assertEqual(os.listdir(os.path.dirname(self.path)), [])

    def test_accepting_a_version_saves_only_that_setting(self):
        c = self.cfg()  # scheduler_db is a run-only override of the default
        c.accept_version(99)
        saved = json.load(open(self.path))
        self.assertEqual(saved["accepted_schema_versions"], [99])
        self.assertNotEqual(saved["scheduler_db"], self.db)
        self.assertEqual(c["accepted_schema_versions"], [99])

    def set_version(self, v):
        con = sqlite3.connect(self.db)
        con.execute(f"pragma user_version={v}")
        con.commit()
        con.close()

    def test_a_new_version_is_used_only_after_the_user_says_yes(self):
        self.set_version(99)
        c = self.cfg()
        with mock.patch.object(controller, "_ask_yes_no", return_value=True) as ask:
            s = controller.open_store(c)
            s.conn.close()
            ask.assert_called_once()
            s = controller.open_store(c)  # remembered: no second question
            s.conn.close()
            ask.assert_called_once()
        self.assertEqual(json.load(open(self.path))["accepted_schema_versions"], [99])

    def test_a_new_version_is_refused_when_the_user_says_no(self):
        self.set_version(99)
        c = self.cfg()
        with mock.patch.object(controller, "_ask_yes_no", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "not accepted"):
                controller.open_store(c)
        self.assertEqual(c["accepted_schema_versions"], [])

    def test_a_known_version_is_not_asked_about(self):
        with mock.patch.object(controller, "_ask_yes_no") as ask:
            controller.open_store(self.cfg()).conn.close()
        ask.assert_not_called()

    def test_the_question_before_the_main_window_leaves_no_window_behind(self):
        tk = controller.tk
        root = mock.Mock()

        def make_root():  # like the real tk.Tk(): the first root becomes the default
            tk._default_root = root
            return root

        with (
            mock.patch.object(tk, "_default_root", None),
            mock.patch.object(tk, "Tk", side_effect=make_root),
            mock.patch.object(controller.messagebox, "askyesno", return_value=True),
        ):
            self.assertTrue(controller._ask_yes_no("title", "text"))
        root.withdraw.assert_called_once()
        root.destroy.assert_called_once()


if __name__ == "__main__":
    unittest.main()
