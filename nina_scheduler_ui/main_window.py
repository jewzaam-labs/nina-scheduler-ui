"""The target list window: renders the model, hands actions to the controller."""

import tkinter as tk
from tkinter import ttk

from nina_scheduler_ui import dpi
from nina_scheduler_ui.templates import MAX_INT
from nina_scheduler_ui.widgets import (
    CHECKED,
    EDITED_BG,
    FONT_BOLD,
    GREEN,
    GREY,
    ODD_BG,
    UNCHECKED,
    check_clicked,
)

COLS = {
    "active": ("Active", 60),
    "name": ("Target", 340),
    "prio": ("Prio", 55),
    "done": ("Progress", 85),
    "hours": ("Hours desired", 105),
    "left": ("Hours remaining", 120),
}
HELP = (
    "Space toggles Active for the selected target. Tab or Enter enters the "
    "Desired boxes (Tab / Shift-Tab to move, Enter or Esc back to the list)."
)
RIGHT = ("done", "hours", "left")  # numeric columns are right-justified
FORM_COLUMNS = (50, 70, 80, 90, 90, 90, 90)  # minimum widths of the detail form
FORM_HEADS = (
    (2, "Progress"),
    (3, "Desired"),
    (4, "Remaining"),
    (5, "Desired"),
    (6, "Remaining"),
)
DEFAULT_GEOMETRY = "1100x800"
# Rows are identified by target name, but Tk has no empty item id: a target
# without a name gets this id (a private-use character no name will contain).
NO_NAME_ID, NO_NAME_TEXT = "\uf8ff", "(no name)"


def _name_of(iid):
    """The target name behind a list row."""
    return "" if iid == NO_NAME_ID else iid


class MainWindow:
    """A Toplevel held by composition; the model owns the data."""

    def __init__(self, root, controller, model, *, dpi_scale=1.0, saved=None):
        self._controller = controller
        self._model = model
        self._dpi_scale = dpi_scale
        self.top = tk.Toplevel(root)
        self.top.title("Scheduler targets")
        geometry = (saved or {}).get("geometry", DEFAULT_GEOMETRY)
        self.top.geometry(dpi.scale_geometry(geometry, dpi_scale))
        self.form_key, self.fw, self.busy = None, {}, False
        self._clip = {}
        self._build_bar()
        self._build_body()
        self.top.protocol("WM_DELETE_WINDOW", controller.close)
        self.set_status(HELP)
        self.sync_buttons()

    def _s(self, px):
        return dpi.scaled(px, self._dpi_scale)

    # ---- construction ----------------------------------------------------
    def _build_bar(self):
        self._build_menu()
        bar = ttk.Frame(self.top)
        bar.pack(fill="x", padx=6, pady=6)
        c = self._controller
        self.profile = ttk.Combobox(
            bar, state="readonly", width=32, values=[n for _, n in self._model.labels]
        )
        self.profile.pack(side="left")
        self.profile.bind(
            "<<ComboboxSelected>>", lambda e: c.switch_profile(self.profile.get())
        )
        self.search = tk.StringVar()
        self.search.trace_add("write", lambda *a: self.on_filter())
        ttk.Label(bar, text="filter").pack(side="left", padx=(16, 4))
        ttk.Entry(bar, textvariable=self.search, width=24).pack(side="left")
        self.save_btn = ttk.Button(bar, text="Save", command=c.save)
        self.save_btn.pack(side="right")
        self.discard_btn = ttk.Button(bar, text="Discard", command=c.discard)
        self.discard_btn.pack(side="right", padx=4)
        self.legend = tk.Label(bar, text="", width=16)
        self.legend.pack(side="right", padx=8)
        self.status = ttk.Label(self.top, anchor="w")
        self.status.pack(side="bottom", fill="x", padx=6)

    def _build_menu(self):
        """File: the occasional actions. View: what the list shows."""
        c, m = self._controller, self._model
        menubar = tk.Menu(self.top, tearoff=False)
        file_menu = tk.Menu(menubar, tearoff=False)
        for label, mnemonic, key, command in (
            ("Reload", 0, "F5", c.reload),
            ("Sync from NINA…", 0, None, c.open_sync),
            ("Templates…", 0, None, c.open_templates),
            ("Settings…", 1, None, c.open_settings),  # S is taken by Sync
        ):
            file_menu.add_command(
                label=label, underline=mnemonic, accelerator=key, command=command
            )
        menubar.add_cascade(label="File", underline=0, menu=file_menu)
        self.plans_only = tk.BooleanVar(value=m.plans_only)
        self.show_inactive = tk.BooleanVar(value=m.show_inactive)
        view_menu = tk.Menu(menubar, tearoff=False)
        for label, var in (
            ("With plans only", self.plans_only),
            ("Show inactive", self.show_inactive),
        ):
            view_menu.add_checkbutton(
                label=label, underline=0, variable=var, command=self.on_filter
            )
        menubar.add_cascade(label="View", underline=0, menu=view_menu)
        self.top.config(menu=menubar)
        self.top.bind("<F5>", lambda e: c.reload())

    def _build_body(self):
        pw = ttk.PanedWindow(self.top, orient="vertical")
        pw.pack(fill="both", expand=True, padx=6)
        frame = tk.Frame(pw)
        self.tree = ttk.Treeview(frame, show="headings", selectmode="extended")
        bar = tk.Scrollbar(  # not ttk: the Windows 11 themed one is a hairline
            frame, command=self.tree.yview, width=self._s(18)
        )
        self.tree.config(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        pw.add(frame, weight=2)
        for tag, opt in (
            ("odd", {"background": ODD_BG}),
            ("complete", {"foreground": GREEN}),
            ("inactive", {"foreground": GREY}),
            ("edited", {"background": EDITED_BG}),
        ):
            self.tree.tag_configure(tag, **opt)
        self._bind_tree()
        self.box = ttk.LabelFrame(pw, text="Selected target")
        pw.add(self.box, weight=3)
        self.form = tk.Frame(self.box)
        self.form.pack(fill="x", padx=8, pady=6, anchor="n")

    def _bind_tree(self):
        t = self.tree
        t.bind("<space>", lambda e: (self.toggle_active(), "break")[1])
        t.bind("<Control-c>", lambda e: (self.copy_counts(), "break")[1])
        t.bind("<Control-v>", lambda e: (self.paste_counts(), "break")[1])
        t.bind("<Button-1>", self.on_click, add="+")
        t.bind("<<TreeviewSelect>>", lambda e: self.show_detail())
        # Tab or Enter from the list enters the first Desired box
        t.bind("<Tab>", lambda e: (self.focus_form(0), "break")[1])
        t.bind("<Return>", lambda e: self.focus_form(0))
        # clicking a target keeps the cursor in the list
        t.bind("<ButtonRelease-1>", lambda e: t.focus_set())

    # ---- small state -----------------------------------------------------
    def set_status(self, msg):
        self.status.config(text=msg)

    def sync_buttons(self):
        n = self._model.has_pending
        for b in (self.save_btn, self.discard_btn):
            b.state(["!disabled"] if n else ["disabled"])
        self.legend.config(
            text="Unsaved changes" if n else "",
            bg=EDITED_BG if n else self.top.cget("bg"),
        )

    def set_profiles(self, labels, selected=None):
        """Fill the profile drop-down; selected is a label or None."""
        self.profile.config(values=[n for _, n in labels])
        self.profile.set(selected or "")

    def reset_form(self):
        self.form_key = None

    def geometry(self):
        """The window size and position with the size at 100 % scale."""
        return dpi.unscale_geometry(self.top.geometry(), self._dpi_scale)

    def on_filter(self):
        m = self._model
        m.plans_only = self.plans_only.get()
        m.show_inactive = self.show_inactive.get()
        m.search = self.search.get()
        self.refresh()

    # ---- the list --------------------------------------------------------
    def _configure_columns(self):
        m = self._model
        self.tree["columns"] = list(COLS)
        for c, (title, width) in COLS.items():
            if c == m.sort_key:
                title += " ▼" if m.sort_rev else " ▲"
            anchor = "w" if c == "name" else "e" if c in RIGHT else "center"
            self.tree.heading(
                c, text=title, command=lambda c=c: self.sort_by(c), anchor=anchor
            )
            self.tree.column(
                c, width=self._s(width), anchor=anchor, stretch=c == "name"
            )

    @staticmethod
    def _tags(ch, inactive, t, position):
        tags = ("edited",) if ch else ()
        tags += ("inactive",) if inactive else ()
        tags += ("complete",) if t["complete"] else ()
        return tags + (("odd",) if not ch and position % 2 else ())

    def _insert_row(self, position, item):
        r, ch, inactive, t = item
        self.tree.insert(
            "",
            "end",
            iid=r["name"] or NO_NAME_ID,
            tags=self._tags(ch, inactive, t, position),
            values=[
                UNCHECKED if inactive else CHECKED,
                r["name"] or NO_NAME_TEXT,
                r["priority"],
                t["done"],
                f"{t['hours']:.1f}" if t["want"] else "",
                f"{t['left']:.1f}" if t["want"] else "",
            ],
        )

    def refresh(self):
        """Redraw the list, keeping the selection where the rows still exist."""
        m = self._model
        if m.profile_id is None:
            return
        keep = self.tree.selection()
        self._configure_columns()
        self.tree.delete(*self.tree.get_children())
        for position, item in enumerate(m.visible()):
            self._insert_row(position, item)
        keep = [k for k in keep if self.tree.exists(k)]
        if keep:
            self.tree.selection_set(keep)
        self.show_detail()
        self.sync_buttons()
        shown = len(self.tree.get_children())
        self.set_status(f"{shown} shown, {m.inactive_count()} inactive.  {HELP}")

    def clear(self):
        """Empty the list (no profile selected)."""
        self.tree.delete(*self.tree.get_children())
        self.show_detail()
        self.sync_buttons()

    def sort_by(self, column):
        self._model.sort_by(column)
        self.refresh()

    def on_click(self, ev):
        iid = check_clicked(self.tree, ev)
        if iid:
            self.tree.selection_set(iid)
            self.toggle_active()
            return "break"
        return None

    def toggle_active(self):
        self._model.toggle([_name_of(i) for i in self.tree.selection()])
        self.refresh()

    def copy_counts(self):
        """Ctrl+C: remember the desired images per filter of the selected target."""
        sel = self.tree.selection()
        if len(sel) != 1:
            self.set_status("Select one target to copy its desired images.")
            return
        self._clip = self._model.counts(_name_of(sel[0]))
        self.set_status(f"Copied the desired images of {sel[0]}.")

    def paste_counts(self):
        """Ctrl+V: set the copied desired images on every selected target."""
        if not self._clip:
            self.set_status("Nothing copied: select a target and press Ctrl+C.")
            return
        names = [_name_of(i) for i in self.tree.selection()]
        n, skipped = self._model.paste_counts(names, self._clip)
        self.form_key = None  # the boxes show the pasted values
        self.refresh()
        msg = f"Pasted {n} counts onto {len(names)} targets."
        if skipped:
            who, f = skipped[0]
            msg += f" Skipped {len(skipped)} (no plan possible), e.g. {f} on {who}."
        self.set_status(msg)

    # ---- detail form -----------------------------------------------------
    def show_detail(self):
        m = self._model
        sel = [_name_of(i) for i in self.tree.selection()]
        if not sel or sel[0] not in {r["name"] for r in m.rows}:
            self.box.config(text="Selected target (select one above)")
            for w in self.form.winfo_children():
                w.destroy()
            self.form_key, self.fw = None, {}
            return
        r = m.row(sel[0])
        self.box.config(text=f"Selected target: {r['name'] or NO_NAME_TEXT}")
        fl = m.shown_filters(r)
        key = (r["name"], tuple(fl))
        if key != self.form_key:  # rebuild only when the target changes
            self.build_form(fl)
            self.form_key = key
        self.update_form(r)

    def _label(self, text, row, col, span=1, anchor="e", **kw):
        w = tk.Label(self.form, text=text, anchor=anchor, **kw)
        w.grid(row=row, column=col, columnspan=span, sticky="nsew", padx=4, pady=1)
        return w

    def _form_header(self):
        lab = self._label
        for c, w in enumerate(FORM_COLUMNS):
            self.form.columnconfigure(c, minsize=self._s(w))
        lab("", 0, 0, 3)
        lab("Images", 0, 3, 2, anchor="center", relief="groove")
        lab("Hours", 0, 5, 2, anchor="center", relief="groove")
        lab("Filter", 1, 0, 2, anchor="w", font=FONT_BOLD)
        for c, t in FORM_HEADS:
            lab(t, 1, c, font=FONT_BOLD)

    def _form_row(self, i, fn):
        row, lab = i + 2, self._label
        w = {"name": lab("", row, 0, anchor="w"), "exp": lab("", row, 1)}
        w["prog"] = lab("", row, 2)
        var = tk.StringVar()
        en = ttk.Entry(self.form, width=8, justify="right", textvariable=var)
        en.grid(row=row, column=3, padx=4, pady=1, sticky="ew")  # the editable box
        w.update(var=var, spin=en, irem=lab("", row, 4))
        w.update(hdes=lab("", row, 5), hrem=lab("", row, 6))
        var.trace_add("write", lambda *a, fn=fn, var=var: self.on_type(fn, var))
        self._bind_entry(en, i, fn)
        return w

    def _bind_entry(self, en, i, fn):
        en.bind("<FocusIn>", lambda e: en.after(1, lambda: en.select_range(0, "end")))
        en.bind("<FocusOut>", lambda e: self.update_form(self.current_row(), reset=fn))
        # Tab / Shift-Tab walk the Desired boxes; Enter and Escape return to the
        # list (Escape never undoes anything)
        en.bind("<Tab>", lambda e: self.focus_form(i + 1))
        en.bind("<Shift-Tab>", lambda e: self.focus_form(i - 1))
        en.bind("<ISO_Left_Tab>", lambda e: self.focus_form(i - 1))
        en.bind("<Return>", lambda e: self.focus_form(-1))
        en.bind("<Escape>", lambda e: self.focus_form(-1))

    def current_row(self):
        return self._model.row(self.form_key[0])

    def build_form(self, fl):
        for w in self.form.winfo_children():
            w.destroy()
        self.fw = {}
        self._form_header()
        for i, fn in enumerate(fl):
            self.fw[fn] = self._form_row(i, fn)
        tk.Label(
            self.form,
            text="Type in the white boxes to set the desired images.",
            fg=GREY,
        ).grid(row=len(fl) + 2, column=0, columnspan=7, sticky="w", pady=(8, 0))

    def _show_cell(self, w, fn, r):
        d, a, e = self._model.cell(r, fn)
        e = e or 0
        rem = max(d - a, 0)
        complete = d > 0 and a >= d
        fg = GREEN if complete else "#000"
        w["name"].config(text=fn, fg=fg)
        w["exp"].config(text=f"({e:g} s)", fg=fg)
        w["prog"].config(
            text="n/a" if not d else "✓ 100%" if complete else f"{100 * a / d:.0f}%",
            fg=fg,
        )
        w["irem"].config(text=rem, fg=fg)
        w["hdes"].config(text=f"{d * e / 3600:.1f}", fg=fg)
        w["hrem"].config(text=f"{rem * e / 3600:.1f}", fg=fg)
        return d

    def update_form(self, r, reset=None):
        self.busy = True
        try:
            for fn, w in self.fw.items():
                d = self._show_cell(w, fn, r)
                if reset == fn or not w["spin"].focus_get() == w["spin"]:
                    w["var"].set(str(d))
        finally:
            self.busy = False

    def on_type(self, fn, var):
        if self.busy or self.form_key is None:
            return
        text = var.get().strip()
        # blank/invalid while typing is restored on focus-out; so is a count the
        # plugin's 32-bit integer cannot hold
        if not (text.isascii() and text.isdigit()) or int(text) > MAX_INT:
            return
        try:
            self._model.put(self.form_key[0], fn, int(text))
        except ValueError as err:
            self.set_status(str(err))
            return
        self.refresh()

    def focus_form(self, i):
        """Focus Desired box i (text selected); out of range returns to the list."""
        spins = [w["spin"] for w in self.fw.values()]
        (spins[i] if 0 <= i < len(spins) else self.tree).focus_set()
        return "break"
