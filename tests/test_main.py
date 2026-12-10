import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from nina_scheduler_ui import __main__ as app
from nina_scheduler_ui import config as appconfig


class MainTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.cfg_path = os.path.join(self.d, "config.json")
        self.state = os.path.join(self.d, "state.json")

    def run_main(self, *argv):
        with (
            mock.patch("nina_scheduler_ui.controller.AppController") as App,
            mock.patch("nina_scheduler_ui.store.Store") as Store,
            mock.patch("nina_scheduler_ui.controller.report_error") as err,
            mock.patch.object(app.log, "setup_logging") as self.setup,
        ):
            rc = app.main(["--config", self.cfg_path, "--state", self.state, *argv])
        return rc, App, Store, err

    def test_overrides_reach_the_store_and_the_window(self):
        rc, App, Store, err = self.run_main("--db", "X.sqlite", "--nina-profiles", "P")
        self.assertEqual(rc, app.EXIT_SUCCESS)
        Store.assert_called_once()
        self.assertEqual(
            Store.call_args.args[0],
            "X.sqlite",
        )
        cfg = Store.call_args.kwargs["settings"]
        self.assertEqual(
            (cfg["scheduler_db"], cfg["nina_profiles_dir"]), ("X.sqlite", "P")
        )
        self.assertEqual(
            App.call_args.kwargs["state_path"],
            self.state,
        )
        App.return_value.run.assert_called_once()
        self.assertNotIn(
            "X.sqlite", open(self.cfg_path).read()
        )  # overrides are for this run only

    def test_defaults_come_from_the_config_file(self):
        appconfig.write_json(self.cfg_path, {"scheduler_db": "from-config.sqlite"})
        rc, App, Store, err = self.run_main()
        self.assertEqual(
            (rc, Store.call_args.args[0]),
            (app.EXIT_SUCCESS, "from-config.sqlite"),
        )

    def test_unusable_database_exits_with_an_error(self):
        with (
            mock.patch(
                "nina_scheduler_ui.store.Store",
                side_effect=FileNotFoundError("scheduler DB not found: Y"),
            ),
            mock.patch.object(app.log, "setup_logging"),
            mock.patch("nina_scheduler_ui.controller.AppController") as App,
            mock.patch("nina_scheduler_ui.controller.report_error") as err,
        ):
            rc = app.main(["--config", self.cfg_path, "--state", self.state])
        self.assertEqual(rc, app.EXIT_ERROR)
        self.assertIn("scheduler DB not found", err.call_args.args[1])
        App.assert_not_called()

    def test_declining_a_new_version_exits_without_an_error_box(self):
        from nina_scheduler_ui import controller

        with mock.patch(
            "nina_scheduler_ui.controller.open_store",
            side_effect=controller.VersionDeclined("no"),
        ):
            rc, App, Store, err = self.run_main()
        self.assertEqual(rc, app.EXIT_ERROR)
        err.assert_not_called()
        App.assert_not_called()

    def test_corrupt_config_exits_with_an_error(self):
        Path(self.cfg_path).write_text("{not json")
        rc, App, Store, err = self.run_main()
        self.assertEqual(rc, app.EXIT_ERROR)
        self.assertIn("config.json", err.call_args.args[1])
        Store.assert_not_called()

    def test_logging_flags_are_passed_on(self):
        self.run_main("--debug", "-q", "--log-file", "~/x.log")
        kw = self.setup.call_args.kwargs
        self.assertEqual((kw["debug"], kw["quiet"]), (True, True))
        self.assertTrue(os.path.isabs(kw["log_file"]))

    def test_dryrun_reaches_every_writer(self):
        rc, App, Store, err = self.run_main("--dryrun")
        self.assertTrue(Store.call_args.kwargs["dryrun"])
        self.assertTrue(App.call_args.kwargs["dryrun"])
        self.assertFalse(
            os.path.exists(self.cfg_path)
        )  # first-run config is not created

    def test_each_value_flag_reaches_its_consumer(self):
        rc, App, Store, err = self.run_main("--scale", "1.5", "--db", "D.sqlite")
        self.assertEqual(App.call_args.kwargs["dpi_scale"], 1.5)
        self.assertEqual(App.call_args.kwargs["state_path"], self.state)
        self.assertEqual(Store.call_args.args[0], "D.sqlite")

    def test_debug_and_quiet_alone(self):
        self.run_main("--debug")
        kw = self.setup.call_args.kwargs
        self.assertEqual(
            (kw["debug"], kw["quiet"], kw["log_file"]), (True, False, None)
        )
        self.run_main("-q")
        kw = self.setup.call_args.kwargs
        self.assertEqual((kw["debug"], kw["quiet"]), (False, True))

    def test_flags_combine(self):
        rc, App, Store, err = self.run_main(
            "--dryrun", "--debug", "--scale", "2", "--log-file", "x.log"
        )
        self.assertEqual(rc, app.EXIT_SUCCESS)
        self.assertEqual(
            Store.call_args.kwargs["dryrun"],
            True,
        )
        self.assertEqual(App.call_args.kwargs["dpi_scale"], 2.0)
        self.assertTrue(self.setup.call_args.kwargs["debug"])

    def test_scale_is_a_float(self):
        self.assertEqual(app.parse_args(["--scale", "1.5"]).scale, 1.5)
        with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
            app.parse_args(["--scale", "big"])

    def test_sys_argv_is_used_without_arguments(self):
        with (
            mock.patch("sys.argv", ["prog", "--version"]),
            mock.patch("sys.stdout"),
            mock.patch.object(app.log, "setup_logging"),
        ):
            with self.assertRaises(SystemExit) as e:
                app.main()
        self.assertEqual(e.exception.code, 0)

    def test_version_flag(self):
        with self.assertRaises(SystemExit) as e, mock.patch("sys.stdout"):
            app.parse_args(["--version"])
        self.assertEqual(e.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
