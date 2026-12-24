import json
import logging
import os
import tempfile
import unittest
from unittest import mock

from nina_scheduler_ui import __main__ as app
from nina_scheduler_ui import config as appconfig
from nina_scheduler_ui import nina_targets, store as store_mod
from nina_scheduler_ui import sync_window


class ErrorHandlingTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        logging.getLogger().handlers.clear()

    def test_unusable_log_file_is_reported_not_raised(self):
        blocker = os.path.join(self.d, "file")
        open(blocker, "w").close()
        with mock.patch("nina_scheduler_ui.controller.report_error") as err:
            rc = app.main(
                [
                    "--config",
                    os.path.join(self.d, "c.json"),
                    "--log-file",
                    os.path.join(blocker, "sub", "app.log"),
                ]
            )
        self.assertEqual(rc, app.EXIT_ERROR)
        err.assert_called_once()

    def test_non_object_profile_entry_is_rejected(self):
        path = os.path.join(self.d, "c.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"profiles": {"P1": True}}, f)
        with self.assertRaisesRegex(ValueError, "P1"):
            appconfig.AppConfig.load(path)

    def test_unreadable_profile_and_target_are_logged(self):
        bad = os.path.join(self.d, "x.profile")
        with open(bad, "w") as f:
            f.write("<not xml")
        with self.assertLogs("nina_scheduler_ui.nina_targets", "WARNING") as cm:
            self.assertIsNone(nina_targets.profile_header(bad))
        self.assertIn("x.profile", cm.output[0])
        with open(os.path.join(self.d, "t.json"), "w") as f:
            f.write("{")
        with self.assertLogs("nina_scheduler_ui.nina_targets", "WARNING") as cm:
            out = nina_targets.load_folder(self.d)
        self.assertEqual(len(out["errors"]), 1)
        self.assertIn("t.json", cm.output[0])

    def test_plan_lines_handle_null_old_coordinates(self):
        h = {"ra": None, "dec": None, "rotation": None}
        with mock.patch.object(
            store_mod.Store, "_existing_targets", return_value={"m31": [h]}
        ):
            s = store_mod.Store.__new__(store_mod.Store)
            plan = s.sync_plan(
                "p", [{"name": "M31", "ra": 1.0, "dec": 2.0, "rotation": 3.0}]
            )
        self.assertEqual(plan["changed"][0]["old"], (0, 0, 0))
        sync_window.plan_lines(plan)


if __name__ == "__main__":
    unittest.main()
