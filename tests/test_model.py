import unittest

from nina_scheduler_ui.model import TargetModel


class FakeStore:
    def __init__(self):
        self.rows_data = [
            {
                "name": "M1",
                "hidden": False,
                "priority": 2,
                "cells": {"L": (100, 40, 60.0)},
            },
            {
                "name": "M2",
                "hidden": True,
                "priority": 1,
                "cells": {"L": (10, 10, 60.0)},
            },
            {"name": "M3", "hidden": False, "priority": 5, "cells": {}},
        ]
        self.applied = []

    def profiles(self):
        return [("P", "Rig"), ("Q", "Other")]

    def filters(self, pid):
        return ["L", "R"]

    def exposures(self, pid):
        return {"L": 60.0, "R": 120.0}

    def rows(self, pid, *, show_hidden=False):
        return [dict(r) for r in self.rows_data]

    def plan_target(self, pid, name, f):
        if name == "M3" and f == "R":
            raise ValueError("no plan possible")
        return 1, 1

    def apply(self, pid, changes):
        self.applied.append(changes)
        return ["x"] * len(changes)


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.m = TargetModel(FakeStore())
        self.m.load_profile("P")

    def names(self):
        return [r["name"] for r, _, _, _ in self.m.visible()]

    def test_profiles(self):
        self.assertEqual(self.m.label_of("P"), "Rig")
        self.assertIsNone(self.m.label_of("Z"))
        self.assertEqual(self.m.profile_for("Other"), "Q")

    def test_bad_sort_key_falls_back(self):
        self.assertEqual(TargetModel(FakeStore(), sort_key="nope").sort_key, "name")

    def test_put_stages_and_unstages(self):
        m = self.m
        m.put("M1", "L", 120)
        self.assertEqual(m.pending, {"M1": {"counts": {"L": 120}}})
        self.assertEqual(m.cell(m.row("M1"), "L"), (120, 40, 60.0))
        m.put("M1", "L", 100)  # back to the saved value: nothing staged
        self.assertEqual(m.pending, {})
        self.assertFalse(m.has_pending)

    def test_put_fails_now_not_at_save(self):
        with self.assertRaises(ValueError):
            self.m.put("M3", "R", 5)
        self.assertEqual(self.m.pending, {})

    def test_totals(self):
        t = self.m.totals(self.m.row("M1"))
        self.assertEqual((t["want"], t["done"]), (100, "40%"))
        self.assertAlmostEqual(t["hours"], 100 * 60 / 3600)
        self.assertAlmostEqual(t["left"], 60 * 60 / 3600)
        self.assertEqual(self.m.totals(self.m.row("M2"))["done"], "✓ 100%")
        t3 = self.m.totals(self.m.row("M3"))
        self.assertEqual((t3["done"], t3["pct"], t3["complete"]), ("n/a", None, False))

    def test_toggle_is_staged_and_undoable(self):
        m = self.m
        m.toggle(["M1"])
        self.assertTrue(m.is_inactive(m.row("M1")))
        self.assertEqual(m.pending, {"M1": {"hidden": True}})
        m.toggle(["M1"])
        self.assertEqual(m.pending, {})

    def test_inactive_rows_hidden_until_shown(self):
        m = self.m
        self.assertEqual(self.names(), ["M1", "M3"])
        m.show_inactive = True
        self.assertEqual(self.names(), ["M1", "M2", "M3"])
        m.show_inactive = False
        m.toggle(["M1"])  # a just-deactivated row stays listed until saved
        self.assertEqual(self.names(), ["M1", "M3"])
        self.assertEqual(m.inactive_count(), 2)

    def test_filters_and_search(self):
        m = self.m
        m.plans_only = True
        self.assertEqual(self.names(), ["M1"])
        m.plans_only, m.search = False, "m3"
        self.assertEqual(self.names(), ["M3"])

    def test_sorting(self):
        m = self.m
        m.sort_by("prio")  # a new column starts descending, except the name
        self.assertEqual((m.sort_rev, self.names()), (True, ["M3", "M1"]))
        m.sort_by("prio")
        self.assertEqual((m.sort_rev, self.names()), (False, ["M1", "M3"]))
        m.sort_by("name")
        self.assertFalse(m.sort_rev)
        for key in ("active", "done", "hours", "left"):
            m.sort_by(key)
            self.assertEqual(len(self.names()), 2, key)

    def test_shown_filters_skip_impossible_plans(self):
        self.assertEqual(self.m.shown_filters(self.m.row("M3")), ["L"])
        self.assertEqual(self.m.shown_filters(self.m.row("M1")), ["L", "R"])

    def test_save_discard_reload(self):
        m = self.m
        self.assertEqual(m.save(), [])
        m.toggle(["M1"])
        m.discard()
        self.assertFalse(m.has_pending)
        m.toggle(["M1"])
        self.assertEqual(m.save(), ["x"])
        self.assertEqual(m.store.applied, [{"M1": {"hidden": True}}])
        self.assertFalse(m.has_pending)

    def test_failed_save_keeps_the_edits(self):
        m = self.m
        m.toggle(["M1"])
        m.store.apply = lambda *a: (_ for _ in ()).throw(ValueError("locked"))
        with self.assertRaises(ValueError):
            m.save()
        self.assertTrue(m.has_pending)

    def test_reopen_and_view_state(self):
        m = self.m
        m.reopen(FakeStore())
        self.assertEqual((m.profile_id, m.rows, m.pending), (None, [], {}))
        m.reload()  # no profile: nothing to read
        self.assertEqual(m.view_state()["sort_key"], "name")


if __name__ == "__main__":
    unittest.main()
