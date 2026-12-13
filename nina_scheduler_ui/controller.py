"""AppController: owns the hidden Tk root, the model and the windows."""

import logging
import os
import tkinter as tk
from tkinter import filedialog, messagebox

from nina_scheduler_ui import config, dpi
from nina_scheduler_ui import nina_targets as nt
from nina_scheduler_ui import store as st
from nina_scheduler_ui.main_window import MainWindow
from nina_scheduler_ui.model import TargetModel
from nina_scheduler_ui.settings_window import SettingsWindow
from nina_scheduler_ui.sync_window import SyncWindow
from nina_scheduler_ui.templates_window import TemplatesWindow

logger = logging.getLogger(__name__)
PATH_KEYS = ("scheduler_db", "nina_profiles_dir")


class AppController:
    def __init__(
        self,
        store,
        cfg,
        *,
        state_path=config.DEFAULT_STATE_PATH,
        dryrun=False,
        dpi_scale=None,
        root=None,
        _utest=False,
    ):
        self.cfg, self.state_path = cfg, state_path
        self.dryrun, self._utest = dryrun, _utest
        self.root = root or tk.Tk()  # tests share one root
        self.root.report_callback_exception = self._report_exception
        self.dpi_scale = dpi.apply_dpi_scaling(self.root, override=dpi_scale)
        self.root.withdraw()  # only the Toplevel windows are shown
        saved = config.load_state(state_path)
        self.model = TargetModel(
            store,
            sort_key=saved.get("sort_key"),
            sort_rev=saved.get("sort_rev", False),
            plans_only=saved.get("plans_only", False),
            show_inactive=saved.get("show_inactive", False),
        )
        self.saved_profile = saved.get("profile")
        self.main = MainWindow(
            self.root, self, self.model, dpi_scale=self.dpi_scale, saved=saved
        )
        if _utest:
            self.main.top.withdraw()  # tests never show a window
        self.sync_window = None
        self.settings_window = None
        self.templates_window = None
        label = self.model.label_of(self.saved_profile)
        if label:
            self.main.profile.set(label)
            self.switch_profile(label)

    @staticmethod
    def _report_exception(exc_type, exc, tb):
        logger.critical(
            "uncaught exception in a callback", exc_info=(exc_type, exc, tb)
        )

    def run(self):
        try:
            self.root.mainloop()
        finally:
            self.root.destroy()
            self.model.store.close()

    # ---- main window actions ---------------------------------------------
    def close(self):
        if self.model.has_pending and not messagebox.askyesno(
            "Unsaved changes", "Close and discard unsaved changes?"
        ):
            return
        self.save_state()
        self.main.top.destroy()
        self.root.quit()  # ends the mainloop; run() then destroys the root

    def save_state(self):
        state = {
            **self.model.view_state(),
            "geometry": self.main.geometry(),
            "profile": self.model.profile_id or self.saved_profile,
        }
        try:
            config.write_json(self.state_path, state, dryrun=self.dryrun)
        except OSError:
            logger.warning("could not save the window state", exc_info=True)

    def switch_profile(self, label):
        m = self.model
        if m.has_pending and not messagebox.askyesno(
            "Unsaved changes", "Discard unsaved changes?"
        ):
            self.main.profile.set(m.label_of(m.profile_id))
            return
        m.load_profile(m.profile_for(label))
        self.main.refresh()

    def reload(self):
        """Re-read targets, plans and templates from the scheduler database."""
        m = self.model
        if m.profile_id is None:
            return
        if m.has_pending and not messagebox.askyesno(
            "Unsaved changes", "Reloading discards unsaved changes. Continue?"
        ):
            return
        m.reload()
        self.main.reset_form()
        self.main.refresh()
        self.main.set_status("reloaded from the database")

    def discard(self):
        self.model.discard()
        self.main.reset_form()
        self.main.refresh()

    def save(self):
        if not self.model.has_pending:
            return
        try:
            written = self.model.save()
        except Exception as e:
            logger.exception("saving failed, nothing written")
            messagebox.showerror("Save failed, nothing written", str(e))
            return
        self._log_written("saved", written)
        self.main.reset_form()
        self.main.refresh()
        if self.dryrun:
            self.main.set_status(f"dry run, nothing written ({len(written)} changes)")
        else:
            self.main.set_status(f"saved {len(written)} changes")

    def _log_written(self, what, lines):
        """Record what a write changed; a dry run has logged its own line."""
        if not self.dryrun:
            for line in lines:
                logger.info("%s %s", what, line)

    # ---- NINA sync -------------------------------------------------------
    def _nina_profile(self):
        """The NINA profile to sync from; asks for the folder when it is not found."""
        prof = nt.discover(self.cfg["nina_profiles_dir"]).get(self.model.profile_id)
        if prof is not None and prof["folder"] and os.path.isdir(prof["folder"]):
            return prof
        if prof is None:
            why = "No NINA profile file for this profile was found"
        else:
            why = f"The targets folder does not exist: {prof['folder']}"
        if not messagebox.askyesno(
            "Sync from NINA", f"{why}. Pick the saved-targets folder yourself?"
        ):
            return None
        folder = filedialog.askdirectory(
            title="NINA saved targets folder (the Targets folder)", mustexist=True
        )
        if not folder:
            return None
        name = os.path.basename(os.path.dirname(folder)) or "chosen folder"
        return {"name": name, **nt.load_folder(folder)}

    def open_sync(self):
        """Compare NINA's saved targets for this profile with the scheduler."""
        m = self.model
        if m.profile_id is None:
            messagebox.showinfo("Sync from NINA", "Pick a profile first.")
            return
        if m.has_pending:
            messagebox.showinfo("Sync from NINA", "Save or discard your changes first.")
            return
        prof = self._nina_profile()
        if prof is None:
            return
        self.sync_window = SyncWindow(
            self.main.top,
            self,
            prof=prof,
            plan=m.store.sync_plan(m.profile_id, prof["targets"]),
            missing=m.store.missing_guids(),
            dpi_scale=self.dpi_scale,
            _utest=self._utest,
        )

    def apply_sync(self, *, parent, create, update, deactivate):
        """Apply the ticked changes; False (and a message) when nothing was written."""
        m = self.model
        try:
            written = m.store.apply_sync(
                m.profile_id, create=create, update=update, deactivate=deactivate
            )
        except Exception as e:
            logger.exception("sync failed, nothing written")
            messagebox.showerror("Sync failed, nothing written", str(e), parent=parent)
            return False
        self._log_written("synced", written)
        self.main.reset_form()
        m.reload()
        self.main.refresh()
        self.main.set_status(
            f"synced: {len(create)} new, {len(update)} moved, "
            f"{len(deactivate)} made inactive"
        )
        return True

    def fill_guids(self, *, parent):
        """Number of guids filled, or None when declined or failed."""
        store = self.model.store
        if not messagebox.askyesno(
            "Fill missing guids",
            f"{sum(store.missing_guids().values())} rows have no guid. Continue?",
            parent=parent,
        ):
            return None
        try:
            filled = store.backfill_guids()
        except Exception as e:
            logger.exception("filling guids failed, nothing written")
            messagebox.showerror("Failed, nothing written", str(e), parent=parent)
            return None
        self._log_written("filled", [f"{filled} missing guids"])
        return filled

    # ---- exposure templates ----------------------------------------------
    def open_templates(self):
        if self.model.has_pending:
            messagebox.showinfo("Templates", "Save or discard your changes first.")
            return
        profiles = self.template_profiles()
        if not profiles:
            messagebox.showinfo("Templates", "No profile is known yet.")
            return
        self.templates_window = TemplatesWindow(
            self.main.top,
            self,
            profiles=profiles,
            profile_id=self.model.profile_id,
            dpi_scale=self.dpi_scale,
            _utest=self._utest,
        )

    def template_profiles(self):
        return self.model.store.template_profiles()

    def load_templates(self, profile_id):
        """(templates as stored, NINA's filter wheel names) of a profile."""
        store = self.model.store
        return store.templates(profile_id), store.wheel_filters(profile_id)

    def save_templates(self, *, parent, profile_id, updates, new, delete=()):
        """Write the template changes; a line for the status bar, or None (and a
        message) when nothing was written."""
        try:
            written = self.model.store.save_templates(profile_id, updates, new, delete)
        except Exception as e:
            logger.exception("saving exposure templates failed, nothing written")
            messagebox.showerror("Save failed, nothing written", str(e), parent=parent)
            return None
        self._log_written("exposure template", written)
        self.main.reset_form()  # names and exposure lengths may have changed
        self.model.reload()
        if self.model.profile_id is not None:
            self.main.refresh()
        if self.dryrun:
            return f"dry run, nothing written ({len(written)} changes)"
        return (
            f"saved: {len(updates)} templates changed, {len(new)} added, "
            f"{len(delete)} deleted"
        )

    def confirm(self, title, text, *, parent):
        return messagebox.askyesno(title, text, parent=parent)

    # ---- settings --------------------------------------------------------
    def open_settings(self):
        if self.model.has_pending:
            messagebox.showinfo("Settings", "Save or discard your changes first.")
            return
        self.settings_window = SettingsWindow(
            self.main.top,
            self,
            cfg=self.cfg,
            profiles=self.model.store.all_profiles(),
            dpi_scale=self.dpi_scale,
            _utest=self._utest,
        )

    def apply_settings(self, *, parent, scheduler_db, nina_profiles_dir, picks):
        """Apply and save the settings; False (and a message) when they do not work."""
        cfg = self.cfg
        if not os.path.isfile(scheduler_db):
            messagebox.showerror(
                "Settings",
                f"Scheduler database not found: {scheduler_db}",
                parent=parent,
            )
            return False
        old = {k: cfg[k] for k in PATH_KEYS}
        old_profiles = {k: dict(v) for k, v in cfg["profiles"].items()}
        cfg["scheduler_db"], cfg["nina_profiles_dir"] = scheduler_db, nina_profiles_dir
        for pid, on in picks.items():
            if on != cfg.enabled(pid):
                cfg.set_enabled(pid, on)
        try:
            self.reopen()
        except (OSError, RuntimeError, ValueError) as e:
            for k, v in old.items():
                cfg[k] = v
            cfg["profiles"] = old_profiles
            messagebox.showerror("Settings", f"Not applied: {e}", parent=parent)
            return False
        try:
            cfg.save()
        except OSError as e:  # the settings stay applied in memory
            messagebox.showerror(
                "Settings", f"Applied, but not saved to {cfg.path}: {e}", parent=parent
            )
        return True

    def reopen(self):
        """Open the scheduler DB named in the config and rebuild the profile list.
        Raises before changing anything if the database cannot be opened."""
        m = self.model
        new = open_store(self.cfg, dryrun=self.dryrun)
        m.store.close()
        previous = m.profile_id
        m.reopen(new)
        self.main.reset_form()
        self.main.set_profiles(m.labels)
        self.main.clear()
        match = m.label_of(previous)
        if match:
            self.main.profile.set(match)
            self.switch_profile(match)
        else:
            self.main.set_status("settings applied; pick a profile")


class VersionDeclined(RuntimeError):
    """The user chose not to use a scheduler database of an unverified version."""


def open_store(cfg, *, dryrun=False):
    """The scheduler store named in the config. A schema version the developers have
    not verified, with all the structure the app needs, is used only if the user
    agrees; the answer is remembered in the config. Anything else raises."""
    try:
        return st.Store(cfg["scheduler_db"], settings=cfg, dryrun=dryrun)
    except st.NewSchemaVersion as e:
        text = (
            f"The scheduler database has schema version {e.version}; this app is "
            f"verified with {sorted(st.KNOWN_USER_VERSIONS)}. It has every table and "
            "column the app uses, so it will probably work, but it has not been "
            "tested.\n\nUse it? If you choose No the app does not open it."
        )
        if not _ask_yes_no("New scheduler database version", text):
            raise VersionDeclined(f"schema version {e.version} not accepted") from e
        cfg.accept_version(e.version)
        return st.Store(cfg["scheduler_db"], settings=cfg, dryrun=dryrun)


def _ask_yes_no(title, text):
    """A question before the main window exists (or beside it)."""
    created = tk._default_root is None  # before tk.Tk(), which sets it
    root = tk._default_root or tk.Tk()
    if created:
        root.withdraw()
    try:
        return messagebox.askyesno(title, text)
    finally:
        if created:
            root.destroy()


def report_error(title, text):
    """Show an error before the main window exists."""
    root = tk.Tk()
    root.withdraw()
    messagebox.showerror(title, text)
    root.destroy()
