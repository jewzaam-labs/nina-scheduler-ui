"""Display scaling: Windows DPI awareness, scale detection, pixel helpers."""

import logging
import os
import re
import sys

logger = logging.getLogger(__name__)

ENV_VAR = "NINA_SCHEDULER_UI_SCALE"
BASE_DPI = 96.0  # 100 % display scaling
MIN_FACTOR = 1.05  # smaller differences are rounding noise


def set_process_dpi_aware():
    """Tell Windows not to bitmap-scale the app. Call before the first Tk()."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # type: ignore[attr-defined]
    except Exception:  # older Windows without shcore, or already set
        logger.debug("could not set DPI awareness", exc_info=True)


def _tk_factor(root):
    """How much larger than 100 % Tk's own idea of the display is."""
    return float(root.tk.call("tk", "scaling")) * 72 / BASE_DPI


def _screen_factor(root):
    """Physical DPI from the screen size in mm, relative to Tk's DPI (non-Windows)."""
    mm = root.winfo_screenmmwidth()
    if mm <= 0:
        return 1.0
    physical = root.winfo_screenwidth() / (mm / 25.4)
    factor = physical / max(float(root.tk.call("tk", "scaling")) * 72, BASE_DPI)
    return factor if factor >= 1.2 else 1.0


def detect_scale_factor(root):
    """The display scale, 1.0 = 100 %, read from the screen.

    On Windows a DPI-aware Tk already sizes fonts from the real DPI, so Tk's own
    scaling is the answer; elsewhere the screen size in mm is compared with it."""
    if sys.platform == "win32":
        return _tk_factor(root)
    return _screen_factor(root)


def _number(text):
    """The scale in an environment variable; 0 (not usable) when it is not a number."""
    try:
        return float(text)
    except ValueError:
        return 0.0


def apply_dpi_scaling(root, *, override=None):
    """Make Tk fonts follow the display scale; returns the factor for pixel sizes.

    override (--scale, else the environment variable) is absolute: 1.5 means
    150 % whatever the display says."""
    if override is None and os.environ.get(ENV_VAR):
        override = _number(os.environ[ENV_VAR])
    if override is not None and not override > 0:
        logger.warning("ignoring the display scale %r: not a number above 0", override)
        override = None
    if override is not None:
        root.tk.call("tk", "scaling", BASE_DPI / 72 * override)
        return override
    factor = detect_scale_factor(root)
    if abs(factor - 1.0) < MIN_FACTOR - 1.0:
        return 1.0
    if sys.platform != "win32":  # Windows Tk is already at the right scaling
        root.tk.call("tk", "scaling", BASE_DPI / 72 * factor)
    return factor


def scaled(px, factor):
    """A pixel size at this display scale."""
    return px if factor == 1.0 else round(px * factor)


_GEOMETRY = re.compile(r"^(\d+)x(\d+)(.*)$")


def scale_geometry(geometry, factor):
    """Scale the size part of 'WxH+X+Y'; the position is absolute and stays."""
    m = _GEOMETRY.match(geometry)
    if not m:
        return geometry
    w, h, pos = m.groups()
    return f"{scaled(int(w), factor)}x{scaled(int(h), factor)}{pos}"


def unscale_geometry(geometry, factor):
    """Inverse of scale_geometry, for saving a size that is portable across displays."""
    return scale_geometry(geometry, 1 / factor) if factor else geometry
