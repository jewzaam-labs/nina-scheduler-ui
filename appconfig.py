"""App configuration: where the scheduler database and the NINA profiles are, and which profiles are on.
Separate from state.json (sort order, window size). Default file: %LocalAppData%\\nina-scheduler-ui\\config.json. Stdlib only."""
import json
import os
import xml.etree.ElementTree as ET
from pathlib import Path

LOCAL = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
DEFAULT_PATH = os.path.join(LOCAL, "nina-scheduler-ui", "config.json")

DEFAULTS = {
    "scheduler_db": os.path.join(LOCAL, "NINA", "SchedulerPlugin", "schedulerdb.sqlite"),   # the Target Scheduler plugin's database
    "nina_profiles_dir": os.path.join(LOCAL, "NINA", "Profiles"),                           # *.profile files (names, saved-target folders)
    "profiles": {},               # profile id -> {"enabled": false}; a profile not listed is enabled
}


class AppConfig:
    def __init__(self, data=None, path=None):
        self.path = path
        self.data = {**DEFAULTS, **(data or {})}
        self.data["profiles"] = dict(self.data.get("profiles") or {})

    @classmethod
    def load(cls, path=DEFAULT_PATH):
        """Load the config; if the file does not exist, create it with defaults."""
        try:
            with open(path, encoding="utf-8") as f:
                return cls(json.load(f), path)
        except FileNotFoundError:
            cfg = cls({}, path)
            cfg.save()
            return cfg

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=2)

    def __getitem__(self, key): return self.data[key]
    def __setitem__(self, key, value): self.data[key] = value

    def enabled(self, pid): return bool(self.data["profiles"].get(pid, {}).get("enabled", True))
    def set_enabled(self, pid, on): self.data["profiles"][pid] = {"enabled": bool(on)}


def nina_profiles(profiles_dir):
    """{profile_id: {"name", "folder"}} from the *.profile files (the profile's name and its saved-targets folder)."""
    out = {}
    for p in sorted(Path(profiles_dir).glob("*.profile")) if profiles_dir and Path(profiles_dir).is_dir() else []:
        try:
            top = {c.tag.rsplit("}", 1)[-1]: c for c in ET.parse(p).getroot()}
            folder = next((c.text for c in top["SequenceSettings"] if c.tag.rsplit("}", 1)[-1] == "SequencerTargetsFolder"), None)
            out[top["Id"].text] = {"name": top["Name"].text if "Name" in top else "", "folder": folder}
        except (ET.ParseError, KeyError, OSError, StopIteration):
            continue
    return out
