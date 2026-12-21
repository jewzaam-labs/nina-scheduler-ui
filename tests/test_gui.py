"""Widget wiring, on real tkinter widgets with the windows withdrawn."""

import json
from pathlib import Path
import os
import sqlite3
import tempfile
import tkinter as tk
import unittest
from unittest import mock

from nina_scheduler_ui import config
from nina_scheduler_ui import store as st
from nina_scheduler_ui.controller import AppController
from nina_scheduler_ui.templates_window import DELETED_BG, ERROR_BG
from nina_scheduler_ui.widgets import EDITED_BG
from tests.dbdiff import diff, snapshot
from tests.schema import EXPOSURETEMPLATE

DB = (
    """
create table project (Id integer primary key, profileId text, name text, state
  integer, priority integer,
  createdate integer, activedate integer, inactivedate integer, ditherevery integer,
  isMosaic integer default 0, guid text);
create table target (Id integer primary key, name text, active integer, projectid
  integer, ra real, dec real,
  epochcode integer, rotation real, roi real, guid text);
"""
    + EXPOSURETEMPLATE
    + """
create table exposureplan (Id integer primary key, profileId text, exposure real,
  desired integer, acquired integer,
  accepted integer, targetid integer, exposureTemplateId integer, enabled integer
  default 1, guid text);
create table ruleweight (Id integer primary key, name text, weight real, projectid
  integer);
pragma user_version=23;
insert into project (Id,profileId,name,state,priority,guid) values
  (1,'P','M1',1,0,'p1'),(2,'P','M2',1,0,'p2');
insert into target (Id,name,active,projectid,ra,dec,rotation,guid) values
  (1,'M1',1,1,1,2,0,'t1'),(2,'M2',1,2,3,4,0,'t2');
insert into exposuretemplate (Id,profileId,name,filtername,defaultexposure,guid)
  values (1,'P','L','L',60,'e1'),(2,'P','R','R',120,'e2');
insert into exposureplan
  (Id,profileId,exposure,desired,accepted,targetid,exposureTemplateId,guid)
  values (1,'P',-1,100,40,1,1,'x1');
"""
)
PROFILE = (
    '<Profile xmlns="http://schemas.datacontract.org/2004/07/NINA.Profile">'
    "<Id>P</Id>"
    "<Name>Rig</Name><SequenceSettings>"
    "<SequencerTargetsFolder>{f}</SequencerTargetsFolder>"
    "</SequenceSettings></Profile>"
)
NINA_TARGET = {
    "Target": {
        "TargetName": "Brand New",
        "PositionAngle": 0,
        "InputCoordinates": {
            "RAHours": 5,
            "RAMinutes": 0,
            "RASeconds": 0,
            "DecDegrees": 10,
            "DecMinutes": 0,
            "DecSeconds": 0,
            "NegativeDec": False,
        },
    }
}


ROOT = None


def setUpModule():
    global ROOT
    try:
        ROOT = tk.Tk()  # one Tcl interpreter for the whole module
    except tk.TclError as e:
        if os.environ.get("NINA_SCHEDULER_UI_REQUIRE_DISPLAY"):
            raise  # CI must run the GUI tests, not skip them
        raise unittest.SkipTest(f"no display: {e}")
    ROOT.withdraw()


def tearDownModule():
    if ROOT is not None:
        ROOT.destroy()


class GuiCase(unittest.TestCase):
    dryrun = False

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.db = os.path.join(self.d, "s.sqlite")
        con = sqlite3.connect(self.db)
        con.executescript(DB)
        con.commit()
        con.close()
        targets = os.path.join(self.d, "Targets")
        os.makedirs(targets)
        with open(os.path.join(targets, "a.json"), "w", encoding="utf-8") as f:
            json.dump(NINA_TARGET, f)
        nina = os.path.join(self.d, "Profiles")
        os.makedirs(nina)
        with open(os.path.join(nina, "P.profile"), "w", encoding="utf-8") as f:
            f.write(PROFILE.format(f=targets))
        self.state = os.path.join(self.d, "state.json")
        self.cfg = config.AppConfig(
            {"scheduler_db": self.db, "nina_profiles_dir": nina},
            path=os.path.join(self.d, "config.json"),
            dryrun=self.dryrun,
        )
        patcher = mock.patch("nina_scheduler_ui.controller.messagebox")
        self.mb = patcher.start()
        self.mb.askyesno.return_value = True
        self.addCleanup(patcher.stop)
        self.c = self.make()
        self.m = self.c.main

    def make(self, **kw):
        store = st.Store(self.db, settings=self.cfg, dryrun=self.dryrun)
        controller = AppController(
            store,
            self.cfg,
            state_path=self.state,
            dryrun=self.dryrun,
            root=ROOT,
            _utest=True,
            **kw,
        )
        self.addCleanup(self.close_windows)
        self.addCleanup(lambda: controller.model.store.close())
        return controller

    def close_windows(self):
        for w in ROOT.winfo_children():
            w.destroy()

    def q(self, sql):
        con = sqlite3.connect(self.db)
        try:
            return con.execute(sql).fetchall()
        finally:
            con.close()

    def open_profile(self):
        self.m.profile.set("Rig")
        self.c.switch_profile("Rig")
        self.c.root.update_idletasks()

    def select(self, name):
        self.m.tree.selection_set(name)
        # deliver the selection event now instead of pumping the event loop
        self.m.tree.event_generate("<<TreeviewSelect>>", when="now")


class MainWindowTests(GuiCase):
    def test_profile_list_and_rows(self):
        self.assertEqual(list(self.m.profile.cget("values")), ["Rig"])
        self.open_profile()
        self.assertEqual(self.m.tree.get_children(), ("M1", "M2"))
        self.assertEqual(self.m.tree.set("M1", "done"), "40%")
        self.assertTrue(self.m.save_btn.instate(["disabled"]))

    def test_typing_stages_and_save_writes(self):
        self.open_profile()
        self.select("M1")
        self.assertEqual(list(self.m.fw), ["L", "R"])
        self.m.fw["L"]["var"].set("150")
        self.c.root.update_idletasks()
        self.assertEqual(self.c.model.pending, {"M1": {"counts": {"L": 150}}})
        self.assertFalse(self.m.save_btn.instate(["disabled"]))
        self.assertEqual(self.m.legend.cget("text"), "Unsaved changes")
        self.c.save()
        self.assertEqual(
            self.q("select desired from exposureplan where Id=1"), [(150,)]
        )
        self.assertEqual(self.m.legend.cget("text"), "")
        self.assertIn("saved 1 changes", self.m.status.cget("text"))

    def test_copy_and_paste_the_desired_counts(self):
        self.open_profile()
        self.select("M1")
        self.assertTrue(self.m.tree.bind("<Control-c>"))  # keys need a visible focus
        self.assertTrue(self.m.tree.bind("<Control-v>"))
        self.m.copy_counts()
        self.select("M2")
        self.m.paste_counts()
        self.assertEqual(self.c.model.pending, {"M2": {"counts": {"L": 100}}})
        self.assertIn("Pasted", self.m.status.cget("text"))
        self.assertEqual(self.m.fw["L"]["var"].get(), "100")

    def test_paste_keeps_filters_the_source_has_no_plan_for(self):
        self.open_profile()
        self.c.model.put("M2", "R", 50)
        self.select("M1")
        self.m.copy_counts()
        self.assertEqual(self.m._clip, {"L": 100})  # M1 has no R plan
        self.select("M2")
        self.m.paste_counts()
        self.assertEqual(self.c.model.cell(self.c.model.row("M2"), "R")[0], 50)

    def test_paste_reports_what_it_skipped(self):
        self.open_profile()
        self.select("M1")
        self.m.copy_counts()
        self.select("M2")
        err = ValueError("ambiguous")
        with mock.patch.object(self.c.model.store, "plan_target", side_effect=err):
            self.m.paste_counts()
        self.assertEqual(self.c.model.pending, {})
        self.assertIn("Skipped", self.m.status.cget("text"))

    def test_the_list_has_a_scrollbar(self):
        self.assertTrue(self.m.tree.cget("yscrollcommand"))

    def test_a_target_without_a_name_does_not_empty_the_list(self):
        con = sqlite3.connect(self.db)
        con.execute(
            "insert into target (Id,name,active,projectid,ra,dec,rotation,guid) "
            "values (7,'',1,2,1,2,0,'t7')"
        )
        con.commit()
        con.close()
        self.open_profile()
        self.assertEqual(len(self.m.tree.get_children()), 3)  # M1, M2 and the blank
        blank = next(i for i in self.m.tree.get_children() if i not in ("M1", "M2"))
        self.assertEqual(self.m.tree.set(blank, "name"), "(no name)")
        self.select(blank)
        self.m.toggle_active()
        self.c.save()
        self.assertEqual(self.q("select active from target where Id=7"), [(0,)])
        self.assertEqual(self.q("select sum(active) from target where Id<7"), [(2,)])

    def test_a_count_too_big_for_the_plugin_is_not_staged(self):
        self.open_profile()
        self.select("M1")
        for text in ("2147483648", "\u0663"):  # past a 32-bit integer; not 0-9
            self.m.fw["L"]["var"].set(text)
            self.assertEqual(self.c.model.pending, {})

    def test_saves_and_failures_reach_the_log(self):
        self.open_profile()
        self.select("M1")
        self.m.fw["L"]["var"].set("150")
        with self.assertLogs("nina_scheduler_ui.controller", "INFO") as logs:
            self.c.save()
        self.assertIn("M1/L: 100 -> 150", " ".join(logs.output))
        self.m.fw["L"]["var"].set("160")
        store = self.c.model.store
        with (
            mock.patch.object(store, "apply", side_effect=OSError("disk")),
            self.assertLogs("nina_scheduler_ui.controller", "ERROR") as logs,
        ):
            self.c.save()
        self.assertIn("Traceback", logs.output[0])

    def test_discard_and_blank_text(self):
        self.open_profile()
        self.select("M1")
        self.m.fw["L"]["var"].set("")  # blank while typing stages nothing
        self.assertEqual(self.c.model.pending, {})
        self.m.fw["L"]["var"].set("7")
        self.c.discard()
        self.assertEqual(self.c.model.pending, {})
        self.assertTrue(self.m.discard_btn.instate(["disabled"]))

    def test_inactive_row_stays_listed_until_saved(self):
        self.open_profile()
        self.select("M2")
        self.m.toggle_active()
        self.assertIn("M2", self.m.tree.get_children())
        self.assertEqual(self.m.tree.set("M2", "active"), "☐")
        self.c.save()
        self.assertEqual(self.q("select active from target where name='M2'"), [(0,)])
        self.assertNotIn("M2", self.m.tree.get_children())

    def test_sort_by_header_and_filter(self):
        self.open_profile()
        self.m.sort_by("prio")
        self.assertIn("▼", self.m.tree.heading("prio")["text"])
        self.m.search.set("m2")
        self.assertEqual(self.m.tree.get_children(), ("M2",))

    def test_focus_form_walks_the_boxes(self):
        self.open_profile()
        self.select("M1")
        self.assertEqual(self.m.focus_form(0), "break")
        self.assertEqual(
            self.m.focus_form(5), "break"
        )  # out of range: back to the list

    def test_reload_asks_when_edits_are_staged(self):
        self.open_profile()
        self.select("M1")
        self.m.fw["L"]["var"].set("1")
        self.mb.askyesno.return_value = False
        self.c.reload()
        self.assertTrue(self.c.model.has_pending)
        self.mb.askyesno.return_value = True
        self.c.reload()
        self.assertFalse(self.c.model.has_pending)

    def test_close_remembers_the_state(self):
        self.open_profile()
        self.m.sort_by("prio")
        self.c.close()
        saved = config.load_state(self.state)
        self.assertEqual((saved["sort_key"], saved["profile"]), ("prio", "P"))
        self.close_windows()
        again = self.make()
        self.assertEqual(again.model.sort_key, "prio")
        self.assertEqual(again.model.profile_id, "P")

    def test_scale_applies_to_columns_and_state(self):
        self.open_profile()
        self.addCleanup(ROOT.tk.call, "tk", "scaling", ROOT.tk.call("tk", "scaling"))
        orig = tk.Toplevel.geometry  # the real size depends on the screen
        with mock.patch.object(
            tk.Toplevel, "geometry", autospec=True, side_effect=orig
        ) as geometry:
            scaled = self.make(dpi_scale=1.5)
        self.assertIn(
            "1650x1200",
            [c.args[1][:9] for c in geometry.call_args_list if len(c.args) > 1],
        )
        self.assertEqual(scaled.dpi_scale, 1.5)
        scaled.main.profile.set("Rig")
        scaled.switch_profile("Rig")
        self.assertEqual(int(scaled.main.tree.column("name", "width")), 510)
        self.assertEqual(
            int(self.m.tree.column("name", "width")), 340
        )  # 1.0 build unchanged

    def test_menus_hold_the_occasional_actions_and_view_toggles(self):
        top = self.c.main.top
        menubar = top.nametowidget(top["menu"])
        self.assertEqual(
            [menubar.entrycget(i, "label") for i in range(2)], ["File", "View"]
        )
        file_menu = menubar.nametowidget(menubar.entrycget(0, "menu"))
        labels = [file_menu.entrycget(i, "label") for i in range(4)]
        self.assertEqual(
            labels, ["Reload", "Sync from NINA…", "Templates…", "Settings…"]
        )
        self.assertEqual(file_menu.entrycget(0, "accelerator"), "F5")
        view_menu = menubar.nametowidget(menubar.entrycget(1, "menu"))
        self.assertEqual(view_menu.entrycget(0, "label"), "With plans only")
        view_menu.invoke(0)  # a check menu item: toggles the variable and the list
        self.assertTrue(self.c.model.plans_only)
        view_menu.invoke(1)
        self.assertTrue(self.c.model.show_inactive)
        self.open_profile()
        file_menu.invoke(1)  # Sync from NINA…
        self.assertIsNotNone(self.c.sync_window)


class DryrunTests(GuiCase):
    dryrun = True

    def test_nothing_is_written(self):
        self.open_profile()
        self.select("M1")
        self.m.fw["L"]["var"].set("150")
        self.c.save()
        self.assertEqual(
            self.q("select desired from exposureplan where Id=1"), [(100,)]
        )
        self.assertIn("dry run", self.m.status.cget("text"))
        self.c.close()
        self.assertFalse(os.path.exists(self.state))


class SyncWindowTests(GuiCase):
    def test_apply_creates_the_new_target(self):
        self.open_profile()
        self.c.open_sync()
        win = self.c.sync_window
        rows = [win.tree.item(i, "values") for i in win.tree.get_children()]
        self.assertEqual(
            [(r[0], r[1], r[2]) for r in rows],
            [
                ("☑", "New target", "Brand New"),
                ("☐", "Not in NINA", "M1"),  # not ticked unless you tick it
                ("☐", "Not in NINA", "M2"),
            ],
        )
        win.apply()
        self.assertEqual(
            self.q("select count(*) from target where name='Brand New'"), [(1,)]
        )
        self.assertEqual(self.q("select count(*) from ruleweight"), [(8,)])
        self.assertIn("1 new", self.m.status.cget("text"))
        self.assertFalse(win.top.winfo_exists())

    def test_unticked_rows_are_not_applied(self):
        self.open_profile()
        self.c.open_sync()
        win = self.c.sync_window
        iid = win.tree.get_children()[0]
        win._picks[iid] = False
        win.apply()
        self.assertEqual(self.q("select count(*) from target"), [(2,)])

    def test_fill_guids(self):
        con = sqlite3.connect(self.db)
        con.execute("update target set guid=null")
        con.commit()
        con.close()
        self.open_profile()
        self.c.open_sync()
        win = self.c.sync_window
        win.guid_btn.invoke()
        self.assertEqual(win.guid_btn.cget("text"), "Filled 2 guids")

    def test_needs_a_profile_and_no_edits(self):
        self.c.open_sync()
        self.mb.showinfo.assert_called_with("Sync from NINA", "Pick a profile first.")
        self.open_profile()
        self.c.model.toggle(["M1"])
        self.c.open_sync()
        self.mb.showinfo.assert_called_with(
            "Sync from NINA", "Save or discard your changes first."
        )


class SettingsWindowTests(GuiCase):
    def test_disabling_a_profile_hides_it(self):
        self.open_profile()
        self.c.open_settings()
        win = self.c.settings_window
        self.assertEqual(win.tree.get_children(), ("P",))
        win._picks["P"] = False
        win.save()
        self.assertEqual(list(self.m.profile.cget("values")), [])
        self.assertFalse(config.AppConfig.load(self.cfg.path).enabled("P"))

    def test_missing_database_is_refused(self):
        self.c.open_settings()
        win = self.c.settings_window
        win.vars["scheduler_db"].set(os.path.join(self.d, "nope.sqlite"))
        win.save()
        self.assertEqual(self.mb.showerror.call_args.args[0], "Settings")
        self.assertTrue(win.top.winfo_exists())

    def test_unusable_database_rolls_the_config_back(self):
        bad = os.path.join(self.d, "bad.sqlite")
        Path(bad).write_text("not a database")
        self.c.open_settings()
        win = self.c.settings_window
        win.vars["scheduler_db"].set(bad)
        win.save()
        self.assertIn("Not applied", self.mb.showerror.call_args.args[1])
        self.assertEqual(self.cfg["scheduler_db"], self.db)

    def test_a_failed_config_save_is_reported_and_kept_in_memory(self):
        self.c.open_settings()
        win = self.c.settings_window
        win._picks["P"] = False
        with mock.patch.object(self.cfg, "save", side_effect=OSError("disk full")):
            win.save()
        self.assertIn("disk full", self.mb.showerror.call_args.args[1])
        self.assertFalse(self.cfg.enabled("P"))  # applied in memory
        self.assertFalse(win.top.winfo_exists())  # the dialog still closes

    def test_edits_block_settings(self):
        self.open_profile()
        self.c.model.toggle(["M1"])
        self.c.open_settings()
        self.assertIsNone(self.c.settings_window)


class TemplatesWindowTests(GuiCase):
    def open(self):
        self.c.open_templates()
        self.c.root.update_idletasks()
        return self.c.templates_window

    def cell(self, w, name, key):
        """(frame, variable, widget) of one template's field."""
        return w.cells[[r["name"] for r in w.edits.rows].index(name), key]

    def changed_by_save(self, w):
        before = snapshot(self.db)
        w.save_btn.invoke()
        changed = diff(before, snapshot(self.db))
        changed.pop(("db_changes", 1))
        return changed

    def test_a_typed_value_is_marked_and_save_writes_only_it(self):
        self.open_profile()
        w = self.open()
        frame, var, _ = self.cell(w, "L", "defaultexposure")
        self.assertTrue(w.save_btn.instate(["disabled"]))
        var.set("abc")
        self.assertEqual(frame.cget("bg"), ERROR_BG)
        self.assertTrue(w.save_btn.instate(["disabled"]))
        self.assertIn("Default exposure", w.status.cget("text"))
        var.set("90")
        self.assertEqual(frame.cget("bg"), EDITED_BG)
        self.assertEqual(
            self.changed_by_save(w),
            {("exposuretemplate", 1): {"defaultexposure": (60.0, 90.0)}},
        )
        self.assertEqual(self.c.model.exp["L"], 90.0)  # the main window follows
        self.assertFalse(w.edits.pending)

    def test_a_new_template_is_added_with_every_column_filled(self):
        w = self.open()  # no profile picked in the main window: the first one
        w.new_template()
        i = len(w.edits.rows) - 1
        self.assertTrue(w.save_btn.instate(["disabled"]))  # name, filter required
        w.cells[i, "name"][1].set("L HDR")
        w.cells[i, "filtername"][1].set("L")
        w.cells[i, "defaultexposure"][1].set("5")
        changed = self.changed_by_save(w)
        self.assertEqual(list(changed), [("exposuretemplate", 3)])
        row = {c: v[1] for c, v in changed["exposuretemplate", 3].items()}
        self.assertNotIn(None, row.values())
        self.assertEqual(
            (row["name"], row["profileId"], row["defaultexposure"], row["gain"]),
            ("L HDR", "P", 5.0, -1),
        )

    def test_copy_from_another_profile_stages_the_ticked_settings(self):
        con = sqlite3.connect(self.db)
        con.execute(
            "insert into exposuretemplate (profileId, name, filtername, gain, "
            "moonavoidanceenabled, moonavoidancewidth, defaultexposure) values "
            "('Other','L','L',300,1,9,10), ('Other','H','H',300,1,5,180)"
        )
        con.commit()
        con.close()
        self.open_profile()
        w = self.open()
        w.open_copy()
        self.assertEqual(w.copy_dialog.source.get(), "Other")
        self.assertFalse(w.copy_dialog.add_missing.get())  # P has templates
        w.copy_dialog.add_missing.set(True)
        w.copy_dialog.copy()  # only Moon avoidance is ticked
        self.assertEqual(self.cell(w, "L", "moonavoidancewidth")[1].get(), "9")
        self.assertEqual(self.cell(w, "L", "gain")[1].get(), "")  # camera: not ticked
        self.assertEqual([r["name"] for r in w.edits.rows], ["L", "R", "H"])
        self.assertIn("1 templates added", w.status.cget("text"))
        changed = self.changed_by_save(w)
        self.assertEqual(
            changed.pop(("exposuretemplate", 1)),
            {"moonavoidanceenabled": (None, 1), "moonavoidancewidth": (None, 9)},
        )
        ((key, cells),) = changed.items()  # nothing else but the added template
        self.assertEqual(key, ("exposuretemplate", 5))
        self.assertEqual(
            (cells["name"][1], cells["profileId"][1], cells["gain"][1]), ("H", "P", 300)
        )

    def test_a_new_profile_gets_all_templates_of_another(self):
        new_profile = PROFILE.format(f="x").replace("<Id>P<", "<Id>N<")
        with open(os.path.join(self.d, "Profiles", "N.profile"), "w") as f:
            f.write(new_profile.replace("Rig", "New rig"))
        c = self.make()  # reads the NINA profiles again
        c.open_templates()
        w = c.templates_window
        w.profile.set("New rig")
        w.switch_profile()
        self.assertEqual(w.edits.rows, [])
        w.open_copy()
        self.assertTrue(w.copy_dialog.add_missing.get())  # nothing here yet: all
        w.copy_dialog.copy()
        changed = self.changed_by_save(w)
        self.assertEqual(
            sorted(changed), [("exposuretemplate", 3), ("exposuretemplate", 4)]
        )
        rows = [{c: v[1] for c, v in cells.items()} for cells in changed.values()]
        self.assertEqual({r["profileId"] for r in rows}, {"N"})
        self.assertEqual(sorted(r["name"] for r in rows), ["L", "R"])
        self.assertNotIn(None, [v for r in rows for v in r.values()])

    def test_delete_is_staged_and_removes_only_that_template(self):
        self.open_profile()
        w = self.open()
        w.delete_buttons[0].invoke()  # L: its plan has 40 accepted frames
        self.assertFalse(w.edits.pending)
        self.assertIn("cannot be deleted", w.status.cget("text"))
        w.delete_buttons[1].invoke()  # R: no plan uses it
        self.assertEqual(self.cell(w, "R", "name")[0].cget("bg"), DELETED_BG)
        self.assertEqual(w.delete_buttons[1].cget("text"), "Undo")
        changed = self.changed_by_save(w)
        self.assertEqual(list(changed), [("exposuretemplate", 2)])
        self.assertEqual([r["name"] for r in w.edits.rows], ["L"])
        self.assertEqual(self.c.model.filters, ["L"])  # the main window follows

    def test_a_save_is_logged_line_by_line(self):
        self.open_profile()
        w = self.open()
        self.cell(w, "L", "gain")[1].set("100")
        w.delete_buttons[1].invoke()
        with self.assertLogs("nina_scheduler_ui.controller", "INFO") as logs:
            w.save_btn.invoke()
        text = " ".join(logs.output)
        self.assertIn("L: gain=100", text)
        self.assertIn("R: deleted", text)

    def test_a_failed_save_is_logged_with_its_traceback(self):
        self.open_profile()
        w = self.open()
        self.cell(w, "L", "gain")[1].set("100")
        store = self.c.model.store
        with (
            mock.patch.object(store, "save_templates", side_effect=OSError("disk")),
            self.assertLogs("nina_scheduler_ui.controller", "ERROR") as logs,
        ):
            w.save_btn.invoke()
        self.assertIn("Traceback", logs.output[0])
        self.mb.showerror.assert_called_once()
        self.assertTrue(w.edits.pending)  # the edits stay staged

    def test_wide_tables_scroll_sideways_with_the_names_in_place(self):
        self.open_profile()
        w = self.open()
        cell = self.cell(w, "L", "name")[0]
        self.assertEqual(cell.master, w.table)  # templates are in the canvas
        self.assertNotEqual(w.names.winfo_parent(), str(w.canvas))  # names are not
        region = [int(float(v)) for v in w.canvas.cget("scrollregion").split()]
        self.assertEqual(region[2], w.table.winfo_reqwidth())
        self.assertEqual(w.hbar.winfo_manager(), "grid")  # always has its place
        self.assertTrue(w.canvas.cget("xscrollcommand"))  # and follows the canvas
        shown = lambda: (w.more[-1].cget("text"), w.more[1].cget("text"))  # noqa: E731
        w._scrolled("0.0", "0.6")  # at the left end, more to the right
        self.assertEqual(shown(), ("", "▶"))
        w._scrolled("0.2", "0.8")
        self.assertEqual(shown(), ("◀", "▶"))
        w._scrolled("0.0", "1.0")  # everything fits
        self.assertEqual(shown(), ("", ""))

    def test_blank_cells_say_what_blank_means_and_text_is_left_aligned(self):
        self.open_profile()
        w = self.open()
        gain, dither = (self.cell(w, "L", k)[2] for k in ("gain", "ditherevery"))
        self.assertEqual(gain.cget("justify"), "left")
        if tk.TkVersion >= 9:  # the hint needs Tk 9
            self.assertEqual(
                (gain.cget("placeholder"), dither.cget("placeholder")),
                ("(camera)", "(project)"),
            )
        self.assertEqual(self.cell(w, "L", "gain")[1].get(), "")  # no value
        heights = [
            (w.names.rowconfigure(r)["minsize"], w.table.rowconfigure(r)["minsize"])
            for r in range(w.table.grid_size()[1])
        ]
        self.assertTrue(all(a == b and a > 0 for a, b in heights))  # rows line up

    def test_staged_count_edits_block_the_window(self):
        self.open_profile()
        self.c.model.toggle(["M1"])
        self.c.open_templates()
        self.assertIsNone(self.c.templates_window)

    def test_closing_with_unsaved_edits_asks_first(self):
        self.open_profile()
        w = self.open()
        self.cell(w, "L", "gain")[1].set("100")
        self.mb.askyesno.return_value = False
        w.close()
        self.assertTrue(w.top.winfo_exists())
        self.mb.askyesno.return_value = True
        w.close()
        self.assertFalse(w.top.winfo_exists())

    def test_enter_moves_down_the_template(self):
        self.open_profile()
        w = self.open()
        with mock.patch.object(
            self.cell(w, "L", "filtername")[2], "focus_set"
        ) as focus:
            w._focus_below(0, "name")
        focus.assert_called_once()


if __name__ == "__main__":
    unittest.main()
