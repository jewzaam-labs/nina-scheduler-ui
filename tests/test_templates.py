"""Exposure templates: field rules, staged edits, copying, and what Save writes.

The store tests compare the whole database before and after (tests/dbdiff.py),
so they state every change an action is allowed to make."""

import os
import sqlite3
import tempfile
import unittest

from nina_scheduler_ui import templates as tp
from nina_scheduler_ui.config import AppConfig
from nina_scheduler_ui.nina_targets import nina_profiles
from nina_scheduler_ui.store import Store
from tests.dbdiff import diff, snapshot
from tests.test_store import DDL

# Two templates of profile Q with the values the plugin wrote in a real database.
FULL = """
insert into exposuretemplate (Id, profileId, name, filtername, gain, offset, bin,
  readoutmode, twilightlevel, moonavoidanceenabled, moonavoidanceseparation,
  moonavoidancewidth, maximumhumidity, defaultexposure, moonrelaxscale,
  moonrelaxmaxaltitude, moonrelaxminaltitude, moondownenabled, ditherevery,
  minutesOffset, guid) values
  (10,'Q','L','L',0,50,1,-1,0,1,120.0,14,0.0,30.0,0.0,5.0,-15.0,0,15,0,'q-l'),
  (11,'Q','H','H',100,50,1,-1,0,1,40.0,6,0.0,180.0,2.0,5.0,-15.0,0,5,0,'q-h');
"""
PROFILE_XML = (
    '<Profile xmlns="http://schemas.datacontract.org/2004/07/NINA.Profile">'
    "<Id>{i}</Id><Name>{n}</Name>"
    '<FilterWheelSettings><FilterWheelFilters xmlns:a="urn:equipment">'
    "<a:FilterInfo><a:FlatWizardFilterSettings><a:_name>not a filter</a:_name>"
    "</a:FlatWizardFilterSettings><a:_name>L</a:_name></a:FilterInfo>"
    "<a:FilterInfo><a:_name>Ha</a:_name></a:FilterInfo>"
    "</FilterWheelFilters></FilterWheelSettings>"
    "<SequenceSettings><SequencerTargetsFolder>x</SequencerTargetsFolder>"
    "</SequenceSettings></Profile>"
)


def field(key):
    return tp.BY_KEY[key]


class DbCase(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.path = os.path.join(self.d, "s.sqlite")
        con = sqlite3.connect(self.path)
        con.executescript(DDL + FULL)
        con.commit()
        con.close()
        self.s = Store(self.path)
        self.addCleanup(self.s.close)


class FieldTests(DbCase):
    def test_shown_text_parses_back_to_the_stored_value(self):
        for row in self.s.templates("Q"):
            for f in tp.FIELDS:
                self.assertEqual(tp.parse(f, tp.show(f, row[f.key])), row[f.key], f.key)

    def test_blank_means_the_camera_or_project_default(self):
        for key in ("gain", "offset", "readoutmode", "ditherevery"):
            self.assertEqual(tp.parse(field(key), ""), -1)
            self.assertEqual(tp.show(field(key), -1), "")

    def test_choices_store_the_plugins_numbers(self):
        self.assertEqual(tp.parse(field("bin"), "2x2"), 2)
        self.assertEqual(tp.parse(field("twilightlevel"), "Nautical"), 2)
        self.assertEqual(tp.parse(field("moonrelaxscale"), "Off"), 0)
        self.assertEqual(tp.parse(field("moonrelaxscale"), "3"), 3)

    def test_text_outside_the_plugins_rules_is_refused(self):
        for key, text in (
            ("name", "  "),
            ("filtername", ""),
            ("defaultexposure", "-1"),
            ("defaultexposure", "abc"),
            ("defaultexposure", "32768"),
            ("gain", "-2"),
            ("gain", "1.5"),
            ("gain", "٣"),  # a digit, but not 0-9
            ("gain", "²"),
            ("ditherevery", "2147483648"),  # past the plugin's 32-bit integer
            ("minutesoffset", "1000"),
            ("maximumhumidity", "101"),
            ("maximumhumidity", "nan"),
            ("moonavoidanceseparation", "181"),
            ("moonavoidancewidth", "0"),
            ("moonavoidancewidth", "15"),
            ("moonavoidancewidth", "1.5"),
            ("moonrelaxminaltitude", "5"),
            ("moonrelaxmaxaltitude", "31"),
            ("twilightlevel", "Dusk"),
            ("bin", "5x5"),
        ):
            with self.assertRaises(ValueError, msg=f"{key}={text!r}"):
                tp.parse(field(key), text)

    def test_the_form_covers_every_column_but_the_keys(self):
        columns = {
            r[1].lower()
            for r in self.s.conn.execute("pragma table_info(exposuretemplate)")
        }
        self.assertEqual(columns - set(tp.COLUMNS), {"id", "profileid", "guid"})
        self.assertEqual(set(tp.DEFAULTS), set(tp.COLUMNS))


class EditsTests(DbCase):
    def edits(self):
        return tp.TemplateEdits(self.s.templates("Q"))

    def test_nothing_is_pending_until_a_cell_changes(self):
        e = self.edits()
        self.assertFalse(e.pending)
        self.assertEqual(e.changes(), ({}, []))

    def test_only_the_changed_cells_are_saved(self):
        e = self.edits()
        e.set(0, "moonavoidancewidth", "10")
        e.set(1, "moonrelaxscale", "Off")
        self.assertEqual(
            e.changes(),
            ({10: {"moonavoidancewidth": 10}, 11: {"moonrelaxscale": 0}}, []),
        )

    def test_the_same_number_typed_differently_is_not_a_change(self):
        e = self.edits()
        e.set(0, "defaultexposure", "30.0")
        self.assertFalse(e.pending)

    def test_a_stored_value_outside_the_ranges_is_left_alone(self):
        self.s.conn.execute("update exposuretemplate set moonavoidancewidth=99")
        e = self.edits()
        self.assertEqual(e.errors(), [])
        e.set(0, "gain", "120")
        self.assertEqual(e.changes(), ({10: {"gain": 120}}, []))

    def test_a_bad_cell_blocks_saving_and_says_why(self):
        e = self.edits()
        e.set(0, "moonavoidancewidth", "15")
        self.assertEqual(e.errors(), ["Classic width (days): 1 to 14"])
        with self.assertRaises(ValueError):
            e.changes()

    def test_two_templates_cannot_share_a_name(self):
        e = self.edits()
        e.set(1, "name", "l")  # the app finds templates by name, ignoring case
        self.assertEqual(e.errors(), ["Name: 'l' is used by another template"])

    def test_a_new_template_starts_with_the_plugins_defaults(self):
        e = self.edits()
        i = e.add()
        self.assertEqual(len(e.errors()), 2)  # name and filter are required
        e.set(i, "name", "L HDR")
        e.set(i, "filtername", "L")
        e.set(i, "defaultexposure", "5")
        updates, new = e.changes()
        self.assertEqual(updates, {})
        expected = {**tp.DEFAULTS, "name": "L HDR", "filtername": "L"}
        self.assertEqual(new, [{**expected, "defaultexposure": 5.0}])

    def test_copying_takes_the_ticked_settings_and_adds_what_is_missing(self):
        theirs = self.s.templates("Q")
        theirs[0].update(moonavoidancewidth=7, gain=200, defaultexposure=99.0)
        theirs.append({**theirs[1], "name": "O", "filtername": "O"})
        e = self.edits()
        self.assertEqual(e.stage_copy(theirs, ["Moon avoidance"], True), (1, 1))
        updates, new = e.changes()
        self.assertEqual(updates, {10: {"moonavoidancewidth": 7}})  # not gain, exposure
        self.assertEqual([t["name"] for t in new], ["O"])
        self.assertEqual(new[0]["moonavoidanceseparation"], 40.0)  # added whole

    def test_copying_can_leave_out_the_templates_this_profile_lacks(self):
        theirs = self.s.templates("Q")
        theirs.append({**theirs[1], "name": "O", "moonavoidancewidth": 3})
        e = self.edits()
        self.assertEqual(e.stage_copy(theirs, ["Moon avoidance"], False), (0, 0))
        self.assertFalse(e.pending)

    def test_copying_writes_the_exact_number_not_a_rounded_one(self):
        theirs = self.s.templates("Q")
        theirs[0]["moonavoidanceseparation"] = 110.123456789
        e = self.edits()
        e.stage_copy(theirs, ["Moon avoidance"], False)
        self.assertEqual(
            e.changes(), ({10: {"moonavoidanceseparation": 110.123456789}}, [])
        )
        separation = field("moonavoidanceseparation")
        self.assertEqual(tp.show(separation, 120.0), "120")  # still no ".0"

    def test_copying_ignores_a_template_staged_for_deletion(self):
        theirs = self.s.templates("Q")
        theirs[0]["moonavoidancewidth"] = 7  # their L differs from ours
        e = self.edits()
        e.delete(0)  # our L goes
        self.assertEqual(e.stage_copy(theirs, ["Moon avoidance"], True), (0, 1))
        updates, new = e.changes()
        self.assertEqual((updates, e.deletions()), ({}, [10]))
        self.assertEqual([t["name"] for t in new], ["L"])  # theirs comes in as new
        self.assertEqual(new[0]["moonavoidancewidth"], 7)

    def test_a_delete_is_staged_and_can_be_taken_back(self):
        e = self.edits()
        e.set(0, "gain", "120")  # an edit on a template that is then deleted
        e.delete(0)
        self.assertTrue(e.pending)
        self.assertEqual((e.changes(), e.deletions()), (({}, []), [10]))
        e.set(1, "name", "L")  # the name of a deleted template is free
        self.assertEqual(e.errors(), [])
        e.set(1, "name", "H")
        e.delete(0)
        self.assertEqual((e.changes(), e.deletions()), (({10: {"gain": 120}}, []), []))

    def test_a_bad_value_in_a_template_to_be_deleted_does_not_block_saving(self):
        e = self.edits()
        e.set(0, "moonavoidancewidth", "99")
        self.assertEqual(len(e.errors()), 1)
        e.delete(0)
        self.assertEqual(e.errors(), [])
        self.assertFalse(e.changed(0, "moonavoidancewidth"))

    def test_deleting_a_template_that_was_never_saved_just_drops_it(self):
        e = self.edits()
        new = e.add({"name": "X", "filtername": "L"})
        e.delete(1)
        e.delete(new)
        self.assertEqual(len(e.rows), 2)
        self.assertEqual((e.changes(), e.deletions()), (({}, []), [11]))


class StoreTests(DbCase):
    def changed_by(self, action):
        """Every difference the action made, without the change counter."""
        before = snapshot(self.path)
        action()
        changed = diff(before, snapshot(self.path))
        counter = changed.pop(("db_changes", 1), None)
        return changed, counter

    def test_templates_are_listed_in_creation_order(self):
        self.assertEqual([t["name"] for t in self.s.templates("Q")], ["L", "H"])
        self.assertEqual(self.s.templates("Q")[0]["minutesoffset"], 0)  # lower case

    def test_an_update_writes_exactly_the_changed_cells(self):
        changed, counter = self.changed_by(
            lambda: self.s.save_templates(
                "Q", {10: {"moonavoidancewidth": 10, "moonrelaxscale": 3}}, []
            )
        )
        self.assertEqual(
            changed,
            {
                ("exposuretemplate", 10): {
                    "moonavoidancewidth": (14, 10),
                    "moonrelaxscale": (0.0, 3.0),
                }
            },
        )
        self.assertIsNotNone(counter)  # the change counter was bumped

    def test_a_new_template_fills_every_column(self):
        new = {**tp.DEFAULTS, "name": "L HDR", "filtername": "L"}
        changed, _ = self.changed_by(lambda: self.s.save_templates("Q", {}, [new]))
        self.assertEqual(list(changed), [("exposuretemplate", 12)])
        row = {c: v[1] for c, v in changed["exposuretemplate", 12].items()}
        self.assertEqual(len(row.pop("guid")), 36)
        self.assertEqual(
            {k.lower(): v for k, v in row.items()}, {**new, "id": 12, "profileid": "Q"}
        )
        # the same storage classes as the rows the plugin wrote
        kinds = "select " + ", ".join(f'typeof("{c}")' for c in tp.COLUMNS)
        ours, plugins = (
            self.s.conn.execute(
                f"{kinds} from exposuretemplate where Id=?", (i,)
            ).fetchone()
            for i in (12, 10)
        )
        self.assertEqual(tuple(ours), tuple(plugins))

    def test_another_profiles_template_is_refused_and_nothing_is_written(self):
        def action():
            with self.assertRaises(ValueError):
                self.s.save_templates("P", {2: {"gain": 5}, 10: {"gain": 5}}, [])

        self.assertEqual(self.changed_by(action), ({}, None))

    def test_templates_say_how_many_plans_use_them(self):
        used = [
            (t["name"], t["plans"], t["with_frames"]) for t in self.s.templates("P")
        ]
        self.assertEqual(used, [("L", 1, 1), ("R", 0, 0), ("S", 0, 0)])

    def test_deleting_an_unused_template_removes_that_row_only(self):
        changed, _ = self.changed_by(lambda: self.s.save_templates("Q", {}, [], [11]))
        self.assertEqual(list(changed), [("exposuretemplate", 11)])
        self.assertEqual(
            {new for _, new in changed["exposuretemplate", 11].values()}, {None}
        )

    def test_deleting_takes_the_empty_plans_and_the_order_rows_of_their_targets(self):
        self.s.conn.executescript("""
            create table overrideexposureorderitem (Id integer primary key,
              targetid integer, "order" integer, action integer, referenceIdx integer);
            insert into overrideexposureorderitem values (1,1,1,0,0), (2,3,1,0,0);
            create table filtercadenceitem (Id integer primary key, targetid integer,
              "order" integer, next integer, action integer, referenceIdx integer);
            insert into filtercadenceitem values (1,1,1,1,0,0), (2,3,1,1,0,0);
            insert into exposureplan (Id, profileId, exposure, desired, acquired,
              accepted, targetid, exposureTemplateId) values (5,'P',-1,30,0,0,1,2);
            """)
        self.s.conn.commit()
        changed, _ = self.changed_by(lambda: self.s.save_templates("P", {}, [], [2]))
        self.assertEqual(
            sorted(changed),
            [
                # target 1 keeps its other plan (plan 1, template L, with frames)
                ("exposureplan", 5),  # the plan that used the template, no frames
                ("exposuretemplate", 2),
                ("filtercadenceitem", 1),  # target 1 only, not target 3
                ("overrideexposureorderitem", 1),  # target 1 only, not target 3
            ],
        )
        removed = {new for cells in changed.values() for _, new in cells.values()}
        self.assertEqual(removed, {None})

    def test_a_template_whose_plans_have_frames_is_not_deleted(self):
        def action():
            with self.assertRaisesRegex(ValueError, "have frames"):
                self.s.save_templates("P", {}, [], [3, 1])  # 3 is unused, 1 is not

        self.assertEqual(self.changed_by(action), ({}, None))

    def test_another_profiles_template_cannot_be_deleted(self):
        def action():
            with self.assertRaises(ValueError):
                self.s.save_templates("P", {}, [], [10])

        self.assertEqual(self.changed_by(action), ({}, None))

    def test_a_column_that_is_not_a_template_field_is_refused(self):
        def action():
            with self.assertRaises(ValueError):
                self.s.save_templates("Q", {10: {"profileid": "P"}}, [])

        self.assertEqual(self.changed_by(action), ({}, None))

    def test_dry_run_writes_nothing(self):
        dry = Store(self.path, dryrun=True)
        self.addCleanup(dry.close)
        new = {**tp.DEFAULTS, "name": "X", "filtername": "L"}
        action = lambda: dry.save_templates("Q", {10: {"gain": 5}}, [new])  # noqa: E731
        self.assertEqual(self.changed_by(action), ({}, None))


class ProfileTests(DbCase):
    def test_a_nina_profile_without_templates_can_be_chosen(self):
        nina = os.path.join(self.d, "Profiles")
        os.makedirs(nina)
        for i, n in (("Q", "Rig Q"), ("NEW", "New rig")):
            with open(os.path.join(nina, i + ".profile"), "w", encoding="utf-8") as f:
                f.write(PROFILE_XML.format(i=i, n=n))
        self.assertEqual(nina_profiles(nina)["NEW"]["filters"], ["L", "Ha"])
        cfg = AppConfig({"scheduler_db": self.path, "nina_profiles_dir": nina})
        s = Store(self.path, settings=cfg)
        self.addCleanup(s.close)
        self.assertEqual(
            s.template_profiles(),
            [("NEW", "New rig", 0), ("P", "P", 3), ("Q", "Rig Q", 2)],
        )
        self.assertEqual(s.wheel_filters("NEW"), ["L", "Ha"])
        self.assertEqual(s.wheel_filters("P"), [])


if __name__ == "__main__":
    unittest.main()
