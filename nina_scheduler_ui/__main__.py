"""Entry point: python -m nina_scheduler_ui."""
import argparse
import tkinter as tk
from tkinter import messagebox

from nina_scheduler_ui import __version__, app
from nina_scheduler_ui import config as appconfig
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
    return ap.parse_args(argv)


def report_error(title, text):
    root = tk.Tk()
    root.withdraw()
    messagebox.showerror(title, text)
    root.destroy()


def main(argv=None):
    a = parse_args(argv)
    try:
        cfg = appconfig.AppConfig.load(a.config)
        if a.db: cfg["scheduler_db"] = a.db
        if a.nina_profiles: cfg["nina_profiles_dir"] = a.nina_profiles
        store = st.Store(cfg["scheduler_db"], force=a.force, settings=cfg)
    except (OSError, RuntimeError, ValueError) as e:
        report_error("Cannot start", f"{e}" + chr(10) + chr(10) + f"Set scheduler_db in {a.config}")
        return EXIT_ERROR
    app.App(store, cfg, state_path=a.state, force=a.force).mainloop()
    return EXIT_SUCCESS


if __name__ == "__main__":
    raise SystemExit(main())
