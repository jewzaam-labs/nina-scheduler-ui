"""Logging setup for the command line: --debug, --quiet, --log-file, dry-run lines."""

import logging
import logging.handlers
import sys
import types
from pathlib import Path

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
# Dry-run lines are output the user asked for, so --quiet (WARNING and up) keeps them.
DRYRUN_LEVEL = logging.WARNING + 5
logging.addLevelName(DRYRUN_LEVEL, "DRYRUN")


def dryrun(logger: logging.Logger, what: str) -> str:
    """Log what a dry run would have done; returns the logged line."""
    line = f"[DRYRUN] Would {what}"
    logger.log(DRYRUN_LEVEL, line)
    return line


def resolve_path(path: str) -> str:
    """Absolute path with ~ expanded, as the CLI standard asks for user paths."""
    return str(Path(path).expanduser().resolve())


def _install_excepthook(logger: logging.Logger) -> None:
    def hook(
        exc_type: type[BaseException],
        exc_value: BaseException,
        exc_tb: types.TracebackType | None,
    ) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        logger.critical("uncaught exception", exc_info=(exc_type, exc_value, exc_tb))

    sys.excepthook = hook


def setup_logging(
    *, debug: bool = False, quiet: bool = False, log_file: str | None = None
) -> None:
    """Send logs to stderr, or to a rotating file (2 MB, one backup) with --log-file."""
    level = logging.DEBUG if debug else logging.WARNING if quiet else logging.INFO
    if log_file:
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        handler: logging.Handler = logging.handlers.RotatingFileHandler(
            log_file, maxBytes=2 * 1024 * 1024, backupCount=1, encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter(LOG_FORMAT))
        logging.basicConfig(level=level, handlers=[handler], force=True)
    else:
        logging.basicConfig(
            level=level, format=LOG_FORMAT, stream=sys.stderr, force=True
        )
    _install_excepthook(logging.getLogger("nina_scheduler_ui"))
