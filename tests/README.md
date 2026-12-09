# Tests

Run with `make test-unit` (or `make check` for everything).

- `conftest.py` points `%LOCALAPPDATA%` and the home directory at a temp
  folder, so the default config and state paths never touch real files.
  `test_config.py::test_defaults_are_sandboxed` fails if that stops working.
- GUI tests (`test_gui.py`) use one withdrawn root. Without a display they
  skip locally; with `NINA_SCHEDULER_UI_REQUIRE_DISPLAY=1` (set in CI) a
  missing display fails the run instead.

## Intentionally not tested

- The real Windows DPI-awareness call and scaled-display layout
  (`dpi.set_process_dpi_aware`): it needs a real scaled display; the scale maths
  is unit-tested in `test_dpi.py`.
- Real keyboard and mouse input: the Tab, Enter, Esc and Space flow is tested by
  calling the bound handlers and generating widget events.
- The real NINA plugin database: tests build small SQLite fixtures that copy
  the plugin's tables.
