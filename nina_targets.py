"""Read NINA profiles and their saved sequencer targets. Stdlib only, read-only."""
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path


def clean_name(name):
    """Same cleaning your existing script applies: no quote characters in scheduler target names."""
    return name.replace('"', "").replace("'", "").strip()


def norm(name):
    return clean_name(name).casefold()


def split_panel(name):
    """'M31 Panel 2' -> ('M31', '2'); no panel -> (name, '')."""
    m = re.match(r"(.*) Panel (.*)", name)
    return (m.group(1), m.group(2)) if m else (name, "")


def parse_target(path):
    """One saved-target JSON -> dict(name, ra, dec, rotation, file). ra in hours, dec in degrees."""
    with open(path, encoding="utf-8-sig") as f:
        t = json.load(f)["Target"]
    c = t["InputCoordinates"]
    ra = float(c["RAHours"]) + float(c["RAMinutes"]) / 60 + float(c["RASeconds"]) / 3600
    dec = abs(float(c["DecDegrees"])) + abs(float(c["DecMinutes"])) / 60 + abs(float(c["DecSeconds"])) / 3600
    if c.get("NegativeDec"):
        dec = -dec
    return {"name": clean_name(t["TargetName"]), "ra": ra, "dec": dec,
            "rotation": float(t.get("PositionAngle") or 0), "file": str(path)}


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def load_folder(folder):
    """Parse every saved-target JSON under a folder -> {"folder", "targets", "errors"}."""
    out = {"folder": folder, "targets": [], "errors": []}
    if folder and Path(folder).is_dir():
        for j in sorted(Path(folder).rglob("*.json")):
            try:
                out["targets"].append(parse_target(j))
            except (OSError, ValueError, KeyError, TypeError) as e:
                out["errors"].append(f"{j.name}: {e}")
    return out


def discover(profiles_dir):
    """{profile_id: {"name", "folder", "targets": [...], "errors": [...]}} for every *.profile in profiles_dir."""
    out = {}
    for p in sorted(Path(profiles_dir).glob("*.profile")):
        try:
            root = ET.parse(p).getroot()
            top = {_local(c.tag): c for c in root}
            pid, name = top["Id"].text, (top["Name"].text if "Name" in top else "")
            folder = next((c.text for c in top["SequenceSettings"] if _local(c.tag) == "SequencerTargetsFolder"), None)
        except (ET.ParseError, KeyError, OSError):
            continue  # not a usable profile file
        entry = {"name": name, **load_folder(folder)}
        entry["folder"] = folder
        out[pid] = entry
    return out
