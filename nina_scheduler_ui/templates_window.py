"""The exposure templates window: every template of a profile side by side, one
column each, every field editable. Edits are staged and written on Save."""

import tkinter as tk
from tkinter import ttk

from nina_scheduler_ui import dpi
from nina_scheduler_ui import templates as tp
from nina_scheduler_ui.widgets import EDITED_BG, FONT_BOLD

ERROR_BG, BORDER = "#f4b6b6", "#adadad"
HELP = (
    "One column per template, in the order they were created. Tab moves across "
    "the templates, Enter moves down. Nothing is written until Save."
)
CELL_WIDTH = 11  # characters


class TemplatesWindow:
    def __init__(
        self, parent, controller, *, profiles, profile_id, dpi_scale=1.0, _utest=False
    ):
        """profiles: [(id, label, number of templates)] to choose from."""
        self._controller = controller
        self._profiles = profiles
        self._dpi_scale = dpi_scale
        self._utest = _utest
        self.cells = {}  # (template index, field key) -> (frame, variable, widget)
        self.copy_dialog = None
        self.top = tk.Toplevel(parent)
        self.top.title("Exposure templates")
        self.top.transient(parent)
        self.top.protocol("WM_DELETE_WINDOW", self.close)
        self._build_bar()
        self.status = ttk.Label(self.top, anchor="w")
        self.status.pack(side="bottom", fill="x", padx=8, pady=(0, 6))
        self.table = tk.Frame(self.top)
        self.table.pack(fill="both", expand=True, padx=8, pady=(0, 6))
        known = [i for i, _, _ in profiles]
        self.load(profile_id if profile_id in known else known[0])
        if not _utest:
            self.top.wait_visibility()
            self.top.grab_set()

    def _s(self, px):
        return dpi.scaled(px, self._dpi_scale)

    # ---- construction ----------------------------------------------------
    def _build_bar(self):
        bar = ttk.Frame(self.top)
        bar.pack(fill="x", padx=8, pady=8)
        self.profile = ttk.Combobox(
            bar, state="readonly", width=32, values=[n for _, n, _ in self._profiles]
        )
        self.profile.pack(side="left")
        self.profile.bind("<<ComboboxSelected>>", lambda e: self.switch_profile())
        ttk.Button(bar, text="New template", command=self.new_template).pack(
            side="left", padx=(16, 4)
        )
        self.copy_btn = ttk.Button(
            bar, text="Copy from profile…", command=self.open_copy
        )
        self.copy_btn.pack(side="left")
        self.save_btn = ttk.Button(bar, text="Save", command=self.save)
        self.save_btn.pack(side="right")
        self.discard_btn = ttk.Button(bar, text="Discard", command=self.discard)
        self.discard_btn.pack(side="right", padx=4)
        self.legend = tk.Label(bar, text="", width=16)
        self.legend.pack(side="right", padx=8)

    def _label_of(self, profile_id):
        return next(n for i, n, _ in self._profiles if i == profile_id)

    def load(self, profile_id):
        """Show this profile's templates as stored; staged edits are dropped."""
        self.profile_id = profile_id
        self.profile.set(self._label_of(profile_id))
        rows, self.wheel = self._controller.load_templates(profile_id)
        self.edits = tp.TemplateEdits(rows)
        self._note = HELP  # shown while no cell is in error
        self._render()

    def _render(self):
        """Rebuild the grid from the staged edits."""
        for child in self.table.winfo_children():
            child.destroy()
        self.cells = {}
        count = len(self.edits.rows)
        if not count:
            text = "This profile has no exposure templates yet."
            ttk.Label(self.table, text=text).grid(row=0, column=0, sticky="w")
        row = 0
        for field in tp.FIELDS:
            if field.key in tp.HEADINGS:
                head = ttk.Label(
                    self.table, text=tp.HEADINGS[field.key], font=FONT_BOLD
                )
                head.grid(row=row, column=0, sticky="w", pady=(self._s(8), 0))
                row += 1
            if count:
                label = ttk.Label(self.table, text=field.label)
                label.grid(row=row, column=0, sticky="w", padx=(0, self._s(10)))
            for i in range(count):
                self._build_cell(row, i, field)
            row += 1
        for i in range(count):
            for key in tp.COLUMNS:
                self._paint(i, key)
        self.sync_buttons()

    def _build_cell(self, row, i, field):
        frame = tk.Frame(self.table, padx=2, pady=2)
        frame.grid(row=row, column=i + 1, sticky="ew")
        var = tk.StringVar(value=self.edits.text[i][field.key])
        if field.key == "filtername":  # free text when NINA's filter list is unknown
            w = ttk.Combobox(
                frame, textvariable=var, width=CELL_WIDTH, values=self.wheel
            )
        elif field.kind == "choice":
            w = ttk.Combobox(
                frame,
                textvariable=var,
                width=CELL_WIDTH,
                values=field.choices,
                state="readonly",
            )
        elif field.kind == "bool":
            w = ttk.Checkbutton(frame, variable=var, onvalue="1", offvalue="0")
        else:
            justify = "left" if field.kind == "text" else "right"
            w = tk.Entry(  # not ttk: its background shows the cell's state
                frame,
                textvariable=var,
                width=CELL_WIDTH + 3,
                justify=justify,
                relief="flat",
                highlightthickness=1,
                highlightbackground=BORDER,
            )
        if field.kind == "bool":
            w.pack()
        else:
            w.pack(fill="x")
        w.bind("<Return>", lambda e: self._focus_below(i, field.key))
        var.trace_add("write", lambda *a: self._edited(i, field.key))
        self.cells[i, field.key] = (frame, var, w)

    def _focus_below(self, i, key):
        """Enter: the same template's next field (the first one after the last)."""
        at = tp.COLUMNS.index(key)
        self.cells[i, tp.COLUMNS[(at + 1) % len(tp.COLUMNS)]][2].focus_set()
        return "break"

    # ---- editing -----------------------------------------------------------
    def _edited(self, i, key):
        self.edits.set(i, key, self.cells[i, key][1].get())
        # a name can make another template's name a duplicate, or stop it being one
        for j in range(len(self.edits.rows)) if key == "name" else (i,):
            self._paint(j, key)
        self.sync_buttons()

    def _paint(self, i, key):
        """Red behind a cell that cannot be saved, yellow behind an unsaved one."""
        if self.edits.error(i, key):
            colour = ERROR_BG
        elif self.edits.changed(i, key):
            colour = EDITED_BG
        else:
            colour = self.top.cget("bg")
        frame, _, widget = self.cells[i, key]
        frame.config(bg=colour)
        if widget.winfo_class() == "Entry":
            widget.config(bg="white" if colour == self.top.cget("bg") else colour)

    def sync_buttons(self):
        pending, errors = self.edits.pending, self.edits.errors()
        self.save_btn.state(["!disabled"] if pending and not errors else ["disabled"])
        self.discard_btn.state(["!disabled"] if pending else ["disabled"])
        self.legend.config(
            text="Unsaved changes" if pending else "",
            bg=EDITED_BG if pending else self.top.cget("bg"),
        )
        self.status.config(text=errors[0] if errors else self._note)

    def note(self, text):
        """A message for the status line; an error in a cell takes its place."""
        self._note = text
        self.sync_buttons()

    # ---- actions -----------------------------------------------------------
    def _discard_ok(self, question):
        return not self.edits.pending or self._controller.confirm(
            "Unsaved changes", question, parent=self.top
        )

    def switch_profile(self):
        label = self.profile.get()
        if not self._discard_ok("Discard unsaved template changes?"):
            self.profile.set(self._label_of(self.profile_id))
            return
        self.load(next(i for i, n, _ in self._profiles if n == label))

    def new_template(self):
        i = self.edits.add()
        self._render()
        self.cells[i, "name"][2].focus_set()

    def discard(self):
        self.load(self.profile_id)

    def save(self):
        updates, new = self.edits.changes()  # Save is disabled while a cell is in error
        written = self._controller.save_templates(
            parent=self.top, profile_id=self.profile_id, updates=updates, new=new
        )
        if written is None:
            return
        self._profiles = self._controller.template_profiles()
        self.load(self.profile_id)
        self.note(written)

    def close(self):
        if self._discard_ok("Close and discard unsaved template changes?"):
            self.top.destroy()

    # ---- copy from another profile ---------------------------------------
    def open_copy(self):
        sources = [(i, n) for i, n, c in self._profiles if c and i != self.profile_id]
        if not sources:
            self.note("No other profile has exposure templates.")
            return
        self.copy_dialog = CopyDialog(
            self.top,
            sources,
            on_copy=self.copy_from,
            add_missing=not self.edits.rows,  # a profile without templates: all
            _utest=self._utest,
        )

    def copy_from(self, source_id, groups, add_missing):
        """Stage the chosen settings of another profile's templates."""
        theirs, _ = self._controller.load_templates(source_id)
        changed, added = self.edits.stage_copy(theirs, groups, add_missing)
        self._render()
        self.note(
            f"Copied from {self._label_of(source_id)}: {changed} values changed, "
            f"{added} templates added. Nothing is written until Save."
        )


class CopyDialog:
    """Pick the profile to copy from and which settings to take."""

    def __init__(self, parent, sources, *, on_copy, add_missing, _utest=False):
        self._sources, self._on_copy = sources, on_copy
        self.top = tk.Toplevel(parent)
        self.top.title("Copy from profile")
        self.top.transient(parent)
        body = ttk.Frame(self.top, padding=12)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Copy from").pack(anchor="w")
        self.source = ttk.Combobox(
            body, state="readonly", width=40, values=[n for _, n in sources]
        )
        self.source.current(0)
        self.source.pack(anchor="w", pady=(2, 10))
        text = "Templates with the same name get these settings:"
        ttk.Label(body, text=text).pack(anchor="w")
        self.groups = {}
        for group in tp.GROUPS:
            var = tk.BooleanVar(value=group == "Moon avoidance")
            ttk.Checkbutton(body, text=group, variable=var).pack(anchor="w", padx=12)
            self.groups[group] = var
        self.add_missing = tk.BooleanVar(value=add_missing)
        text = "Add the templates this profile does not have, with all their settings"
        ttk.Checkbutton(body, text=text, variable=self.add_missing).pack(
            anchor="w", pady=(10, 0)
        )
        foot = ttk.Frame(body)
        foot.pack(fill="x", pady=(12, 0))
        ttk.Button(foot, text="Cancel", command=self.top.destroy).pack(side="right")
        ttk.Button(foot, text="Copy", command=self.copy).pack(side="right", padx=6)
        if not _utest:
            self.top.wait_visibility()
            self.top.grab_set()

    def copy(self):
        source_id = self._sources[self.source.current()][0]
        groups = [g for g, var in self.groups.items() if var.get()]
        self.top.destroy()
        self._on_copy(source_id, groups, self.add_missing.get())
