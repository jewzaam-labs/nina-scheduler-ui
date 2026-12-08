"""Scheduler target manager UI. Usage: py app.py [--db PATH] [--config PATH] [--force]"""
import argparse
import json
import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import appconfig
import nina_targets as nt
from nina_targets import split_panel
import store as st

COLS = {"active": ("Active", 60), "name": ("Target", 340), "prio": ("Prio", 55), "done": ("Progress", 85),
        "hours": ("Hours desired", 105), "left": ("Hours remaining", 120)}
HELP = "Space toggles Active for the selected target. Tab or Enter enters the Desired boxes (Tab / Shift-Tab to move, Enter or Esc back to the list)."
DEFAULT_STATE = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "nina-scheduler-ui", "state.json")
GREEN, GREY = "#1a7f37", "#8a8a8a"
RIGHT = ("done", "hours", "left")  # numeric columns are right-justified so % signs and decimals line up
CHECKED, UNCHECKED = "☑", "☐"


class App(tk.Tk):
    def __init__(self, store, state_path=DEFAULT_STATE, nina_dir=None, cfg=None, force=False):
        super().__init__()
        self.title("Scheduler targets")
        self.store, self.state_path, self.cfg, self.force = store, state_path, cfg or store.settings, force
        self.nina_dir = nina_dir or (self.cfg["nina_profiles_dir"] if self.cfg else appconfig.DEFAULTS["nina_profiles_dir"])
        try:
            with open(state_path, encoding="utf-8") as f: saved = json.load(f)
        except (OSError, ValueError): saved = {}
        self.geometry(saved.get("geometry", "1100x800"))
        self.pending = {}   # target name -> {"hidden": bool (= inactive), "counts": {filter: count}}
        self.rows, self.filters, self.profile_id = [], [], None
        self.exp = {}
        self.sort_key = saved.get("sort_key") if saved.get("sort_key") in COLS else "name"
        self.sort_rev = bool(saved.get("sort_rev", False))
        self.form_key, self.fw, self.busy = None, {}, False

        bar = ttk.Frame(self); bar.pack(fill="x", padx=6, pady=6)
        self.profile = ttk.Combobox(bar, state="readonly", width=40, values=[l for _, l in store.profiles()])
        self.profile.pack(side="left"); self.profile.bind("<<ComboboxSelected>>", lambda e: self.switch_profile())
        ttk.Button(bar, text="Reload", command=self.reload).pack(side="left", padx=(8, 0))
        self.bind("<F5>", lambda e: self.reload())
        ttk.Button(bar, text="Sync from NINA…", command=self.sync_nina).pack(side="left", padx=(8, 0))
        ttk.Button(bar, text="Settings…", command=self.settings_dialog).pack(side="left", padx=(8, 0))
        self.plans_only = tk.BooleanVar(value=saved.get("plans_only", False))
        ttk.Checkbutton(bar, text="with plans only", variable=self.plans_only, command=self.refresh).pack(side="left", padx=8)
        self.show_inactive = tk.BooleanVar(value=saved.get("show_inactive", False))
        ttk.Checkbutton(bar, text="show inactive", variable=self.show_inactive, command=self.refresh).pack(side="left", padx=8)
        self.search = tk.StringVar(); self.search.trace_add("write", lambda *a: self.refresh())
        ttk.Entry(bar, textvariable=self.search, width=24).pack(side="left"); ttk.Label(bar, text="filter").pack(side="left", padx=4)
        self.save_btn = ttk.Button(bar, text="Save", command=self.save); self.save_btn.pack(side="right")
        self.discard_btn = ttk.Button(bar, text="Discard", command=self.discard); self.discard_btn.pack(side="right", padx=4)
        self.legend = tk.Label(bar, text="", width=16); self.legend.pack(side="right", padx=8)
        self.status = ttk.Label(self, anchor="w"); self.status.pack(side="bottom", fill="x", padx=6)

        pw = ttk.PanedWindow(self, orient="vertical"); pw.pack(fill="both", expand=True, padx=6)
        self.tree = ttk.Treeview(pw, show="headings", selectmode="extended")
        pw.add(self.tree, weight=2)
        self.tree.tag_configure("odd", background="#f3f6fa")
        self.tree.tag_configure("complete", foreground=GREEN)
        self.tree.tag_configure("inactive", foreground=GREY)
        self.tree.tag_configure("edited", background="#fff2b3")
        self.tree.bind("<space>", lambda e: (self.toggle_active(), "break")[1])
        self.tree.bind("<Button-1>", self.on_click, add="+")
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.show_detail())
        self.tree.bind("<Tab>", lambda e: (self.focus_form(0), "break")[1])   # Tab or Enter from the list enters the first Desired box
        self.tree.bind("<Return>", lambda e: self.focus_form(0))
        self.tree.bind("<ButtonRelease-1>", lambda e: self.tree.focus_set())   # clicking a target keeps the cursor in the list
        self.protocol("WM_DELETE_WINDOW", self.close)

        self.box = ttk.LabelFrame(pw, text="Selected target"); pw.add(self.box, weight=3)
        self.form = tk.Frame(self.box); self.form.pack(fill="x", padx=8, pady=6, anchor="n")
        self.set_status(HELP); self.sync_buttons()
        pid = next((l for i, l in store.profiles() if i == saved.get("profile")), None)
        if pid: self.profile.set(pid); self.switch_profile()
        self.saved_profile = saved.get("profile")

    def set_status(self, msg): self.status.config(text=msg)

    def sync_buttons(self):
        n = len(self.pending)
        for b in (self.save_btn, self.discard_btn): b.state(["!disabled"] if n else ["disabled"])
        self.legend.config(text="Unsaved changes" if n else "", bg="#fff2b3" if n else self.cget("bg"))

    # ---- model helpers ---------------------------------------------------
    def row(self, name): return next(r for r in self.rows if r["name"] == name)

    def cell(self, r, f):
        """(desired, accepted, exposure s), pending edits applied."""
        d, a, e = r["cells"].get(f, (0, 0, self.exp.get(f)))
        return self.pending.get(r["name"], {}).get("counts", {}).get(f, d), a, e

    def put(self, name, f, count):
        """Stage a new desired count for one plan."""
        r = self.row(name)
        self.store.plan_target(self.profile_id, name, f)  # fail now, not at Save
        ch = self.pending.setdefault(name, {})
        ch.setdefault("counts", {})[f] = count
        if count == r["cells"].get(f, (0,))[0]: ch["counts"].pop(f)
        if not ch["counts"]: ch.pop("counts")
        if not ch: self.pending.pop(name)

    def totals(self, r):
        t = {"want": 0, "secs": 0.0, "got": 0.0}
        for f in self.filters:
            d, a, e = self.cell(r, f)
            e = e or 0
            t["want"] += d; t["secs"] += d * e; t["got"] += min(a, d) * e
        t["hours"], t["left"] = t["secs"] / 3600, (t["secs"] - t["got"]) / 3600
        t["complete"] = t["secs"] > 0 and t["got"] >= t["secs"]
        t["pct"] = 100 * t["got"] / t["secs"] if t["secs"] else None
        t["done"] = "n/a" if t["pct"] is None else "✓ 100%" if t["complete"] else f"{t['pct']:.0f}%"
        return t

    def reload(self):
        """Re-read targets, plans and templates from the scheduler database."""
        if self.profile_id is None: return
        if self.pending and not messagebox.askyesno("Unsaved changes", "Reloading discards unsaved changes. Continue?"): return
        self.pending = {}; self.form_key = None
        self.filters = self.store.filters(self.profile_id); self.exp = self.store.exposures(self.profile_id)
        self.refresh(reload=True)
        self.set_status("reloaded from the database")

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
        cols = list(COLS)
        self.tree["columns"] = cols
        for c in cols:
            label = COLS[c][0] + ((" ▼" if self.sort_rev else " ▲") if c == self.sort_key else "")
            anchor = "w" if c == "name" else "e" if c in RIGHT else "center"
            self.tree.heading(c, text=label, command=lambda c=c: self.sort_by(c), anchor=anchor)
            self.tree.column(c, width=COLS[c][1], anchor=anchor, stretch=c == "name")
        self.tree.delete(*self.tree.get_children())
        q = self.search.get().lower()
        for r in sorted(self.rows, key=self.sort_value, reverse=self.sort_rev):
            ch = self.pending.get(r["name"], {})
            inactive = ch.get("hidden", r["hidden"])
            if (inactive and not self.show_inactive.get() and "hidden" not in ch) or q not in r["name"].lower(): continue  # a just-deactivated row stays until saved, so Space can undo it
            if self.plans_only.get() and not (r["cells"] or ch.get("counts")): continue
            t = self.totals(r)
            tags = (("edited",) if ch else ()) + (("inactive",) if inactive else ()) + (("complete",) if t["complete"] else ()) \
                + (("odd",) if not ch and len(self.tree.get_children()) % 2 else ())
            self.tree.insert("", "end", iid=r["name"], tags=tags, values=[
                UNCHECKED if inactive else CHECKED, r["name"], r["priority"], t["done"],
                f"{t['hours']:.1f}" if t["want"] else "", f"{t['left']:.1f}" if t["want"] else ""])
        keep = [k for k in keep if self.tree.exists(k)]
        if keep: self.tree.selection_set(keep)
        self.show_detail()
        self.sync_buttons()
        ni = sum(1 for r in self.rows if self.pending.get(r["name"], {}).get("hidden", r["hidden"]))
        self.set_status(f"{len(self.tree.get_children())} shown, {ni} inactive.  {HELP}")

    def sort_value(self, r):
        k = self.sort_key
        if k == "name": return r["name"].lower()
        if k == "prio": return r["priority"]
        if k == "active": return not self.pending.get(r["name"], {}).get("hidden", r["hidden"])
        t = self.totals(r)
        if k == "done": return -1 if t["pct"] is None else t["pct"]
        return t[k]

    def sort_by(self, c):
        self.sort_rev = (not self.sort_rev) if c == self.sort_key else c != "name"
        self.sort_key = c
        self.refresh()

    def on_click(self, ev):
        if self.tree.identify_region(ev.x, ev.y) == "cell" and self.tree.identify_column(ev.x) == "#1":
            iid = self.tree.identify_row(ev.y)
            self.tree.selection_set(iid); self.toggle_active(); return "break"

    def toggle_active(self):
        for iid in self.tree.selection():
            r = self.row(iid)
            new = not self.pending.get(iid, {}).get("hidden", r["hidden"])  # flips inactive
            ch = self.pending.setdefault(iid, {})
            ch["hidden"] = new
            if new == r["hidden"]: ch.pop("hidden")
            if not ch: self.pending.pop(iid)
        self.refresh()

    # ---- detail form -----------------------------------------------------
    def shown_filters(self, r):
        """Filters offered for this target: those with a plan, or where a plan could be created."""
        out = []
        for f in self.filters:
            if f not in r["cells"] and not self.cell(r, f)[0]:
                try: self.store.plan_target(self.profile_id, r["name"], f)
                except ValueError: continue
            out.append(f)
        return out

    def show_detail(self):
        sel = self.tree.selection()
        if not sel or sel[0] not in {r["name"] for r in self.rows}:
            self.box.config(text="Selected target (select one above)")
            for w in self.form.winfo_children(): w.destroy()
            self.form_key, self.fw = None, {}
            return
        r = self.row(sel[0])
        self.box.config(text=f"Selected target: {r['name']}")
        fl = self.shown_filters(r)
        key = (r["name"], tuple(fl))
        if key != self.form_key:  # rebuild only when the target changes, so typing is not interrupted
            self.build_form(r, fl); self.form_key = key
        self.update_form(r)

    def build_form(self, r, fl):
        for w in self.form.winfo_children(): w.destroy()
        self.fw = {}
        f = self.form
        def lab(text, row, col, span=1, anchor="e", **kw):
            w = tk.Label(f, text=text, anchor=anchor, **kw); w.grid(row=row, column=col, columnspan=span, sticky="nsew", padx=4, pady=1); return w
        for c, w in enumerate((50, 70, 80, 90, 90, 90, 90)): f.columnconfigure(c, minsize=w)
        lab("", 0, 0, 3); lab("Images", 0, 3, 2, anchor="center", relief="groove"); lab("Hours", 0, 5, 2, anchor="center", relief="groove")
        bold = ("Segoe UI", 9, "bold")
        lab("Filter", 1, 0, 2, anchor="w", font=bold)
        for c, t in ((2, "Progress"), (3, "Desired"), (4, "Remaining"), (5, "Desired"), (6, "Remaining")): lab(t, 1, c, font=bold)
        for i, fn in enumerate(fl):
            row = i + 2
            w = {"name": lab("", row, 0, anchor="w"), "exp": lab("", row, 1), "prog": lab("", row, 2)}
            var = tk.StringVar()
            en = ttk.Entry(f, width=8, justify="right", textvariable=var)  # the only white boxes are editable
            en.grid(row=row, column=3, padx=4, pady=1, sticky="ew")
            w.update(var=var, spin=en, irem=lab("", row, 4), hdes=lab("", row, 5), hrem=lab("", row, 6))
            var.trace_add("write", lambda *a, fn=fn, var=var: self.on_type(fn, var))
            en.bind("<FocusIn>", lambda e, en=en: en.after(1, lambda: en.select_range(0, "end")))
            en.bind("<FocusOut>", lambda e, fn=fn: self.update_form(self.row(self.form_key[0]), reset=fn))
            # Tab / Shift-Tab walk the Desired boxes; Enter and Escape return to the list (Escape never undoes anything)
            en.bind("<Tab>", lambda e, i=i: self.focus_form(i + 1)); en.bind("<Shift-Tab>", lambda e, i=i: self.focus_form(i - 1))
            en.bind("<ISO_Left_Tab>", lambda e, i=i: self.focus_form(i - 1))
            en.bind("<Return>", lambda e: self.focus_form(-1)); en.bind("<Escape>", lambda e: self.focus_form(-1))
            self.fw[fn] = w
        tk.Label(f, text="Type in the white boxes to set the desired images.", fg=GREY).grid(
            row=len(fl) + 2, column=0, columnspan=7, sticky="w", pady=(8, 0))

    def update_form(self, r, reset=None):
        self.busy = True
        try:
            for fn, w in self.fw.items():
                d, a, e = self.cell(r, fn)
                e = e or 0
                rem = max(d - a, 0)
                complete = d > 0 and a >= d
                fg = GREEN if complete else "#000"
                w["name"].config(text=fn, fg=fg); w["exp"].config(text=f"({e:g} s)", fg=fg)
                w["prog"].config(text="n/a" if not d else "✓ 100%" if complete else f"{100 * a / d:.0f}%", fg=fg)
                w["irem"].config(text=rem, fg=fg); w["hdes"].config(text=f"{d * e / 3600:.1f}", fg=fg); w["hrem"].config(text=f"{rem * e / 3600:.1f}", fg=fg)
                if reset == fn or not w["spin"].focus_get() == w["spin"]: w["var"].set(str(d))
        finally:
            self.busy = False

    def on_type(self, fn, var):
        if self.busy or self.form_key is None: return
        text = var.get().strip()
        if not text.isdigit(): return  # blank/invalid while typing; restored on focus-out
        name = self.form_key[0]
        try: self.put(name, fn, int(text))
        except ValueError as err: self.set_status(str(err)); return
        self.refresh()

    def focus_form(self, i):
        """Focus Desired box i (text selected); anything out of range returns the cursor to the target list."""
        spins = [w["spin"] for w in self.fw.values()]
        (spins[i] if 0 <= i < len(spins) else self.tree).focus_set()
        return "break"

    def close(self):
        if self.pending and not messagebox.askyesno("Unsaved changes", "Close and discard unsaved changes?"): return
        try:
            os.makedirs(os.path.dirname(self.state_path), exist_ok=True)
            with open(self.state_path, "w", encoding="utf-8") as f:
                json.dump({"sort_key": self.sort_key, "sort_rev": self.sort_rev, "geometry": self.geometry(),
                           "profile": self.profile_id or self.saved_profile, "plans_only": self.plans_only.get(),
                           "show_inactive": self.show_inactive.get()}, f)
        except OSError: pass  # state is a convenience; never block closing
        self.destroy()

    # ---- NINA sync -------------------------------------------------------
    def sync_nina(self):
        """Compare NINA's saved targets for this profile with the scheduler and apply what you tick."""
        if self.profile_id is None:
            messagebox.showinfo("Sync from NINA", "Pick a profile first."); return
        if self.pending:
            messagebox.showinfo("Sync from NINA", "Save or discard your changes first."); return
        prof = nt.discover(self.nina_dir).get(self.profile_id)
        over = self.cfg.profile(self.profile_id).get("targets_folder") if self.cfg else None
        if over:   # a targets folder set in the config wins over the one in the NINA profile
            prof = {"name": (prof or {}).get("name") or self.store.label(self.profile_id), **nt.load_folder(over)}
        if prof is None or not prof["folder"] or not os.path.isdir(prof["folder"]):
            why = "No NINA profile file for this profile was found" if prof is None else f"The targets folder does not exist: {prof['folder']}"
            if not messagebox.askyesno("Sync from NINA", f"{why}. Pick the saved-targets folder yourself?"): return
            folder = filedialog.askdirectory(title="NINA saved targets folder (the Targets folder)", mustexist=True)
            if not folder: return
            prof = {"name": os.path.basename(os.path.dirname(folder)) or "chosen folder", **nt.load_folder(folder)}
        plan = self.store.sync_plan(self.profile_id, prof["targets"])

        dlg = tk.Toplevel(self); dlg.title("Sync from NINA"); dlg.transient(self); dlg.geometry("900x520")
        head = f"NINA profile '{prof['name']}': {len(prof['targets'])} saved targets in {prof['folder']}"
        if prof["errors"]: head += f"   ({len(prof['errors'])} unreadable: {prof['errors'][0]})"
        ttk.Label(dlg, text=head, wraplength=870, justify="left").pack(anchor="w", padx=8, pady=(8, 4))
        tv = ttk.Treeview(dlg, show="headings", columns=("pick", "action", "target", "detail"), selectmode="browse")
        for c, t, w in (("pick", "Apply", 55), ("action", "Change", 120), ("target", "Target", 300), ("detail", "Details", 400)):
            tv.heading(c, text=t); tv.column(c, width=w, anchor="center" if c == "pick" else "w", stretch=c == "detail")
        tv.pack(fill="both", expand=True, padx=8)
        picks, items = {}, {}
        def add(kind, action, name, detail, on=True, ok=True):
            iid = tv.insert("", "end", values=(CHECKED if (on and ok) else UNCHECKED if ok else "—", action, name, detail))
            picks[iid] = on and ok; items[iid] = (kind, name, ok)
        for t in plan["new"]:
            add("new", "New target", t["name"], f"creates project '{split_panel(t['name'])[0]}'")
        for t in plan["changed"]:
            o = t["old"]
            add("changed", "Coordinates changed", t["name"], f"RA {o[0]:.5f} → {t['ra']:.5f}, Dec {o[1]:.5f} → {t['dec']:.5f}, rotation {o[2]:g} → {t['rotation']:g}")
        for n in plan["gone"]:
            add("gone", "Not in NINA", n, "active in the scheduler; tick to make it inactive", on=False)
        if not items: ttk.Label(dlg, text="Everything matches: nothing to sync.").pack(pady=6)
        def click(ev):
            iid = tv.identify_row(ev.y)
            if iid and tv.identify_column(ev.x) == "#1" and items[iid][2]:
                picks[iid] = not picks[iid]; tv.set(iid, "pick", CHECKED if picks[iid] else UNCHECKED)
        tv.bind("<Button-1>", click, add="+")

        foot = ttk.Frame(dlg); foot.pack(fill="x", padx=8, pady=8)
        miss = self.store.missing_guids()
        guid_btn = ttk.Button(foot, text=f"Fill {sum(miss.values())} missing guids", state="normal" if miss else "disabled")
        guid_btn.pack(side="left")
        def fill():
            if not messagebox.askyesno("Fill missing guids", f"{sum(self.store.missing_guids().values())} rows have no guid. A backup is made first. Continue?", parent=dlg): return
            try: n = self.store.backfill_guids()
            except Exception as e: messagebox.showerror("Failed, nothing written", str(e), parent=dlg); return
            guid_btn.config(text=f"Filled {n} guids", state="disabled")
        guid_btn.config(command=fill)
        def apply():
            sel = lambda k: [(items[i][1], i) for i in items if items[i][0] == k and picks[i]]
            names = {k: {n for n, _ in sel(k)} for k in ("new", "changed", "gone")}
            try:
                log = self.store.apply_sync(self.profile_id, create=[t for t in plan["new"] if t["name"] in names["new"]],
                                            update=[t for t in plan["changed"] if t["name"] in names["changed"]], deactivate=sorted(names["gone"]))
            except Exception as e:
                messagebox.showerror("Sync failed, nothing written", str(e), parent=dlg); return
            dlg.destroy(); self.form_key = None; self.refresh(reload=True)
            self.set_status(f"synced: {len(names['new'])} new, {len(names['changed'])} moved, {len(names['gone'])} made inactive (backup in schedulerdb-ui-backups)")
        ttk.Button(foot, text="Close", command=dlg.destroy).pack(side="right")
        ttk.Button(foot, text="Apply ticked changes", command=apply).pack(side="right", padx=6)
        self.sync_dlg, self.sync_items, self.sync_picks, self.sync_tv = dlg, items, picks, tv

    # ---- settings ----------------------------------------------------------
    def settings_dialog(self):
        """Where things are and which profiles are on. Disabled profiles are hidden and never synced."""
        if self.cfg is None: messagebox.showinfo("Settings", "No config file is in use."); return
        if self.pending: messagebox.showinfo("Settings", "Save or discard your changes first."); return
        cfg, dlg = self.cfg, tk.Toplevel(self)
        dlg.title("Settings"); dlg.transient(self); dlg.geometry("900x560")
        sv = {k: tk.StringVar(value=str(cfg[k])) for k in ("scheduler_db", "nina_profiles_dir", "database_config", "backup_dir", "backups_to_keep")}
        states = {s: tk.BooleanVar(value=s in cfg["states_shown"]) for s in appconfig.STATE_NAMES}
        frm = ttk.Frame(dlg); frm.pack(fill="x", padx=10, pady=8)
        frm.columnconfigure(1, weight=1)
        def path_row(r, label, key, kind, hint=""):
            ttk.Label(frm, text=label).grid(row=r, column=0, sticky="w", pady=3)
            ttk.Entry(frm, textvariable=sv[key]).grid(row=r, column=1, sticky="ew", padx=6)
            pick = (lambda: filedialog.askopenfilename(parent=dlg, initialfile=sv[key].get())) if kind == "file" else (lambda: filedialog.askdirectory(parent=dlg, initialdir=sv[key].get() or None))
            ttk.Button(frm, text="Browse…", command=lambda: sv[key].set(pick() or sv[key].get())).grid(row=r, column=2)
            if hint: ttk.Label(frm, text=hint, foreground=GREY).grid(row=r + 1, column=1, sticky="w", padx=6)
        path_row(0, "Scheduler database", "scheduler_db", "file", "the Target Scheduler plugin's schedulerdb.sqlite (default: AppData/Local/NINA/SchedulerPlugin)")
        path_row(2, "NINA profiles folder", "nina_profiles_dir", "dir", "holds the *.profile files: profile names and each profile's saved-targets folder")
        path_row(4, "database-config.json (optional)", "database_config", "file", "profile names, filter order and new-project defaults from your old config")
        path_row(6, "Backup folder (optional)", "backup_dir", "dir", "empty = schedulerdb-ui-backups next to the database")
        ttk.Label(frm, text="Backups to keep").grid(row=8, column=0, sticky="w", pady=3)
        ttk.Spinbox(frm, from_=0, to=999, width=6, textvariable=sv["backups_to_keep"]).grid(row=8, column=1, sticky="w", padx=6)
        ttk.Label(frm, text="Project states listed").grid(row=9, column=0, sticky="w", pady=3)
        sf = ttk.Frame(frm); sf.grid(row=9, column=1, sticky="w", padx=6)
        for s, name in appconfig.STATE_NAMES.items(): ttk.Checkbutton(sf, text=name, variable=states[s]).pack(side="left", padx=(0, 10))

        ttk.Label(dlg, text="Profiles (untick to hide a profile and stop syncing it)").pack(anchor="w", padx=10)
        tv = ttk.Treeview(dlg, show="headings", columns=("on", "name", "where", "id"), height=8, selectmode="browse")
        for c, t, w in (("on", "Enabled", 70), ("name", "Profile", 330), ("where", "Found in", 140), ("id", "Id", 300)):
            tv.heading(c, text=t); tv.column(c, width=w, anchor="center" if c == "on" else "w", stretch=c == "name")
        tv.pack(fill="both", expand=True, padx=10, pady=4)
        picks = {}
        for pid, label, in_db, in_nina in self.store.all_profiles():
            picks[pid] = cfg.enabled(pid)
            tv.insert("", "end", iid=pid, values=(CHECKED if picks[pid] else UNCHECKED, label, " + ".join(w for w, f in (("scheduler", in_db), ("NINA", in_nina)) if f), pid))
        def click(ev):
            iid = tv.identify_row(ev.y)
            if iid and tv.identify_column(ev.x) == "#1":
                picks[iid] = not picks[iid]; tv.set(iid, "on", CHECKED if picks[iid] else UNCHECKED)
        tv.bind("<Button-1>", click, add="+")
        ttk.Label(dlg, text="Per-profile name, targets folder and filter order can be set in " + str(cfg.path), foreground=GREY).pack(anchor="w", padx=10)

        def save():
            db = sv["scheduler_db"].get().strip()
            if not os.path.isfile(db): messagebox.showerror("Settings", f"Scheduler database not found: {db}", parent=dlg); return
            try: keep = int(sv["backups_to_keep"].get())
            except ValueError: messagebox.showerror("Settings", "Backups to keep must be a number", parent=dlg); return
            shown = [s for s, v in states.items() if v.get()]
            if not shown: messagebox.showerror("Settings", "Pick at least one project state to list", parent=dlg); return
            old = dict(cfg.data); old["profiles"] = {k: dict(v) for k, v in cfg.data["profiles"].items()}
            for k in ("scheduler_db", "nina_profiles_dir", "database_config", "backup_dir"): cfg[k] = sv[k].get().strip()
            cfg["backups_to_keep"], cfg["states_shown"] = keep, shown
            for pid, on in picks.items():
                if on != cfg.enabled(pid): cfg.set_profile(pid, enabled=on)
            try: self.reopen()
            except (OSError, RuntimeError, ValueError) as e:
                cfg.data = old; messagebox.showerror("Settings", f"Not applied: {e}", parent=dlg); return
            cfg.save(); dlg.destroy()
        bf = ttk.Frame(dlg); bf.pack(fill="x", padx=10, pady=8)
        ttk.Button(bf, text="Cancel", command=dlg.destroy).pack(side="right")
        ttk.Button(bf, text="Save", command=save).pack(side="right", padx=6)
        dlg.grab_set()

    def reopen(self):
        """Open the scheduler DB named in the config (a new Store), then rebuild the profile list. Raises before changing anything if it fails."""
        new = st.Store(self.cfg["scheduler_db"], self.cfg["database_config"] or None, self.force, self.cfg)
        self.store.conn.close(); self.store = new
        self.nina_dir = self.cfg["nina_profiles_dir"]
        prev = self.profile_id
        self.pending, self.rows, self.form_key, self.profile_id = {}, [], None, None
        labels = self.store.profiles()
        self.profile.config(values=[l for _, l in labels]); self.profile.set("")
        self.tree.delete(*self.tree.get_children()); self.show_detail(); self.sync_buttons()
        match = next((l for i, l in labels if i == prev), None)
        if match: self.profile.set(match); self.switch_profile()
        else: self.set_status("settings applied; pick a profile")

    # ---- save ------------------------------------------------------------
    def discard(self):
        self.pending = {}; self.form_key = None; self.refresh()

    def save(self):
        if not self.pending: return
        try:
            log = self.store.apply(self.profile_id, self.pending)
        except Exception as e:
            messagebox.showerror("Save failed, nothing written", str(e)); return
        self.pending = {}; self.form_key = None
        self.refresh(reload=True)
        self.set_status(f"saved {len(log)} changes (backup in schedulerdb-ui-backups)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=appconfig.DEFAULT_PATH, help="app config file (created with defaults on first run)")
    ap.add_argument("--db", help="scheduler database, overrides the config for this run")
    ap.add_argument("--nina-profiles", help="NINA profiles folder, overrides the config for this run")
    ap.add_argument("--force", action="store_true"); ap.add_argument("--state", default=DEFAULT_STATE)
    a = ap.parse_args()
    cfg = appconfig.AppConfig.load(a.config)
    if a.db: cfg["scheduler_db"] = a.db
    if a.nina_profiles: cfg["nina_profiles_dir"] = a.nina_profiles
    try:
        store = st.Store(cfg["scheduler_db"], cfg["database_config"] or None, a.force, cfg)
    except (OSError, RuntimeError) as e:
        tk.Tk().withdraw(); messagebox.showerror("Cannot open scheduler DB", f"{e}" + chr(10) + chr(10) + f"Set scheduler_db in {a.config}"); raise SystemExit(1)
    App(store, a.state, cfg["nina_profiles_dir"], cfg, a.force).mainloop()
