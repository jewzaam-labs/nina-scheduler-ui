"""Scheduler target manager UI. Usage: py app.py [--db PATH] [--config PATH] [--force]"""
import argparse
import os
import re
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

import store as st

DEFAULT_DB = os.path.expandvars(r"%LocalAppData%\NINA\SchedulerPlugin\schedulerdb.sqlite")
DEFAULT_CONFIG = os.path.expandvars(r"%Dropbox%\Family Room\Astrophotography\Data\database-config.json")


class App(tk.Tk):
    def __init__(self, store):
        super().__init__()
        self.title("Scheduler targets")
        self.geometry("1200x650")
        self.store = store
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
        ttk.Button(bar, text="Add short-sub column\u2026", command=self.add_hdr).pack(side="right", padx=12)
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
        self.set_status("double-click a count to edit (30 = 30 subs, 30@5 = 30 subs at 5 s); click the Hidden column or press space to hide/show; Save writes to the DB")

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
            self.tree.column(c, width=300 if c == "name" else 60 if c in ("hidden", "prio") else 82, anchor="w" if c == "name" else "center")
        self.tree.delete(*self.tree.get_children())
        q = self.search.get().lower()
        for r in sorted(self.rows, key=self.sort_value, reverse=self.sort_rev):
            ch = self.pending.get(r["name"], {})
            hidden = ch.get("hidden", r["hidden"])
            if (hidden and not self.show_hidden.get()) or q not in r["name"].lower(): continue
            if self.plans_only.get() and not (r["cells"] or ch.get("counts")): continue
            cells, hours = [], 0.0
            for f in self.filters:
                d, a, e, ovr = self.cell(r, f)
                hours += d * (e or 0) / 3600
                cells.append((f"{d}/{a}" + (f" @{ovr:g}s" if ovr > 0 else "")) if (f in r["cells"] or d) else "\u2013")
            tags = (("edited",) if ch else ()) + (("hidden",) if hidden else ()) + (("odd",) if not ch and len(self.tree.get_children()) % 2 else ())
            self.tree.insert("", "end", iid=r["name"], tags=tags,
                             values=["hidden" if hidden else "", r["name"], r["priority"], *cells, f"{hours:.1f}"])
        nh = sum(1 for r in self.rows if self.pending.get(r["name"], {}).get("hidden", r["hidden"]))
        self.set_status(f"{len(self.tree.get_children())} shown, {nh} hidden, {len(self.pending)} edited")

    def cell(self, r, f):
        """(count, accepted, effective exposure s, plan exposure override or -1), pending edits applied."""
        d, a, e, ovr = r["cells"].get(f, (0, 0, self.exp.get(f), -1))
        p = self.pending.get(r["name"], {}).get("counts", {}).get(f)
        if p:
            d, ovr = p
            e = ovr if ovr > 0 else self.exp.get(f)
        return d, a, e, ovr

    def sort_value(self, r):
        k = self.sort_key
        ch = self.pending.get(r["name"], {})
        if k == "name": return r["name"].lower()
        if k == "prio": return r["priority"]
        if k == "hidden": return ch.get("hidden", r["hidden"])
        if k == "hours": return sum(self.cell(r, f)[0] * (self.cell(r, f)[2] or 0) for f in self.filters)
        return self.cell(r, k)[0]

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
            if tuple(value) == tuple(original): ch["counts"].pop(filt)
            if not ch["counts"]: ch.pop("counts")
        if not ch: self.pending.pop(name)

    def on_double(self, ev):
        iid, col = self.tree.identify_row(ev.y), self.tree.identify_column(ev.x)
        idx = int(col[1:]) - 4  # columns: hidden, name, prio, filters...
        if iid and 0 <= idx < len(self.filters): self.edit_cell(iid, idx)

    def edit_cell(self, iid, idx):
        """In-place editor; Enter commits and moves down to the next row, Esc cancels."""
        f = self.filters[idx]
        d, _, _, ovr = self.cell(self.row(iid), f)
        cur = f"{d}@{ovr:g}" if ovr > 0 else str(d)
        self.tree.see(iid)
        x, y, w, h = self.tree.bbox(iid, f"#{idx + 4}")
        e = ttk.Entry(self.tree, justify="center")
        e.insert(0, cur); e.select_range(0, "end"); e.place(x=x, y=y, width=w, height=h); e.focus_set()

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
        """'30' = 30 subs (keeps any per-target exposure), '30@5' = 30 subs at 5 s, '30@' = back to the template default."""
        m = re.fullmatch(r"(\d+)\s*(?:@\s*(\d*\.?\d*)\s*s?)?", text.strip())
        if not m: raise ValueError(f"'{text}': use 30 or 30@5 (subs, optionally at 5 seconds)")
        self.store.plan_target(self.profile_id, name, filt)  # fail now, not at Save
        r = self.row(name)
        _, _, _, cur_ovr = self.cell(r, filt)
        ovr = cur_ovr if m.group(2) is None else (float(m.group(2)) if m.group(2) not in ("", ".") and float(m.group(2)) > 0 else -1)
        o = r["cells"].get(filt, (0, 0, None, -1))
        self._set(name, None, (int(m.group(1)), ovr), (o[0], o[3]), filt=filt)
        self.refresh()

    def add_hdr(self):
        """Dialog: create a second exposure template for a filter (e.g. 'L HDR', 5 s) so targets can get short subs."""
        if self.profile_id is None: return
        bases = self.store.base_templates(self.profile_id)
        dlg = tk.Toplevel(self); dlg.title("Add short-sub column"); dlg.transient(self); dlg.resizable(False, False)
        base, name, secs = tk.StringVar(value=bases[0] if bases else ""), tk.StringVar(), tk.StringVar(value="5")
        def sync(*_): name.set(f"{base.get()} HDR")
        sync()
        pad = {"padx": 8, "pady": 4}
        ttk.Label(dlg, text="Copy settings from filter").grid(row=0, column=0, sticky="w", **pad)
        cb = ttk.Combobox(dlg, textvariable=base, values=bases, state="readonly", width=14); cb.grid(row=0, column=1, **pad); cb.bind("<<ComboboxSelected>>", sync)
        ttk.Label(dlg, text="Column name").grid(row=1, column=0, sticky="w", **pad); ttk.Entry(dlg, textvariable=name, width=16).grid(row=1, column=1, **pad)
        ttk.Label(dlg, text="Default exposure (s)").grid(row=2, column=0, sticky="w", **pad); ttk.Entry(dlg, textvariable=secs, width=16).grid(row=2, column=1, **pad)
        ttk.Label(dlg, text="Same filter, shorter subs. Each target can still override\nthe length per cell (e.g. 30@3). Gain, offset, moon avoidance\netc. are copied from the base filter.", foreground="#555").grid(row=3, column=0, columnspan=2, **pad)
        def ok():
            try:
                self.store.add_template(self.profile_id, base.get(), name.get(), float(secs.get()))
            except (ValueError, OSError) as e:
                messagebox.showerror("Cannot add column", str(e), parent=dlg); return
            dlg.destroy()
            self.filters = self.store.filters(self.profile_id); self.exp = self.store.exposures(self.profile_id)
            self.refresh(reload=True); self.set_status(f"added column '{name.get()}'")
        bf = ttk.Frame(dlg); bf.grid(row=4, column=0, columnspan=2, pady=8)
        ttk.Button(bf, text="Add", command=ok).pack(side="left", padx=6); ttk.Button(bf, text="Cancel", command=dlg.destroy).pack(side="left")
        self.dlg = dlg; dlg.grab_set()

    def discard(self): self.pending = {}; self.refresh()

    def save(self):
        if not self.pending: return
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
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    try:
        store = st.Store(a.db, a.config, a.force)
    except (OSError, RuntimeError) as e:
        tk.Tk().withdraw(); messagebox.showerror("Cannot open scheduler DB", str(e)); raise SystemExit(1)
    App(store).mainloop()
