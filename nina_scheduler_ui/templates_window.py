"""The exposure templates window: every template of a profile side by side, one
column each, every field editable. Edits are staged and written on Save."""

import tkinter as tk
from tkinter import ttk

from nina_scheduler_ui import dpi
from nina_scheduler_ui import templates as tp
from nina_scheduler_ui.widgets import EDITED_BG, FONT_BOLD, GREY

ERROR_BG, BORDER, DELETED_BG = "#f4b6b6", "#adadad", "#c9c9c9"
MORE_BG, MORE_FG = "#cfe2f8", "#1f4e8c"  # the bands that say "more this way"
HELP = (
    "One column per template, in the order they were created. Tab moves across "
    "the templates, Enter moves down, Shift + mouse wheel scrolls sideways. "
    "Nothing is written until Save."
)
CELL_WIDTH = 11  # characters
ROW_HEIGHT = 29  # pixels at 100 %; the same in the names column and the table
USAGE = (("plans", "Exposure plans using it"), ("with_frames", "  with frames taken"))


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
        self.delete_buttons = []  # one per template
        self.copy_dialog = None
        self.top = tk.Toplevel(parent)
        self.top.title("Exposure templates")
        self.top.transient(parent)
        self.top.protocol("WM_DELETE_WINDOW", self.close)
        self._build_bar()
        self.status = ttk.Label(self.top, anchor="w")
        self.status.pack(side="bottom", fill="x", padx=8, pady=(0, 6))
        self._build_body()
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

    def _build_body(self):
        """The setting names stay put on the left; the templates scroll sideways
        in a canvas when they are wider than the window. The scrollbar always has
        its place, so narrowing the window cannot push it out of sight."""
        body = tk.Frame(self.top)
        body.pack(fill="both", expand=True, padx=8, pady=(0, 6))
        body.columnconfigure(2, weight=1)
        self.names = tk.Frame(body)
        self.names.grid(row=0, column=0, sticky="nw")
        self.canvas = tk.Canvas(body, highlightthickness=0)
        self.canvas.grid(row=0, column=2, sticky="nsew")
        self.table = tk.Frame(self.canvas)
        self.canvas.create_window((0, 0), window=self.table, anchor="nw")
        # A band on each side shows an arrow while templates are hidden that way.
        self.more = {}
        for column, step in ((1, -1), (3, 1)):
            band = tk.Label(body, width=2, font=FONT_BOLD, fg=MORE_FG, cursor="hand2")
            band.grid(row=0, column=column, sticky="ns")
            band.bind("<Button-1>", lambda e, s=step: self._scroll(s))
            self.more[step] = band
        self.hbar = tk.Scrollbar(  # not ttk: the Windows 11 themed one is a hairline
            body, orient="horizontal", command=self.canvas.xview, width=self._s(18)
        )
        self.hbar.grid(row=1, column=2, sticky="ew")
        self.canvas.config(xscrollcommand=self._scrolled)
        self.top.bind("<Shift-MouseWheel>", self._wheel)

    def _wheel(self, event):
        self._scroll(-1 if event.delta > 0 else 1)

    def _scroll(self, step):
        """One template to the left (-1) or right (1)."""
        self.canvas.xview_scroll(step, "units")

    def _scrolled(self, first, last):
        """The canvas moved: move the scrollbar and show where there is more."""
        self.hbar.set(first, last)
        hidden = {-1: float(first) > 0.001, 1: float(last) < 0.999}
        for step, band in self.more.items():
            band.config(
                text={-1: "◀", 1: "▶"}[step] if hidden[step] else "",
                bg=MORE_BG if hidden[step] else self.top.cget("bg"),
            )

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
        """Rebuild the names column and the table from the staged edits."""
        for frame in (self.names, self.table):
            for child in frame.winfo_children():
                child.destroy()
        self.cells, self.delete_buttons = {}, []
        if self.edits.rows:
            self._render_templates(range(len(self.edits.rows)))
        else:
            text = "This profile has no exposure templates yet."
            ttk.Label(self.names, text=text).grid(row=0, column=0, sticky="w")
        self._fit()
        self.sync_buttons()

    def _render_templates(self, columns):
        row = 0
        for field in tp.FIELDS:
            if field.key in tp.HEADINGS:
                self._name(row, tp.HEADINGS[field.key], font=FONT_BOLD)
                row += 1
            self._name(row, field.label)
            for i in columns:
                self._build_cell(row, i, field)
                self._paint(i, field.key)
            row += 1
        row = self._render_usage(row, columns)
        for i in columns:
            self._build_delete(row, i)
        for r in range(row + 1):  # equal heights keep names and cells in line
            self.names.rowconfigure(r, minsize=self._s(ROW_HEIGHT))
            self.table.rowconfigure(r, minsize=self._s(ROW_HEIGHT))

    def _render_usage(self, row, columns):
        """Read-only rows: how many exposure plans use each template."""
        for key, label in USAGE:
            self._name(row, label, foreground=GREY)
            for i in columns:
                value = "" if self.edits.is_new(i) else self.edits.rows[i][key]
                ttk.Label(self.table, text=value, foreground=GREY).grid(
                    row=row, column=i, sticky="w", padx=4
                )
            row += 1
        return row

    def _name(self, row, text, **look):
        ttk.Label(self.names, text=text, **look).grid(
            row=row, column=0, sticky="w", padx=(0, self._s(10))
        )

    def _fit(self):
        """Size the canvas to the table, but never wider than the screen allows."""
        self.top.update_idletasks()
        width, height = self.table.winfo_reqwidth(), self.table.winfo_reqheight()
        room = self.top.winfo_screenwidth() - self.names.winfo_reqwidth() - self._s(130)
        column = self.cells[0, "name"][0].winfo_reqwidth() if self.cells else 0
        self.canvas.config(
            xscrollincrement=column,  # the arrows and the wheel move one template
            scrollregion=(0, 0, width, height),
            width=max(min(width, room), 1),
            height=max(height, 1),
        )

    def _build_cell(self, row, i, field):
        frame = tk.Frame(self.table, padx=2, pady=2)
        frame.grid(row=row, column=i, sticky="ew")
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
            w = tk.Entry(  # not ttk: its background shows the cell's state
                frame,
                textvariable=var,
                width=CELL_WIDTH + 3,
                relief="flat",
                highlightthickness=1,
                highlightbackground=BORDER,
                disabledbackground=DELETED_BG,
            )
        if field.kind == "bool":
            w.pack()
        else:
            w.pack(fill="x")
        if field.hint:
            try:
                w.config(placeholder=field.hint, placeholderforeground=GREY)
            except tk.TclError:
                # shortcut: no hint on Tk 8.6 (the option came with Tk 9); the
                # user guide says what a blank means. Draw it by hand if 8.6 matters.
                pass
        if i in self.edits.deleted:
            w.config(state="disabled")
        w.bind("<Return>", lambda e: self._focus_below(i, field.key))
        w.bind("<FocusIn>", lambda e: self._see(i))
        var.trace_add("write", lambda *a: self._edited(i, field.key))
        self.cells[i, field.key] = (frame, var, w)

    def _build_delete(self, row, i):
        text = "Undo" if i in self.edits.deleted else "Delete"
        button = ttk.Button(
            self.table, text=text, command=lambda: self.toggle_delete(i)
        )
        button.grid(row=row, column=i, padx=2, pady=(self._s(4), 0), sticky="ew")
        self.delete_buttons.append(button)

    def _focus_below(self, i, key):
        """Enter: the same template's next field (the first one after the last)."""
        at = tp.COLUMNS.index(key)
        self.cells[i, tp.COLUMNS[(at + 1) % len(tp.COLUMNS)]][2].focus_set()
        return "break"

    def _see(self, i):
        """Scroll sideways until template i is in view."""
        frame = self.cells[i, "name"][0]
        left, width = frame.winfo_x(), frame.winfo_width()
        total, view = self.table.winfo_reqwidth(), self.canvas.winfo_width()
        start = self.canvas.canvasx(0)
        if left < start:
            self.canvas.xview_moveto(left / total)
        elif left + width > start + view:
            self.canvas.xview_moveto((left + width - view) / total)

    # ---- editing -----------------------------------------------------------
    def _edited(self, i, key):
        self.edits.set(i, key, self.cells[i, key][1].get())
        # a name can make another template's name a duplicate, or stop it being one
        for j in range(len(self.edits.rows)) if key == "name" else (i,):
            self._paint(j, key)
        self.sync_buttons()

    def _paint(self, i, key):
        """Grey behind a template to be deleted, red behind a cell that cannot be
        saved, yellow behind an unsaved one."""
        if i in self.edits.deleted:
            colour = DELETED_BG
        elif self.edits.error(i, key):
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

    def toggle_delete(self, i):
        """Stage template i for deletion, or take that back."""
        row = self.edits.rows[i]
        name = self.edits.text[i]["name"] or "the new template"
        if row.get("with_frames"):
            self.note(
                f"'{name}' cannot be deleted: {row['with_frames']} of its exposure "
                "plans have frames taken."
            )
            return
        staged = i not in self.edits.deleted and not self.edits.is_new(i)
        self.edits.delete(i)
        self._render()
        if staged and row.get("plans"):
            self.note(
                f"'{name}' and the {row['plans']} exposure plans that use it (no "
                "frames taken) are deleted on Save."
            )
        elif staged:
            self.note(f"'{name}' is deleted on Save.")
        else:
            self.note(HELP)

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
            parent=self.top,
            profile_id=self.profile_id,
            updates=updates,
            new=new,
            delete=self.edits.deletions(),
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
