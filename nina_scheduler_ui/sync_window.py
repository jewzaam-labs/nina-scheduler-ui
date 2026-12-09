"""The Sync from NINA dialog: tick what to apply, fill missing guids."""

import tkinter as tk
from tkinter import ttk

from nina_scheduler_ui import dpi
from nina_scheduler_ui.nina_targets import split_panel
from nina_scheduler_ui.widgets import CHECKED, UNCHECKED, check_clicked

COLUMNS = (
    ("pick", "Apply", 55),
    ("action", "Change", 120),
    ("target", "Target", 300),
    ("detail", "Details", 400),
)
KINDS = ("new", "changed", "gone")


def plan_lines(plan):
    """[(kind, action, name, detail, ticked by default)] for a sync plan."""
    lines = []
    for t in plan["new"]:
        detail = f"creates project '{split_panel(t['name'])[0]}'"
        lines.append(("new", "New target", t["name"], detail, True))
    for t in plan["changed"]:
        o = t["old"]
        detail = (
            f"RA {o[0]:.5f} → {t['ra']:.5f}, Dec {o[1]:.5f} → {t['dec']:.5f}, "
            f"rotation {o[2]:g} → {t['rotation']:g}"
        )
        lines.append(("changed", "Coordinates changed", t["name"], detail, True))
    for n in plan["gone"]:
        detail = "active in the scheduler; tick to make it inactive"
        lines.append(("gone", "Not in NINA", n, detail, False))
    return lines


class SyncWindow:
    def __init__(
        self, parent, controller, *, prof, plan, missing, dpi_scale=1.0, _utest=False
    ):
        self._controller = controller
        self._plan = plan
        self._dpi_scale = dpi_scale
        self._picks, self._items = {}, {}  # row id -> ticked / (kind, name)
        self.top = tk.Toplevel(parent)
        self.top.title("Sync from NINA")
        self.top.transient(parent)
        self.top.geometry(dpi.scale_geometry("900x520", dpi_scale))
        self.top.protocol("WM_DELETE_WINDOW", self.top.destroy)
        self._build_head(prof)
        self._build_list(plan_lines(plan))
        self._build_foot(missing)
        if not _utest:
            self.top.wait_visibility()
            self.top.grab_set()

    def _s(self, px):
        return dpi.scaled(px, self._dpi_scale)

    def _build_head(self, prof):
        head = (
            f"NINA profile '{prof['name']}': {len(prof['targets'])} saved targets "
            f"in {prof['folder']}"
        )
        if prof["errors"]:
            head += f"   ({len(prof['errors'])} unreadable: {prof['errors'][0]})"
        ttk.Label(self.top, text=head, wraplength=self._s(870), justify="left").pack(
            anchor="w", padx=8, pady=(8, 4)
        )

    def _build_list(self, lines):
        self.tree = ttk.Treeview(
            self.top,
            show="headings",
            columns=[c for c, _, _ in COLUMNS],
            selectmode="browse",
        )
        for c, title, width in COLUMNS:
            self.tree.heading(c, text=title)
            self.tree.column(
                c,
                width=self._s(width),
                anchor="center" if c == "pick" else "w",
                stretch=c == "detail",
            )
        self.tree.pack(fill="both", expand=True, padx=8)
        for kind, action, name, detail, on in lines:
            iid = self.tree.insert(
                "", "end", values=(CHECKED if on else UNCHECKED, action, name, detail)
            )
            self._picks[iid] = on
            self._items[iid] = (kind, name)
        if not lines:
            ttk.Label(self.top, text="Everything matches: nothing to sync.").pack(
                pady=6
            )
        self.tree.bind("<Button-1>", self._click, add="+")

    def _click(self, ev):
        iid = check_clicked(self.tree, ev)
        if iid:
            self._picks[iid] = not self._picks[iid]
            self.tree.set(iid, "pick", CHECKED if self._picks[iid] else UNCHECKED)

    def _build_foot(self, missing):
        foot = ttk.Frame(self.top)
        foot.pack(fill="x", padx=8, pady=8)
        self.guid_btn = ttk.Button(
            foot,
            text=f"Fill {sum(missing.values())} missing guids",
            state="normal" if missing else "disabled",
            command=self.fill_guids,
        )
        self.guid_btn.pack(side="left")
        ttk.Button(foot, text="Close", command=self.top.destroy).pack(side="right")
        self.apply_btn = ttk.Button(
            foot, text="Apply ticked changes", command=self.apply
        )
        self.apply_btn.pack(side="right", padx=6)

    def ticked(self, kind):
        return {
            name
            for iid, (k, name) in self._items.items()
            if k == kind and self._picks[iid]
        }

    def fill_guids(self):
        n = self._controller.fill_guids(parent=self.top)
        if n is not None:
            self.guid_btn.config(text=f"Filled {n} guids", state="disabled")

    def apply(self):
        new, changed, gone = (self.ticked(k) for k in KINDS)
        done = self._controller.apply_sync(
            parent=self.top,
            create=[t for t in self._plan["new"] if t["name"] in new],
            update=[t for t in self._plan["changed"] if t["name"] in changed],
            deactivate=sorted(gone),
        )
        if done:
            self.top.destroy()
