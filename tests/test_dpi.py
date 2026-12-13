import unittest
from unittest import mock

from nina_scheduler_ui import dpi


def mock_root(*, screen_px=1920, screen_mm=508, tk_scaling=96 / 72):
    root = mock.MagicMock()
    root.winfo_screenwidth.return_value = screen_px
    root.winfo_screenmmwidth.return_value = screen_mm
    root.tk.call.return_value = tk_scaling
    return root


class ScaleTests(unittest.TestCase):
    def test_scaled_and_geometry(self):
        self.assertEqual(dpi.scaled(100, 1.0), 100)
        self.assertEqual(dpi.scaled(100, 1.5), 150)
        self.assertEqual(dpi.scale_geometry("1100x800+10+20", 1.5), "1650x1200+10+20")
        self.assertEqual(dpi.scale_geometry("1100x800", 2.0), "2200x1600")
        self.assertEqual(dpi.unscale_geometry("1650x1200+10+20", 1.5), "1100x800+10+20")
        self.assertEqual(
            dpi.scale_geometry("junk", 2.0), "junk"
        )  # position is never scaled

    @mock.patch("sys.platform", "win32")
    def test_windows_uses_tks_own_scaling(self):
        self.assertAlmostEqual(
            dpi.detect_scale_factor(mock_root(tk_scaling=2.0)), 1.5, 2
        )
        self.assertEqual(dpi.detect_scale_factor(mock_root()), 1.0)

    @mock.patch("sys.platform", "linux")
    def test_other_platforms_compare_physical_dpi(self):
        self.assertEqual(dpi.detect_scale_factor(mock_root()), 1.0)
        self.assertAlmostEqual(
            dpi.detect_scale_factor(mock_root(screen_px=3840, screen_mm=508)), 2.0, 1
        )
        self.assertEqual(dpi.detect_scale_factor(mock_root(screen_mm=0)), 1.0)

    def test_override_is_absolute(self):
        root = mock_root()
        self.assertEqual(dpi.apply_dpi_scaling(root, override=1.5), 1.5)
        root.tk.call.assert_called_with("tk", "scaling", 96 / 72 * 1.5)

    def test_env_var_is_the_second_choice(self):
        with mock.patch.dict("os.environ", {dpi.ENV_VAR: "2"}):
            self.assertEqual(dpi.apply_dpi_scaling(mock_root()), 2.0)
            self.assertEqual(dpi.apply_dpi_scaling(mock_root(), override=1.25), 1.25)

    def test_an_unusable_scale_is_ignored(self):
        for bad in ("abc", "0", "-1"):
            with mock.patch.dict("os.environ", {dpi.ENV_VAR: bad}):
                root = mock_root()
                dpi.apply_dpi_scaling(root)  # falls back to detection, no error
        root = mock_root()
        self.assertNotEqual(dpi.apply_dpi_scaling(root, override=0), 0)

    @mock.patch("sys.platform", "win32")
    def test_no_change_at_100_percent(self):
        root = mock_root()
        with mock.patch.dict("os.environ", clear=True):
            self.assertEqual(dpi.apply_dpi_scaling(root), 1.0)
        for call in root.tk.call.call_args_list:
            self.assertNotEqual(len(call.args), 3)  # tk scaling was only read

    @mock.patch("sys.platform", "win32")
    def test_windows_does_not_double_scale(self):
        root = mock_root(tk_scaling=2.0)
        with mock.patch.dict("os.environ", clear=True):
            self.assertAlmostEqual(dpi.apply_dpi_scaling(root), 1.5, 2)
        for call in root.tk.call.call_args_list:
            self.assertNotEqual(len(call.args), 3)

    def test_awareness_is_best_effort(self):
        with mock.patch("sys.platform", "linux"):
            dpi.set_process_dpi_aware()  # nothing to do
        with (
            mock.patch("sys.platform", "win32"),
            mock.patch.dict("sys.modules", {"ctypes": None}),
        ):
            dpi.set_process_dpi_aware()  # import failure is swallowed


if __name__ == "__main__":
    unittest.main()
