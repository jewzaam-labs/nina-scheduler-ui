"""App configuration (where things are, which profiles are on). Separate from state.json (sort order, window size).
Default file: %LocalAppData%\\nina-scheduler-ui\\config.json. Stdlib only."""
import json
import os
import xml.etree.ElementTree as ET
from pathlib import Path

LOCAL = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
DEFAULT_PATH = os.path.join(LOCAL, "nina-scheduler-ui", "config.json")
LEGACY_JSON = os.path.expandvars(r"%Dropbox%\Family Room\Astrophotography\Data\database-config.json")
STATE_NAMES = {0: "draft", 1: "active", 2: "inactive", 3: "closed"}

DEFAULTS = {
    "scheduler_db": os.path.join(LOCAL, "NINA", "SchedulerPlugin", "schedulerdb.sqlite"),   # the Target Scheduler plugin's database
    "nina_profiles_dir": os.path.join(LOCAL, "NINA", "Profiles"),                           # *.profile files (names, saved-target folders)
    "database_config": "",        # optional: your database-config.json (profile names, filter order, new-project defaults)
    "backup_dir": "",             # "" = <db folder>\\schedulerdb-ui-backups
    "backups_to_keep": 20,
    "states_shown": [0, 1],       # project states listed in the grid: 0 draft, 1 active, 2 inactive, 3 closed
    # per profile id; only overrides are stored. enabled=false hides the profile and disables sync for it.
    # {"enabled": true, "name": "label", "targets_folder": "path", "filter_order": "L,R,G,B,O,S,H"}
    "profiles": {},
}


class AppConfig:
    def __init__(self, data=None, path=None):
        self.path = path
        self.data = {**DEFAULTS, **(data or {})}
        self.data["profiles"] = dict(self.data.get("profiles") or {})

    # ---- file ----------------------------------------------------------
    @classmethod
    def load(cls, path=DEFAULT_PATH):
        """Load the config; if the file does not exist, create it with defaults (and the legacy json if it is where it used to be)."""
        try:
            with open(path, encoding="utf-8") as f:
                return cls(json.load(f), path)
        except FileNotFoundError:
            cfg = cls({"database_config": LEGACY_JSON if os.path.isfile(LEGACY_JSON) else ""}, path)
            cfg.save()
            return cfg

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=2)

    # ---- values --------------------------------------------------------
    def __getitem__(self, key): return self.data[key]
    def __setitem__(self, key, value): self.data[key] = value

    def profile(self, pid): return self.data["profiles"].get(pid, {})
    def enabled(self, pid): return bool(self.profile(pid).get("enabled", True))

    def set_profile(self, pid, **kw):
        p = {**self.profile(pid), **kw}
        self.data["profiles"][pid] = p

    def backup_dir(self, db_path):
        return Path(self.data["backup_dir"]) if self.data["backup_dir"] else Path(db_path).parent / "schedulerdb-ui-backups"


def nina_profiles(profiles_dir):
    """{profile_id: {"name", "folder"}} from the *.profile files (names and the saved-targets folder)."""
    out = {}
    for p in sorted(Path(profiles_dir).glob("*.profile")) if profiles_dir and Path(profiles_dir).is_dir() else []:
        try:
            top = {c.tag.rsplit("}", 1)[-1]: c for c in ET.parse(p).getroot()}
            folder = next((c.text for c in top["SequenceSettings"] if c.tag.rsplit("}", 1)[-1] == "SequencerTargetsFolder"), None)
            out[top["Id"].text] = {"name": top["Name"].text if "Name" in top else "", "folder": folder}
        except (ET.ParseError, KeyError, OSError, StopIteration):
            continue
    return out
