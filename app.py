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
        self.exp, self.sort_key, self.sort_rev = {}, "name", False

        bar = ttk.Frame(self); bar.pack(fill="x", padx=6, pady=6)
        self.profile = ttk.Combobox(bar, state="readonly", width=40, values=[l for _, l in store.profiles()])
        self.profile.pack(side="left"); self.profile.bind("<<ComboboxSelected>>", lambda e: self.switch_profile())
        self.plans_only = tk.BooleanVar()
        ttk.Checkbutton(bar, text="with plans only", variable=self.plans_only, command=self.refresh).pack(side="left", padx=8)
        self.show_hidden = tk.BooleanVar()
        ttk.Checkbutton(bar, text="show hidden", variable=self.show_hidden, command=self.refresh).pack(side="left", padx=8)
        self.search = tk.StringVar(); self.search.trace_add("write", lambda *a: self.refresh())
        ttk.Entry(bar, textvariable=self.search, width=24).pack(side="left"); ttk.Label(bar, text="filter").pack(side="left", padx=4)
        ttk.Button(bar, text="Save", command=self.save).pack(side="right")
        ttk.Button(bar, text="Discard", command=self.discard).pack(side="right", padx=4)
        self.status = ttk.Label(self, anchor="w"); self.status.pack(side="bottom", fill="x", padx=6)

        self.tree = ttk.Treeview(self, show="headings", selectmode="extended")
        self.tree.pack(fill="both", expand=True, padx=6)
        self.tree.tag_configure("odd", background="#f3f6fa")
        self.tree.tag_configure("edited", background="#fff2b3")
        self.tree.tag_configure("hidden", foreground="#8a8a8a")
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
        self.exp = self.store.exposures(self.profile_id)
        self.refresh(reload=True)

    def refresh(self, reload=False):
        if self.profile_id is None: return
        if reload or not self.rows:
            self.rows = self.store.rows(self.profile_id, show_hidden=True)
        cols = ["hidden", "name", "prio"] + self.filters + ["hours"]
        self.tree["columns"] = cols
        for c in cols:
            label = {"hidden": "Hidden", "name": "Target", "prio": "Prio", "hours": "Hours"}.get(c) or f"{c} {self.exp.get(c, 0):g}s"
            if c == self.sort_key: label += " ▼" if self.sort_rev else " ▲"
            self.tree.heading(c, text=label, command=lambda c=c: self.sort_by(c))
            self.tree.column(c, width=300 if c == "name" else 60 if c in ("hidden", "prio") else 66, anchor="w" if c == "name" else "center")
        self.tree.delete(*self.tree.get_children())
        q = self.search.get().lower()
        for r in sorted(self.rows, key=self.sort_value, reverse=self.sort_rev):
            ch = self.pending.get(r["name"], {})
            hidden = ch.get("hidden", r["hidden"])
            if (hidden and not self.show_hidden.get()) or q not in r["name"].lower(): continue
            if self.plans_only.get() and not (r["cells"] or ch.get("counts")): continue
            cells, hours = [], 0.0
            for f in self.filters:
                d, a, e = r["cells"].get(f, (0, 0, None))
                d = ch.get("counts", {}).get(f, d)
                hours += d * (e or 0) / 3600
                cells.append(f"{d}/{a}" if (f in r["cells"] or d) else "–")
            tags = (("edited",) if ch else ()) + (("hidden",) if hidden else ()) + (("odd",) if not ch and len(self.tree.get_children()) % 2 else ())
            self.tree.insert("", "end", iid=r["name"], tags=tags,
                             values=["hidden" if hidden else "", r["name"], r["priority"], *cells, f"{hours:.1f}"])
        nh = sum(1 for r in self.rows if self.pending.get(r["name"], {}).get("hidden", r["hidden"]))
        self.set_status(f"{len(self.tree.get_children())} shown, {nh} hidden, {len(self.pending)} edited")

    def sort_value(self, r):
        k = self.sort_key
        ch = self.pending.get(r["name"], {})
        if k == "name": return r["name"].lower()
        if k == "prio": return r["priority"]
        if k == "hidden": return ch.get("hidden", r["hidden"])
        counts = {f: ch.get("counts", {}).get(f, r["cells"].get(f, (0,))[0]) for f in self.filters}
        if k == "hours": return sum(counts[f] * (self.exp.get(f) or 0) for f in self.filters)
        return counts[k]

    def sort_by(self, c):
        self.sort_rev = (not self.sort_rev) if c == self.sort_key else c != "name"
        self.sort_key = c
        self.refresh()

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
        if iid and 0 <= idx < len(self.filters): self.edit_cell(iid, idx)

    def edit_cell(self, iid, idx):
        """In-place editor; Enter commits and moves down to the next row, Esc cancels."""
        f = self.filters[idx]
        d = self.row(iid)["cells"].get(f, (0, 0, None))[0]
        cur = self.pending.get(iid, {}).get("counts", {}).get(f, d)
        self.tree.see(iid)
        x, y, w, h = self.tree.bbox(iid, f"#{idx + 4}")
        e = ttk.Entry(self.tree, justify="center")
        e.insert(0, str(cur)); e.select_range(0, "end"); e.place(x=x, y=y, width=w, height=h); e.focus_set()

        def done(commit, move=False):
            text = e.get().strip()
            e.destroy()
            if commit:
                try:
                    self.set_count(iid, f, text)
                except ValueError as err:
                    self.set_status(str(err)); return
            if move:
                kids = self.tree.get_children()
                nxt = kids.index(iid) + 1 if iid in kids else len(kids)
                if nxt < len(kids): self.edit_cell(kids[nxt], idx)
        e.bind("<Return>", lambda ev: done(True, True)); e.bind("<Escape>", lambda ev: done(False))
        e.bind("<FocusOut>", lambda ev: done(True) if e.winfo_exists() else None)

    def set_count(self, name, filt, text):
        if not text.isdigit(): raise ValueError(f"'{text}' is not a whole number >= 0")
        self.store.plan_target(self.profile_id, name, filt)  # fail now, not at Save
        original = self.row(name)["cells"].get(filt, (0, 0, None))[0]
        self._set(name, None, int(text), original, filt=filt)
        self.refresh()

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
    try:
        store = st.Store(a.db, a.config, a.force)
    except (OSError, RuntimeError) as e:
        tk.Tk().withdraw(); messagebox.showerror("Cannot open scheduler DB", str(e)); raise SystemExit(1)
    App(store, a.allow_nina).mainloop()
