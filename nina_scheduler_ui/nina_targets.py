"""Read NINA profiles and their saved sequencer targets. Stdlib only, read-only."""

import json
import logging
import re
import xml.etree.ElementTree as ET
from pathlib import Path

logger = logging.getLogger(__name__)


def clean_name(name):
    """No quote characters in scheduler target names."""
    return name.replace('"', "").replace("'", "").strip()


def norm(name):
    return clean_name(name).casefold()


def split_panel(name):
    """'M31 Panel 2' -> ('M31', '2'); no panel -> (name, '')."""
    m = re.match(r"(.*) Panel (.*)", name)
    return (m.group(1), m.group(2)) if m else (name, "")


def parse_target(path):
    """One saved-target JSON -> dict(name, ra, dec, rotation); ra hours, dec degrees."""
    with open(path, encoding="utf-8-sig") as f:
        t = json.load(f)["Target"]
    c = t["InputCoordinates"]
    ra = float(c["RAHours"]) + float(c["RAMinutes"]) / 60 + float(c["RASeconds"]) / 3600
    parts = [float(c[k]) for k in ("DecDegrees", "DecMinutes", "DecSeconds")]
    dec = abs(parts[0]) + abs(parts[1]) / 60 + abs(parts[2]) / 3600
    # NINA writes the sign in NegativeDec; a file without it still has it on the
    # numbers, and losing it would move the target to the other hemisphere
    if c.get("NegativeDec") or min(parts) < 0:
        dec = -dec
    return {
        "name": clean_name(t["TargetName"]),
        "ra": ra,
        "dec": dec,
        "rotation": float(t.get("PositionAngle") or 0),
    }


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _wheel_filters(top):
    """Filter names in FilterWheelSettings/FilterWheelFilters, in wheel order."""
    wheel = next(
        (
            c
            for c in top.get("FilterWheelSettings", ())
            if _local(c.tag) == "FilterWheelFilters"
        ),
        (),
    )
    names = (n.text for info in wheel for n in info if _local(n.tag) == "_name")
    return [n for n in names if n]


def profile_header(path):
    """(profile id, name, saved-targets folder, filter wheel names) from a
    *.profile file, else None."""
    try:
        top = {_local(c.tag): c for c in ET.parse(path).getroot()}
        folder = next(
            (
                c.text
                for c in top["SequenceSettings"]
                if _local(c.tag) == "SequencerTargetsFolder"
            ),
            None,
        )
        name = top["Name"].text if "Name" in top else ""
        return top["Id"].text, name, folder, _wheel_filters(top)
    except (ET.ParseError, KeyError, OSError, StopIteration) as e:
        logger.warning("skipping unreadable profile %s: %r", path, e)
        return None


def nina_profiles(profiles_dir):
    """{profile_id: {"name", "folder", "filters"}} for every *.profile (no targets
    are read)."""
    if not profiles_dir or not Path(profiles_dir).is_dir():
        return {}
    heads = (profile_header(p) for p in sorted(Path(profiles_dir).glob("*.profile")))
    return {h[0]: {"name": h[1], "folder": h[2], "filters": h[3]} for h in heads if h}


def load_folder(folder):
    """Parse every saved-target JSON in a folder -> {"folder", "targets", "errors"}."""
    out = {"folder": folder, "targets": [], "errors": []}
    if folder and Path(folder).is_dir():
        for j in sorted(Path(folder).rglob("*.json")):
            try:
                out["targets"].append(parse_target(j))
            except (OSError, ValueError, KeyError, TypeError) as e:
                logger.warning("unreadable saved target %s: %s", j, e)
                out["errors"].append(f"{j.name}: {e}")
    return out


def discover(profiles_dir):
    """{profile_id: {"name", "folder", "targets", "errors"}} for every *.profile,
    with its saved targets read."""
    return {
        pid: {"name": p["name"], **load_folder(p["folder"])}
        for pid, p in nina_profiles(profiles_dir).items()
    }
