"""Target list model: staged edits, totals, sorting and row filtering. No tkinter."""

import logging

logger = logging.getLogger(__name__)

SORT_KEYS = ("active", "name", "prio", "done", "hours", "left")


class TargetModel:
    """What the target list shows and what is staged to be saved.

    pending maps a target name to {"hidden": bool (= inactive),
    "counts": {filter: desired count}}; only differences from the database
    are kept, so an edit set back to the saved value disappears.
    """

    def __init__(
        self,
        store,
        *,
        sort_key="name",
        sort_rev=False,
        plans_only=False,
        show_inactive=False,
    ):
        self.store = store
        self.pending = {}
        self.rows, self.filters, self.exp = [], [], {}
        self.profile_id = None
        self.labels = store.profiles()  # [(profile id, label)] of the enabled profiles
        self.sort_key = sort_key if sort_key in SORT_KEYS else "name"
        self.sort_rev = bool(sort_rev)
        self.plans_only = bool(plans_only)
        self.show_inactive = bool(show_inactive)
        self.search = ""

    @property
    def has_pending(self):
        return bool(self.pending)

    def label_of(self, profile_id):
        """Label of an enabled profile, else None."""
        return dict(self.labels).get(profile_id)

    def profile_for(self, label):
        """The profile id that carries this label."""
        return next(i for i, name in self.labels if name == label)

    # ---- loading -------------------------------------------------------
    def load_profile(self, profile_id):
        """Make this profile current, dropping staged edits."""
        self.profile_id = profile_id
        self.reload()

    def reload(self):
        """Re-read targets, plans and templates; staged edits are dropped."""
        self.pending = {}
        if self.profile_id is None:
            return
        self.filters = self.store.filters(self.profile_id)
        self.exp = self.store.exposures(self.profile_id)
        self.rows = self.store.rows(self.profile_id, show_hidden=True)

    def reopen(self, store):
        """Switch to another scheduler database; nothing is selected afterwards."""
        self.store = store
        self.pending, self.rows, self.profile_id = {}, [], None
        self.labels = store.profiles()

    # ---- cells and staged edits ----------------------------------------
    def row(self, name):
        return next(r for r in self.rows if r["name"] == name)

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
        if count == r["cells"].get(f, (0,))[0]:
            ch["counts"].pop(f)
        if not ch["counts"]:
            ch.pop("counts")
        if not ch:
            self.pending.pop(name)

    def counts(self, name):
        """{filter: desired count} of the filters a target has a plan or a staged
        count for, staged edits applied; filters without one are not copied."""
        r = self.row(name)
        return {
            f: self.cell(r, f)[0]
            for f in self.filters
            if f in r["cells"] or self.cell(r, f)[0]
        }

    def paste_counts(self, names, counts):
        """Stage these desired counts on the targets. Returns (staged, skipped):
        the number of counts staged and the (target, filter) pairs that could not
        get a plan."""
        staged, skipped = 0, []
        for name in names:
            for f, count in counts.items():
                try:
                    self.put(name, f, count)
                except ValueError:
                    skipped.append((name, f))
                    continue
                staged += 1
        return staged, skipped

    def is_inactive(self, r):
        return self.pending.get(r["name"], {}).get("hidden", r["hidden"])

    def toggle(self, names):
        """Flip Active for these targets (staged until saved)."""
        for name in names:
            r = self.row(name)
            ch = self.pending.setdefault(name, {})
            ch["hidden"] = not self.is_inactive(r)
            if ch["hidden"] == r["hidden"]:
                ch.pop("hidden")
            if not ch:
                self.pending.pop(name)

    def shown_filters(self, r):
        """Filters offered for a target: those with a plan, or where one can be made."""
        out = []
        for f in self.filters:
            if f not in r["cells"] and not self.cell(r, f)[0]:
                try:
                    self.store.plan_target(self.profile_id, r["name"], f)
                except ValueError:
                    continue
            out.append(f)
        return out

    # ---- totals, sorting, filtering ------------------------------------
    def totals(self, r):
        t = {"want": 0, "secs": 0.0, "got": 0.0}
        for f in self.filters:
            d, a, e = self.cell(r, f)
            e = e or 0
            t["want"] += d
            t["secs"] += d * e
            t["got"] += min(a, d) * e
        t["hours"], t["left"] = t["secs"] / 3600, (t["secs"] - t["got"]) / 3600
        t["complete"] = t["secs"] > 0 and t["got"] >= t["secs"]
        t["pct"] = 100 * t["got"] / t["secs"] if t["secs"] else None
        if t["pct"] is None:
            t["done"] = "n/a"
        else:
            t["done"] = "✓ 100%" if t["complete"] else f"{t['pct']:.0f}%"
        return t

    def sort_value(self, r):
        k = self.sort_key
        if k == "name":
            return r["name"].lower()
        if k == "prio":
            return r["priority"]
        if k == "active":
            return not self.is_inactive(r)
        t = self.totals(r)
        if k == "done":
            return -1 if t["pct"] is None else t["pct"]
        return t[k]

    def sort_by(self, key):
        """Sort by a column; a second request for the same column reverses it."""
        self.sort_rev = (not self.sort_rev) if key == self.sort_key else key != "name"
        self.sort_key = key

    def _listed(self, r, ch):
        # a just-deactivated row stays until saved, so Space can undo it
        if self.is_inactive(r) and not self.show_inactive and "hidden" not in ch:
            return False
        if self.search.lower() not in r["name"].lower():
            return False
        return not (self.plans_only and not (r["cells"] or ch.get("counts")))

    def visible(self):
        """[(row, staged change, inactive, totals)] in display order."""
        out = []
        for r in sorted(self.rows, key=self.sort_value, reverse=self.sort_rev):
            ch = self.pending.get(r["name"], {})
            if self._listed(r, ch):
                out.append((r, ch, self.is_inactive(r), self.totals(r)))
        return out

    def inactive_count(self):
        return sum(1 for r in self.rows if self.is_inactive(r))

    # ---- save ------------------------------------------------------------
    def discard(self):
        self.pending = {}

    def save(self):
        """Write the staged edits in one transaction; returns what was written.
        On failure nothing is written and the edits stay staged."""
        if not self.pending:
            return []
        log = self.store.apply(self.profile_id, self.pending)
        self.reload()
        return log

    def view_state(self):
        """The part of the model that is remembered between runs."""
        return {
            "sort_key": self.sort_key,
            "sort_rev": self.sort_rev,
            "plans_only": self.plans_only,
            "show_inactive": self.show_inactive,
        }
