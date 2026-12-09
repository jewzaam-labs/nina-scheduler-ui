"""Entry point: python -m nina_scheduler_ui."""
import argparse
import logging
import tkinter as tk
from tkinter import messagebox

from nina_scheduler_ui import __version__, app
from nina_scheduler_ui import config as appconfig
from nina_scheduler_ui import log
from nina_scheduler_ui import store as st

EXIT_SUCCESS, EXIT_ERROR = 0, 1
DEFAULT_STATE = app.DEFAULT_STATE


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="manage NINA Target Scheduler targets")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    ap.add_argument("--config", default=appconfig.DEFAULT_PATH, help="app config file, created with defaults on first run")
    ap.add_argument("--db", help="scheduler database, overrides the config for this run")
    ap.add_argument("--nina-profiles", help="NINA profiles folder, overrides the config for this run")
    ap.add_argument("--force", action="store_true", help="open a scheduler database whose schema version is not verified")
    ap.add_argument("--state", default=DEFAULT_STATE, help="state file with sort order, window size and last profile")
    ap.add_argument("--debug", action="store_true", help="enable debug logging")
    ap.add_argument("--dryrun", action="store_true", help="show what would be written and write nothing")
    ap.add_argument("--quiet", "-q", action="store_true", help="suppress non-essential output")
    ap.add_argument("--log-file", help="write log output to this file")
    ap.add_argument("--scale", type=float, help="display scale factor, overrides auto-detection")
    return ap.parse_args(argv)


def report_error(title, text):
    root = tk.Tk()
    root.withdraw()
    messagebox.showerror(title, text)
    root.destroy()


def main(argv=None):
    a = parse_args(argv)
    if a.log_file:
        a.log_file = log.resolve_path(a.log_file)
    log.setup_logging(debug=a.debug, quiet=a.quiet, log_file=a.log_file)
    try:
        cfg = appconfig.AppConfig.load(a.config, dryrun=a.dryrun)
        if a.db: cfg["scheduler_db"] = a.db
        if a.nina_profiles: cfg["nina_profiles_dir"] = a.nina_profiles
        store = st.Store(cfg["scheduler_db"], force=a.force, settings=cfg, dryrun=a.dryrun)
    except (OSError, RuntimeError, ValueError) as e:
        logging.getLogger(__name__).error("cannot start: %s", e)
        report_error("Cannot start", f"{e}" + chr(10) + chr(10) + f"Set scheduler_db in {a.config}")
        return EXIT_ERROR
    app.App(store, cfg, state_path=a.state, force=a.force, dryrun=a.dryrun).mainloop()
    return EXIT_SUCCESS


if __name__ == "__main__":
    raise SystemExit(main())
