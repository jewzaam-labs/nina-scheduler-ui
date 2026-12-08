"""Scheduler target manager UI. Usage: py app.py [--db PATH] [--config PATH] [--force]"""
import argparse
import os
import tkinter as tk
from tkinter import messagebox, ttk

import store as st

DEFAULT_DB = os.path.expandvars(r"%LocalAppData%\NINA\SchedulerPlugin\schedulerdb.sqlite")
DEFAULT_CONFIG = os.path.expandvars(r"%Dropbox%\Family Room\Astrophotography\Data\database-config.json")
FIXED = {"hidden": "Hidden", "name": "Target", "prio": "Prio", "done": "Done", "hours": "Hours"}
HELP = ("Double-click a number to set how many subs you want. Select a target to see accepted counts below. "
        "Hide: click the Hidden column or press space. Save writes to the DB.")


class App(tk.Tk):
    def __init__(self, store):
        super().__init__()
        self.title("Scheduler targets")
        self.geometry("1300x760")
        self.store = store
        self.pending = {}   # target name -> {"hidden": bool, "counts": {filter: count}}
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

        pw = ttk.PanedWindow(self, orient="vertical"); pw.pack(fill="both", expand=True, padx=6)
        self.tree = ttk.Treeview(pw, show="headings", selectmode="extended")
        pw.add(self.tree, weight=3)
        self.tree.tag_configure("odd", background="#f3f6fa")
        self.tree.tag_configure("edited", background="#fff2b3")
        self.tree.tag_configure("hidden", foreground="#8a8a8a")
        self.tree.bind("<Double-1>", self.on_double)
        self.tree.bind("<space>", lambda e: self.toggle_hidden())
        self.tree.bind("<Button-1>", self.on_click, add="+")
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.show_detail())

        box = ttk.LabelFrame(pw, text="Selected target"); pw.add(box, weight=1)
        self.detail = ttk.Treeview(box, show="headings", height=8, selectmode="browse",
                                   columns=("tpl", "want", "exp", "acc", "left"))
        for c, t, w in (("tpl", "Filter", 140), ("want", "Subs wanted", 100), ("exp", "Exposure (s)", 100),
                        ("acc", "Accepted", 90), ("left", "Still needed", 100)):
            self.detail.heading(c, text=t); self.detail.column(c, width=w, anchor="w" if c == "tpl" else "center")
        self.detail.pack(fill="both", expand=True, padx=4, pady=4)
        self.detail.bind("<Double-1>", self.on_detail_double)
        self.set_status(HELP)

    def set_status(self, msg): self.status.config(text=msg)

    # ---- model helpers ---------------------------------------------------
    def row(self, name): return next(r for r in self.rows if r["name"] == name)

    def cell(self, r, f):
        """(wanted, accepted, exposure s), pending edits applied."""
        d, a, e = r["cells"].get(f, (0, 0, self.exp.get(f)))
        return self.pending.get(r["name"], {}).get("counts", {}).get(f, d), a, e

    def put(self, name, f, count):
        """Stage a new wanted count for one plan."""
        r = self.row(name)
        self.store.plan_target(self.profile_id, name, f)  # fail now, not at Save
        ch = self.pending.setdefault(name, {})
        ch.setdefault("counts", {})[f] = count
        if count == r["cells"].get(f, (0,))[0]: ch["counts"].pop(f)
        if not ch["counts"]: ch.pop("counts")
        if not ch: self.pending.pop(name)

    def totals(self, r):
        want = got = hours = 0.0
        for f in self.filters:
            d, a, e = self.cell(r, f)
            e = e or 0
            want += d * e; got += min(a, d) * e; hours += d * e / 3600
        return hours, (f"{100 * got / want:.0f}%" if want else "")

    # ---- profile / grid --------------------------------------------------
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
        keep = self.tree.selection()
        cols = ["hidden", "name", "prio"] + self.filters + ["done", "hours"]
        self.tree["columns"] = cols
        for c in cols:
            label = FIXED.get(c) or f"{c} {self.exp.get(c, 0):g}s"
            if c == self.sort_key: label += " ▼" if self.sort_rev else " ▲"
            self.tree.heading(c, text=label, command=lambda c=c: self.sort_by(c))
            self.tree.column(c, width={"name": 280}.get(c, 55 if c in ("hidden", "prio") else 72),
                             anchor="w" if c == "name" else "center", stretch=c == "name")
        self.tree.delete(*self.tree.get_children())
        q = self.search.get().lower()
        for r in sorted(self.rows, key=self.sort_value, reverse=self.sort_rev):
            ch = self.pending.get(r["name"], {})
            hidden = ch.get("hidden", r["hidden"])
            if (hidden and not self.show_hidden.get()) or q not in r["name"].lower(): continue
            if self.plans_only.get() and not (r["cells"] or ch.get("counts")): continue
            cells = [str(self.cell(r, f)[0]) if (f in r["cells"] or self.cell(r, f)[0]) else "" for f in self.filters]
            hours, done = self.totals(r)
            tags = (("edited",) if ch else ()) + (("hidden",) if hidden else ()) + (("odd",) if not ch and len(self.tree.get_children()) % 2 else ())
            self.tree.insert("", "end", iid=r["name"], tags=tags,
                             values=["hidden" if hidden else "", r["name"], r["priority"], *cells, done, f"{hours:.1f}"])
        keep = [k for k in keep if self.tree.exists(k)]
        if keep: self.tree.selection_set(keep)
        self.show_detail()
        nh = sum(1 for r in self.rows if self.pending.get(r["name"], {}).get("hidden", r["hidden"]))
        self.set_status(f"{len(self.tree.get_children())} shown, {nh} hidden, {len(self.pending)} edited.  {HELP if not self.pending else ''}")

    def sort_value(self, r):
        k = self.sort_key
        ch = self.pending.get(r["name"], {})
        if k == "name": return r["name"].lower()
        if k == "prio": return r["priority"]
        if k == "hidden": return ch.get("hidden", r["hidden"])
        if k == "hours": return self.totals(r)[0]
        if k == "done": return float(self.totals(r)[1].rstrip("%") or -1)
        return self.cell(r, k)[0]

    def sort_by(self, c):
        self.sort_rev = (not self.sort_rev) if c == self.sort_key else c != "name"
        self.sort_key = c
        self.refresh()

    def on_click(self, ev):
        if self.tree.identify_region(ev.x, ev.y) == "cell" and self.tree.identify_column(ev.x) == "#1":
            iid = self.tree.identify_row(ev.y)
            self.tree.selection_set(iid); self.toggle_hidden(); return "break"

    def toggle_hidden(self):
        for iid in self.tree.selection():
            r = self.row(iid)
            new = not self.pending.get(iid, {}).get("hidden", r["hidden"])
            ch = self.pending.setdefault(iid, {})
            ch["hidden"] = new
            if new == r["hidden"]: ch.pop("hidden")
            if not ch: self.pending.pop(iid)
        self.refresh()

    # ---- in-place editing ------------------------------------------------
    def entry_over(self, widget, iid, column, text, on_commit, on_next=None):
        """Small Entry laid over a Treeview cell. Enter commits (and moves down), Esc cancels."""
        widget.see(iid)
        x, y, w, h = widget.bbox(iid, column)
        e = ttk.Entry(widget, justify="center")
        e.insert(0, text); e.select_range(0, "end"); e.place(x=x, y=y, width=w, height=h); e.focus_set()

        def done(commit, move=False):
            if not e.winfo_exists(): return
            value = e.get().strip(); e.destroy()
            if commit:
                try: on_commit(value)
                except ValueError as err: self.set_status(str(err)); return
            if move and on_next: on_next()
        e.bind("<Return>", lambda ev: done(True, True)); e.bind("<Escape>", lambda ev: done(False))
        e.bind("<FocusOut>", lambda ev: done(True))

    def on_double(self, ev):
        iid, col = self.tree.identify_row(ev.y), self.tree.identify_column(ev.x)
        idx = int(col[1:]) - 4  # columns: hidden, name, prio, filters...
        if iid and 0 <= idx < len(self.filters): self.edit_count(iid, idx)

    def edit_count(self, iid, idx):
        f = self.filters[idx]
        def commit(text):
            if not text.isdigit(): raise ValueError(f"'{text}' is not a whole number (0 or more)")
            self.put(iid, f, int(text)); self.refresh()
        def nxt():
            kids = self.tree.get_children(); i = kids.index(iid) + 1 if iid in kids else len(kids)
            if i < len(kids): self.edit_count(kids[i], idx)
        self.entry_over(self.tree, iid, f"#{idx + 4}", str(self.cell(self.row(iid), f)[0]), commit, nxt)

    # ---- detail panel ----------------------------------------------------
    def show_detail(self):
        self.detail.delete(*self.detail.get_children())
        sel = self.tree.selection()
        if not sel or sel[0] not in {r["name"] for r in self.rows}: return
        r = self.row(sel[0])
        for f in self.filters:
            d, a, e = self.cell(r, f)
            if f not in r["cells"] and not d: continue
            self.detail.insert("", "end", iid=f, values=(f, d, f"{e:g}" if e else "", a, max(d - a, 0)))

    def on_detail_double(self, ev):
        sel, iid, col = self.tree.selection(), self.detail.identify_row(ev.y), self.detail.identify_column(ev.x)
        if not sel or not iid or col != "#2": return
        name = sel[0]
        def commit(text):
            if not text.isdigit(): raise ValueError(f"'{text}' is not a whole number (0 or more)")
            self.put(name, iid, int(text)); self.refresh()
        self.entry_over(self.detail, iid, col, str(self.cell(self.row(name), iid)[0]), commit)

    # ---- save ------------------------------------------------------------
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
