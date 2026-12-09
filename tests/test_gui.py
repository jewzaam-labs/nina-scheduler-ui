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

DB = """
create table project (Id integer primary key, profileId text, name text, state
  integer, priority integer,
  createdate integer, activedate integer, inactivedate integer, ditherevery integer,
  isMosaic integer default 0, guid text);
create table target (Id integer primary key, name text, active integer, projectid
  integer, ra real, dec real,
  epochcode integer, rotation real, roi real, guid text);
create table exposuretemplate (Id integer primary key, profileId text, name text,
  filtername text, defaultexposure real, guid text);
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
insert into exposuretemplate (Id,profileId,name,defaultexposure,guid) values
  (1,'P','L',60,'e1'),(2,'P','R',120,'e2');
insert into exposureplan
  (Id,profileId,exposure,desired,accepted,targetid,exposureTemplateId,guid)
  values (1,'P',-1,100,40,1,1,'x1');
"""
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
        labels = [file_menu.entrycget(i, "label") for i in range(3)]
        self.assertEqual(labels, ["Reload", "Sync from NINA…", "Settings…"])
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


if __name__ == "__main__":
    unittest.main()
