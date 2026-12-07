"""Scheduler target manager UI. Usage: py app.py [--db PATH] [--config PATH] [--allow-nina] [--force]"""
import argparse
import os
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

import store as st

DEFAULT_DB = os.path.expandvars(r"%LocalAppData%\NINA\SchedulerPlugin\schedulerdb.sqlite")
DEFAULT_CONFIG = os.path.expandvars(r"%Dropbox%\Family Room\Astrophotography\Data\database-config.json")


class App(tk.Tk):
    def __init__(self, store, allow_nina):
        super().__init__()
        self.title("Scheduler targets")
        self.geometry("1200x650")
        self.store, self.allow_nina = store, allow_nina
        self.pending = {}   # name -> {"hidden": bool, "counts": {filter: int}}
        self.rows, self.filters, self.profile_id = [], [], None

        bar = ttk.Frame(self); bar.pack(fill="x", padx=6, pady=6)
        self.profile = ttk.Combobox(bar, state="readonly", width=40, values=[l for _, l in store.profiles()])
        self.profile.pack(side="left"); self.profile.bind("<<ComboboxSelected>>", lambda e: self.switch_profile())
        self.show_hidden = tk.BooleanVar()
        ttk.Checkbutton(bar, text="show hidden", variable=self.show_hidden, command=self.refresh).pack(side="left", padx=8)
        self.search = tk.StringVar(); self.search.trace_add("write", lambda *a: self.refresh())
        ttk.Entry(bar, textvariable=self.search, width=24).pack(side="left"); ttk.Label(bar, text="filter").pack(side="left", padx=4)
        ttk.Button(bar, text="Save", command=self.save).pack(side="right")
        ttk.Button(bar, text="Discard", command=self.discard).pack(side="right", padx=4)
        self.status = ttk.Label(self, anchor="w"); self.status.pack(side="bottom", fill="x", padx=6)

        self.tree = ttk.Treeview(self, show="headings", selectmode="extended")
        self.tree.pack(fill="both", expand=True, padx=6)
        self.tree.tag_configure("edited", background="#fff2b3")
        self.tree.tag_configure("hidden", foreground="#999")
        self.tree.bind("<Double-1>", self.on_double)
        self.tree.bind("<space>", lambda e: self.toggle_hidden())
        self.tree.bind("<Button-1>", self.on_click, add="+")
        self.set_status("double-click a count to edit; click the Hidden box or press space to hide/show; Save writes to the DB")

    def set_status(self, msg): self.status.config(text=msg)

    def switch_profile(self):
        if self.pending and not messagebox.askyesno("Unsaved changes", "Discard unsaved changes?"):
            self.profile.set(next(l for i, l in self.store.profiles() if i == self.profile_id)); return
        self.pending = {}
        self.profile_id = next(i for i, l in self.store.profiles() if l == self.profile.get())
        self.filters = self.store.filters(self.profile_id)
        self.refresh(reload=True)

    def refresh(self, reload=False):
        if self.profile_id is None: return
        if reload or not self.rows:
            self.rows = self.store.rows(self.profile_id, show_hidden=True)
        cols = ["hidden", "name", "prio"] + self.filters + ["hours"]
        self.tree["columns"] = cols
        for c in cols:
            self.tree.heading(c, text={"hidden": "Hidden", "name": "Target", "prio": "Prio", "hours": "Hours"}.get(c, c))
            self.tree.column(c, width=300 if c == "name" else 60 if c in ("hidden", "prio") else 66, anchor="w" if c == "name" else "center")
        self.tree.delete(*self.tree.get_children())
        q = self.search.get().lower()
        for r in self.rows:
            ch = self.pending.get(r["name"], {})
            hidden = ch.get("hidden", r["hidden"])
            if (hidden and not self.show_hidden.get()) or q not in r["name"].lower(): continue
            cells, hours = [], 0.0
            for f in self.filters:
                d, a, e = r["cells"].get(f, (0, 0, None))
                d = ch.get("counts", {}).get(f, d)
                hours += d * (e or 0) / 3600
                cells.append(f"{d}/{a}" if (f in r["cells"] or d) else "")
            tags = (("edited",) if ch else ()) + (("hidden",) if hidden else ())
            self.tree.insert("", "end", iid=r["name"], tags=tags,
                             values=["☑" if hidden else "☐", r["name"], r["priority"], *cells, f"{hours:.1f}"])
        self.set_status(f"{len(self.tree.get_children())} targets, {len(self.pending)} edited")

    def row(self, name): return next(r for r in self.rows if r["name"] == name)

    def on_click(self, ev):
        if self.tree.identify_region(ev.x, ev.y) == "cell" and self.tree.identify_column(ev.x) == "#1":
            iid = self.tree.identify_row(ev.y)
            self.tree.selection_set(iid); self.toggle_hidden(); return "break"

    def toggle_hidden(self):
        for iid in self.tree.selection():
            r = self.row(iid)
            new = not self.pending.get(iid, {}).get("hidden", r["hidden"])
            self._set(iid, "hidden", new, r["hidden"])
        self.refresh()

    def _set(self, name, key, value, original, filt=None):
        ch = self.pending.setdefault(name, {})
        if filt is None:
            ch[key] = value
            if value == original: ch.pop(key)
        else:
            ch.setdefault("counts", {})[filt] = value
            if value == original: ch["counts"].pop(filt)
            if not ch["counts"]: ch.pop("counts")
        if not ch: self.pending.pop(name)

    def on_double(self, ev):
        iid, col = self.tree.identify_row(ev.y), self.tree.identify_column(ev.x)
        idx = int(col[1:]) - 4  # columns: hidden, name, prio, filters...
        if not iid or not (0 <= idx < len(self.filters)): return
        f = self.filters[idx]
        d, a, _ = self.row(iid)["cells"].get(f, (0, 0, None))
        cur = self.pending.get(iid, {}).get("counts", {}).get(f, d)
        v = simpledialog.askinteger(f"{iid} / {f}", f"Desired exposures (accepted so far: {a})", initialvalue=cur, minvalue=0, parent=self)
        if v is not None:
            self._set(iid, None, v, d, filt=f); self.refresh()

    def discard(self): self.pending = {}; self.refresh()

    def save(self):
        if not self.pending: return
        if not self.allow_nina and st.nina_running():
            messagebox.showerror("NINA is running", "Close NINA before saving (it holds the scheduler DB)."); return
        try:
            log = self.store.apply(self.profile_id, self.pending)
        except Exception as e:
            messagebox.showerror("Save failed, nothing written", str(e)); return
        self.pending = {}
        self.refresh(reload=True)
        self.set_status(f"saved {len(log)} changes (backup in schedulerdb-ui-backups)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DEFAULT_DB); ap.add_argument("--config", default=DEFAULT_CONFIG)
    ap.add_argument("--allow-nina", action="store_true"); ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    App(st.Store(a.db, a.config, a.force), a.allow_nina).mainloop()
