"""Entry point: python -m nina_scheduler_ui."""

import argparse
import logging

from nina_scheduler_ui import __version__, config, dpi, log

EXIT_SUCCESS, EXIT_ERROR = 0, 1
logger = logging.getLogger(__name__)


def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        prog="nina_scheduler_ui",
        description="manage NINA Target Scheduler targets",
    )
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    ap.add_argument(
        "--config",
        default=config.DEFAULT_PATH,
        help="app config file, created with defaults on first run",
    )
    ap.add_argument(
        "--db", help="scheduler database, overrides the config for this run"
    )
    ap.add_argument(
        "--nina-profiles",
        help="NINA profiles folder, overrides the config for this run",
    )
    ap.add_argument(
        "--state",
        default=config.DEFAULT_STATE_PATH,
        help="state file with sort order, window size and last profile",
    )
    ap.add_argument("--debug", action="store_true", help="enable debug logging")
    ap.add_argument(
        "--dryrun",
        action="store_true",
        help="show what would be written and write nothing",
    )
    ap.add_argument(
        "--quiet", "-q", action="store_true", help="suppress non-essential output"
    )
    ap.add_argument("--log-file", help="write log output to this file")
    ap.add_argument(
        "--scale",
        type=float,
        help="display scale factor, overrides auto-detection",
    )
    return ap.parse_args(argv)


def open_store(a):
    """The config (with this run's overrides) and the scheduler store it names."""
    cfg = config.AppConfig.load(a.config, dryrun=a.dryrun)
    if a.db:
        cfg["scheduler_db"] = a.db
    if a.nina_profiles:
        cfg["nina_profiles_dir"] = a.nina_profiles
    from nina_scheduler_ui import controller

    return cfg, controller.open_store(cfg, dryrun=a.dryrun)


def main(argv=None):
    a = parse_args(argv)
    if a.log_file:
        a.log_file = log.resolve_path(a.log_file)
    try:
        log.setup_logging(debug=a.debug, quiet=a.quiet, log_file=a.log_file)
    except OSError as e:  # unusable --log-file: report it, log to stderr instead
        log.setup_logging(debug=a.debug, quiet=a.quiet)
        logger.error("cannot open log file %s: %s", a.log_file, e)
        from nina_scheduler_ui import controller

        controller.report_error(
            "Cannot start", f"Cannot open log file {a.log_file}\n\n{e}"
        )
        return EXIT_ERROR
    dpi.set_process_dpi_aware()
    from nina_scheduler_ui import controller  # after the arguments are accepted

    try:
        cfg, store = open_store(a)
    except controller.VersionDeclined as e:  # the user's own answer, no error box
        logger.info("%s", e)
        return EXIT_ERROR
    except (OSError, RuntimeError, ValueError) as e:
        logger.error("cannot start: %s", e)
        controller.report_error(
            "Cannot start", f"{e}\n\nSet scheduler_db in {a.config}"
        )
        return EXIT_ERROR
    controller.AppController(
        store,
        cfg,
        state_path=a.state,
        dryrun=a.dryrun,
        dpi_scale=a.scale,
    ).run()
    return EXIT_SUCCESS


if __name__ == "__main__":
    raise SystemExit(main())
