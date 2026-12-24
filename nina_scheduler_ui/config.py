"""App configuration: where the scheduler database and the NINA profiles are,
and which profiles are on.

Separate from state.json (sort order, window size). Default file:
%LocalAppData%/nina-scheduler-ui/config.json. Stdlib only."""

import json
import logging
import os

from nina_scheduler_ui import log

logger = logging.getLogger(__name__)

LOCAL = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
DEFAULT_PATH = os.path.join(LOCAL, "nina-scheduler-ui", "config.json")

DEFAULT_STATE_PATH = os.path.join(LOCAL, "nina-scheduler-ui", "state.json")

DEFAULTS = {
    "scheduler_db": os.path.join(
        LOCAL, "NINA", "SchedulerPlugin", "schedulerdb.sqlite"
    ),  # the Target Scheduler plugin's database
    "nina_profiles_dir": os.path.join(
        LOCAL, "NINA", "Profiles"
    ),  # *.profile files (names, saved-target folders)
    "accepted_schema_versions": [],  # scheduler DB versions the user chose to use
    "profiles": {},  # profile id -> {"enabled": false}; a profile not listed is enabled
}


def write_json(path, data, *, dryrun=False):
    """Write JSON atomically: a crash mid-write leaves the old file, never a
    truncated one.
    With dryrun nothing is written; the line is logged instead."""
    if dryrun:
        log.dryrun(logger, f"write {path}")
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, path)
    except OSError:
        try:
            os.unlink(tmp)  # do not leave a half-written temp file behind
        except OSError:
            pass
        raise


def load_state(path):
    """The remembered window state (sort order, size, profile); {} if unusable."""
    try:
        with open(path, encoding="utf-8") as f:
            saved = json.load(f)
    except OSError, ValueError:
        return {}
    return saved if isinstance(saved, dict) else {}


TYPES = (
    ("scheduler_db", str),
    ("nina_profiles_dir", str),
    ("profiles", dict),
    ("accepted_schema_versions", list),
)


def _problem(data):
    """What makes a loaded config unusable, or None."""
    if not isinstance(data, dict):
        return "the top level must be an object"
    for key, kind in TYPES:
        if not isinstance(data.get(key, DEFAULTS[key]), kind):
            return f"'{key}' must be {kind.__name__}"
    if not all(isinstance(v, int) for v in data.get("accepted_schema_versions", [])):
        return "'accepted_schema_versions' must hold whole numbers"
    for pid, v in data.get("profiles", {}).items():
        if not isinstance(v, dict):
            return f"profile '{pid}' in 'profiles' must be an object"
    return None


class AppConfig:
    def __init__(self, data=None, *, path=None, dryrun=False):
        self.path = path
        self.dryrun = dryrun
        self.data = {**DEFAULTS, **(data or {})}
        self.data["profiles"] = dict(self.data["profiles"])

    @classmethod
    def load(cls, path=DEFAULT_PATH, *, dryrun=False):
        """Load the config; if the file does not exist, create it with defaults.

        A file that cannot be used raises ValueError naming the problem."""
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            cfg = cls({}, path=path, dryrun=dryrun)
            cfg.save()
            return cfg
        except (OSError, ValueError) as e:
            raise ValueError(f"cannot read {path}: {e}") from e
        problem = _problem(data)
        if problem:
            raise ValueError(f"{path}: {problem}")
        return cls(
            {k: v for k, v in data.items() if k in DEFAULTS}, path=path, dryrun=dryrun
        )

    def save(self):
        write_json(self.path, self.data, dryrun=self.dryrun)

    def accept_version(self, version):
        """Remember that this installation uses scheduler DB schema `version`. Only
        this setting is written, so a --db override of this run is not saved."""
        stored = AppConfig.load(self.path, dryrun=self.dryrun)
        versions = sorted({*stored["accepted_schema_versions"], version})
        stored["accepted_schema_versions"] = versions
        stored.save()
        self["accepted_schema_versions"] = versions

    def __getitem__(self, key):
        return self.data[key]

    def __setitem__(self, key, value):
        self.data[key] = value

    def enabled(self, pid):
        return bool(self.data["profiles"].get(pid, {}).get("enabled", True))

    def set_enabled(self, pid, on):
        self.data["profiles"][pid] = {"enabled": bool(on)}
