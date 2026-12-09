import logging
import os
import sys
import tempfile
import unittest
from unittest import mock

from nina_scheduler_ui import log


class LogTests(unittest.TestCase):
    def setUp(self):
        root = logging.getLogger()
        self.addCleanup(setattr, root, "handlers", list(root.handlers))
        self.addCleanup(root.setLevel, root.level)
        self.addCleanup(setattr, sys, "excepthook", sys.excepthook)
        self.d = tempfile.mkdtemp()

    def test_levels(self):
        for kw, level in (
            ({}, logging.INFO),
            ({"debug": True}, logging.DEBUG),
            ({"quiet": True}, logging.WARNING),
        ):
            log.setup_logging(**kw)
            self.assertEqual(logging.getLogger().level, level)

    def test_log_file_rotates_and_receives_exceptions(self):
        path = os.path.join(self.d, "sub", "app.log")
        log.setup_logging(log_file=path)
        handler = logging.getLogger().handlers[0]
        self.assertEqual((handler.maxBytes, handler.backupCount), (2 * 1024 * 1024, 1))
        try:
            raise RuntimeError("boom")
        except RuntimeError:
            sys.excepthook(*sys.exc_info())
        handler.flush()
        text = open(path, encoding="utf-8").read()
        self.assertIn("uncaught exception", text)
        self.assertIn("boom", text)
        logging.getLogger().handlers[0].close()

    def test_keyboard_interrupt_uses_the_default_hook(self):
        log.setup_logging()
        with mock.patch.object(sys, "__excepthook__") as default:
            sys.excepthook(KeyboardInterrupt, KeyboardInterrupt(), None)
        default.assert_called_once()

    def test_dryrun_lines_survive_quiet(self):
        log.setup_logging(quiet=True)
        self.assertTrue(log.DRYRUN_LEVEL > logging.WARNING)
        self.assertEqual(
            log.dryrun(logging.getLogger("x"), "write y"), "[DRYRUN] Would write y"
        )

    def test_resolve_path_is_absolute(self):
        self.assertTrue(os.path.isabs(log.resolve_path("~/x.log")))
        self.assertNotIn("~", log.resolve_path("~/x.log"))


if __name__ == "__main__":
    unittest.main()
