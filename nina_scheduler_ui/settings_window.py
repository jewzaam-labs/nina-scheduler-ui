"""The Settings dialog: database path, NINA folder, which profiles are on."""

import tkinter as tk
from tkinter import filedialog, ttk

from nina_scheduler_ui import dpi
from nina_scheduler_ui.widgets import CHECKED, GREY, UNCHECKED, check_clicked

PATHS = (
    (
        "scheduler_db",
        "Scheduler database",
        "file",
        "the Target Scheduler plugin's schedulerdb.sqlite "
        "(default: AppData/Local/NINA/SchedulerPlugin)",
    ),
    (
        "nina_profiles_dir",
        "NINA profiles folder",
        "dir",
        "holds the *.profile files: profile names and each profile's "
        "saved-targets folder",
    ),
)
COLUMNS = (
    ("on", "Enabled", 70),
    ("name", "Profile", 330),
    ("where", "Found in", 140),
    ("id", "Id", 300),
)


class SettingsWindow:
    def __init__(
        self, parent, controller, *, cfg, profiles, dpi_scale=1.0, _utest=False
    ):
        self._controller = controller
        self._dpi_scale = dpi_scale
        self._picks = {pid: cfg.enabled(pid) for pid, _, _, _ in profiles}
        self.top = tk.Toplevel(parent)
        self.top.title("Settings")
        self.top.transient(parent)
        self.top.geometry(dpi.scale_geometry("900x480", dpi_scale))
        self.top.protocol("WM_DELETE_WINDOW", self.top.destroy)
        self.vars = {k: tk.StringVar(value=str(cfg[k])) for k, _, _, _ in PATHS}
        self._build_paths()
        self._build_profiles(profiles)
        bf = ttk.Frame(self.top)
        bf.pack(fill="x", padx=10, pady=8)
        ttk.Button(bf, text="Cancel", command=self.top.destroy).pack(side="right")
        ttk.Button(bf, text="Save", command=self.save).pack(side="right", padx=6)
        if not _utest:
            self.top.wait_visibility()
            self.top.grab_set()

    def _s(self, px):
        return dpi.scaled(px, self._dpi_scale)

    def _browse(self, key, kind):
        var = self.vars[key]
        if kind == "file":
            picked = filedialog.askopenfilename(parent=self.top, initialfile=var.get())
        else:
            picked = filedialog.askdirectory(
                parent=self.top, initialdir=var.get() or None
            )
        var.set(picked or var.get())

    def _build_paths(self):
        frm = ttk.Frame(self.top)
        frm.pack(fill="x", padx=10, pady=8)
        frm.columnconfigure(1, weight=1)
        for n, (key, label, kind, hint) in enumerate(PATHS):
            r = n * 2
            ttk.Label(frm, text=label).grid(row=r, column=0, sticky="w", pady=3)
            ttk.Entry(frm, textvariable=self.vars[key]).grid(
                row=r, column=1, sticky="ew", padx=6
            )
            ttk.Button(
                frm,
                text="Browse…",
                command=lambda key=key, kind=kind: self._browse(key, kind),
            ).grid(row=r, column=2)
            ttk.Label(frm, text=hint, foreground=GREY).grid(
                row=r + 1, column=1, sticky="w", padx=6
            )

    def _build_profiles(self, profiles):
        ttk.Label(
            self.top, text="Profiles (untick to hide a profile and stop syncing it)"
        ).pack(anchor="w", padx=10)
        self.tree = ttk.Treeview(
            self.top,
            show="headings",
            columns=[c for c, _, _ in COLUMNS],
            height=8,
            selectmode="browse",
        )
        for c, title, width in COLUMNS:
            self.tree.heading(c, text=title)
            self.tree.column(
                c,
                width=self._s(width),
                anchor="center" if c == "on" else "w",
                stretch=c == "name",
            )
        self.tree.pack(fill="both", expand=True, padx=10, pady=4)
        for pid, label, in_db, in_nina in profiles:
            where = " + ".join(
                w for w, f in (("scheduler", in_db), ("NINA", in_nina)) if f
            )
            mark = CHECKED if self._picks[pid] else UNCHECKED
            self.tree.insert(
                "", "end", iid=pid, values=(mark, label, where, pid)
            )
        self.tree.bind("<Button-1>", self._click, add="+")

    def _click(self, ev):
        iid = check_clicked(self.tree, ev)
        if iid:
            self._picks[iid] = not self._picks[iid]
            self.tree.set(iid, "on", CHECKED if self._picks[iid] else UNCHECKED)

    def save(self):
        done = self._controller.apply_settings(
            parent=self.top,
            scheduler_db=self.vars["scheduler_db"].get().strip(),
            nina_profiles_dir=self.vars["nina_profiles_dir"].get().strip(),
            picks=dict(self._picks),
        )
        if done:
            self.top.destroy()
