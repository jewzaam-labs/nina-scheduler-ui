"""Exposure templates without tkinter: the fields of the plugin's own template
form, how each is shown and checked, staged edits, and copying settings from
another profile.

Fields, their order and their ranges follow the plugin's form
(ExposureTemplateView.xaml, plugin 5.9.6.1). A new template starts with the
plugin's own defaults (ExposureTemplate.cs)."""

from typing import NamedTuple

TWILIGHT = ("Nighttime", "Astronomical", "Nautical", "Civil")  # stored as 0..3
BINNING = ("1x1", "2x2", "3x3", "4x4")  # stored as 1..4
RELAX = ("Off", "1", "2", "3", "4", "5", "6", "7", "8")  # stored as 0..8
MAX_INT = 2**31 - 1  # gain, offset, readout mode and dither are C# ints in the plugin


class Field(NamedTuple):
    key: str  # database column, lower case
    label: str
    kind: str  # text | float | int | blank | choice | bool
    lo: float = 0
    hi: float = 0
    choices: tuple = ()
    first: int = 0  # stored value of the first choice
    group: str = ""  # settings copied together from another profile; "" = never
    hint: str = ""  # shown in grey in an empty cell, as the plugin does


FIELDS = (
    Field("name", "Name", "text"),
    Field("filtername", "Filter", "text"),
    Field(
        "defaultexposure", "Default exposure (s)", "float", 0, 32767, group="Exposure"
    ),
    Field("gain", "Gain", "blank", group="Camera", hint="(camera)"),
    Field("offset", "Offset", "blank", group="Camera", hint="(camera)"),
    Field("bin", "Binning", "choice", choices=BINNING, first=1, group="Camera"),
    Field("readoutmode", "Readout mode", "blank", group="Camera", hint="(camera)"),
    Field(
        "twilightlevel",
        "Acceptable twilight",
        "choice",
        choices=TWILIGHT,
        group="Twilight",
    ),
    Field("minutesoffset", "Twilight offset (min)", "int", -999, 999, group="Twilight"),
    Field(
        "ditherevery",
        "Dither after every",
        "blank",
        group="Dither",
        hint="(project)",
    ),
    Field(
        "maximumhumidity",
        "Maximum humidity (%, 0 = ignore)",
        "float",
        0,
        100,
        group="Humidity",
    ),
    Field(
        "moonavoidanceenabled",
        "Enable classic avoidance",
        "bool",
        group="Moon avoidance",
    ),
    Field(
        "moonavoidanceseparation",
        "Classic separation (°)",
        "float",
        0,
        180,
        group="Moon avoidance",
    ),
    Field(
        "moonavoidancewidth",
        "Classic width (days)",
        "int",
        1,
        14,
        group="Moon avoidance",
    ),
    Field(
        "moonrelaxscale",
        "Relaxation scale",
        "choice",
        choices=RELAX,
        group="Moon avoidance",
    ),
    Field(
        "moonrelaxminaltitude",
        "Minimum altitude (°)",
        "float",
        -90,
        0,
        group="Moon avoidance",
    ),
    Field(
        "moonrelaxmaxaltitude",
        "Maximum altitude (°)",
        "float",
        0,
        30,
        group="Moon avoidance",
    ),
    Field("moondownenabled", "Moon must be down", "bool", group="Moon avoidance"),
)
BY_KEY = {f.key: f for f in FIELDS}
COLUMNS = tuple(f.key for f in FIELDS)
# Section headings of the form, shown above the field they start with.
HEADINGS = {
    "moonavoidanceenabled": "Moon avoidance",
    "moonrelaxscale": "Avoidance relaxation",
}
GROUPS = tuple(dict.fromkeys(f.group for f in FIELDS if f.group))  # in form order
DEFAULTS = {
    "name": "",
    "filtername": "",
    "defaultexposure": 60.0,
    "gain": -1,
    "offset": -1,
    "bin": 1,
    "readoutmode": -1,
    "twilightlevel": 0,
    "minutesoffset": 0,
    "ditherevery": -1,
    "maximumhumidity": 0.0,
    "moonavoidanceenabled": 0,
    "moonavoidanceseparation": 60.0,
    "moonavoidancewidth": 7,
    "moonrelaxscale": 0.0,
    "moonrelaxminaltitude": -15.0,
    "moonrelaxmaxaltitude": 5.0,
    "moondownenabled": 0,
}


def _number(value):
    """Every digit: the text is what gets saved when a value is copied or typed."""
    return str(int(value)) if value == int(value) else repr(value)


def _choice(field, value):
    i = value - field.first
    known = i == int(i) and 0 <= i < len(field.choices)
    return field.choices[int(i)] if known else _number(value)


def show(field, value):
    """The text a cell shows for a stored value."""
    if value is None:
        return ""
    if field.kind == "text":
        return str(value)
    if field.kind == "bool":
        return "1" if value else "0"
    if field.kind == "blank":
        return "" if value < 0 else str(value)
    return _choice(field, value) if field.kind == "choice" else _number(value)


def _parse_text(field, text):
    if not text:
        raise ValueError("required")
    return text


def _parse_choice(field, text):
    if text not in field.choices:
        raise ValueError("one of " + ", ".join(field.choices))
    return field.first + field.choices.index(text)


def _parse_blank(field, text):
    if not text:
        return -1
    # the digits 0-9 only, and no more than the plugin's 32-bit integer holds
    if not (text.isascii() and text.isdigit() and int(text) <= MAX_INT):
        raise ValueError("blank or a whole number, 0 or more")
    return int(text)


def _parse_number(field, text):
    allowed = f"{field.lo:g} to {field.hi:g}"
    try:
        value = int(text) if field.kind == "int" else float(text)
    except ValueError:
        what = "a whole number" if field.kind == "int" else "a number"
        raise ValueError(f"{what}, {allowed}") from None
    if not field.lo <= value <= field.hi:  # also refuses nan
        raise ValueError(allowed)
    return value


_PARSERS = {
    "text": _parse_text,
    "bool": lambda field, text: 1 if text == "1" else 0,
    "choice": _parse_choice,
    "blank": _parse_blank,
    "int": _parse_number,
    "float": _parse_number,
}


def parse(field, text):
    """The value to store for a cell's text; ValueError says what is allowed."""
    return _PARSERS[field.kind](field, text.strip())


def copy_plan(names, theirs, groups, add_missing):
    """What copying from another profile's templates does to this profile.

    `names` are this profile's template names. Templates with the same name
    (ignoring case) get the other profile's values for the fields in `groups`.
    With `add_missing`, templates this profile does not have are added whole, in
    the other profile's order.
    Returns (updates, new): {index in names: {key: value}} and [{key: value}]."""
    keys = [f.key for f in FIELDS if f.group in groups]
    index = {name.casefold(): i for i, name in enumerate(names)}
    updates, new = {}, []
    for t in theirs:
        i = index.get(t["name"].casefold())
        if i is None:
            if add_missing:
                new.append({k: t[k] for k in COLUMNS})
        elif keys:
            updates[i] = {k: t[k] for k in keys}
    return updates, new


class TemplateEdits:
    """One profile's templates with staged edits. Nothing is written here.

    A cell holds the text the user sees. A cell whose text was not touched is
    never parsed, so a stored value outside today's ranges is left alone."""

    def __init__(self, rows):
        self.rows = [dict(r) for r in rows]  # as stored; added templates have id None
        self.text = [{f.key: show(f, r[f.key]) for f in FIELDS} for r in self.rows]
        self.deleted = set()  # indexes of stored templates staged for deletion

    def add(self, values=None):
        """Stage a new template (the plugin's defaults unless given); its index."""
        given = {k: v for k, v in (values or {}).items() if v is not None}
        row = {"id": None, **DEFAULTS, **given}  # never a null: the plugin needs all
        self.rows.append(row)
        self.text.append({f.key: show(f, row[f.key]) for f in FIELDS})
        return len(self.rows) - 1

    def set(self, i, key, text):
        self.text[i][key] = text

    def delete(self, i):
        """Stage a stored template for deletion, or take that back. A template
        that was only staged as new is dropped at once."""
        if self.is_new(i):
            del self.rows[i], self.text[i]
            self.deleted = {d - (d > i) for d in self.deleted}
        else:
            self.deleted ^= {i}

    def is_new(self, i):
        return self.rows[i]["id"] is None

    def changed(self, i, key):
        """True when saving would write this cell."""
        if i in self.deleted:
            return False
        if self.is_new(i):
            return True
        field, stored = BY_KEY[key], self.rows[i][key]
        if self.text[i][key] == show(field, stored):
            return False
        try:
            return parse(field, self.text[i][key]) != stored
        except ValueError:
            return True

    def error(self, i, key):
        """Why this cell cannot be saved, or None."""
        if not self.changed(i, key):
            return None
        field = BY_KEY[key]
        try:
            value = parse(field, self.text[i][key])
        except ValueError as e:
            return f"{field.label}: {e}"
        if key == "name" and self._names().count(value.casefold()) > 1:
            return f"Name: '{value}' is used by another template"
        return None

    def _names(self):
        return [
            t["name"].strip().casefold()
            for i, t in enumerate(self.text)
            if i not in self.deleted
        ]

    def errors(self):
        found = (self.error(i, k) for i in range(len(self.rows)) for k in COLUMNS)
        return [e for e in found if e]

    @property
    def pending(self):
        return bool(self.deleted) or any(
            self.changed(i, k) for i in range(len(self.rows)) for k in COLUMNS
        )

    def deletions(self):
        """Ids of the templates staged for deletion, for Store.save_templates."""
        return [self.rows[i]["id"] for i in sorted(self.deleted)]

    def changes(self):
        """(updates, new) for Store.save_templates: {template id: {key: value}} and
        [{key: value}]. ValueError when a cell cannot be saved."""
        problems = self.errors()
        if problems:
            raise ValueError(problems[0])
        updates, new = {}, []
        for i, row in enumerate(self.rows):
            if self.is_new(i):
                new.append({k: parse(BY_KEY[k], self.text[i][k]) for k in COLUMNS})
                continue
            cells = {
                k: parse(BY_KEY[k], self.text[i][k])
                for k in COLUMNS
                if self.changed(i, k)
            }
            if cells and i not in self.deleted:
                updates[row["id"]] = cells
        return updates, new

    def stage_copy(self, theirs, groups, add_missing):
        """Stage a copy from another profile's templates (see copy_plan).
        Returns (number of values changed, number of templates added)."""
        # a template staged for deletion is not there any more as far as the copy
        # is concerned: theirs of the same name is added, not written into it
        live = [i for i in range(len(self.text)) if i not in self.deleted]
        names = [self.text[i]["name"].strip() for i in live]
        updates, new = copy_plan(names, theirs, groups, add_missing)
        count = 0
        for i, cells in ((live[k], cells) for k, cells in updates.items()):
            for key, value in cells.items():
                text = show(BY_KEY[key], value)
                count += text != self.text[i][key]
                self.text[i][key] = text
        for values in new:
            self.add(values)
        return count, len(new)
