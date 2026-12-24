"""Data layer for the scheduler UI: read target rows, apply edits.

No UI code, stdlib only."""

import collections
import logging
import sqlite3
import time
import uuid
from pathlib import Path

from nina_scheduler_ui import log, templates
from nina_scheduler_ui.nina_targets import nina_profiles, norm, split_panel

logger = logging.getLogger(__name__)
KNOWN_USER_VERSIONS = {23}  # schema versions verified by the developers
# The tables and columns the app reads or writes; a database without all of them
# cannot be used whatever its version says.
REQUIRED_COLUMNS = {
    "project": "id profileid name state priority createdate activedate inactivedate "
    "ismosaic guid",
    "target": "id name active ra dec epochcode rotation roi projectid guid",
    "exposureplan": "id profileid exposure desired acquired accepted targetid "
    "exposuretemplateid enabled guid",
    "exposuretemplate": "id profileid guid " + " ".join(templates.COLUMNS),
    "ruleweight": "name weight projectid",
}


# Optional: only read when a plan is deleted, and absent before schema version 17.
PLAN_ORDER_TABLES = ("overrideexposureorderitem", "filtercadenceitem")


class NewSchemaVersion(RuntimeError):
    """A schema version the developers have not verified, with every table and
    column the app needs: usable if the user accepts it."""

    def __init__(self, version):
        super().__init__(f"scheduler DB user_version {version} is not verified")
        self.version = version


# Rule weights every project gets (the values the existing projects carry;
# the plugin stores them x100)
WEIGHTS = (
    ("Meridian Window Priority", 75),
    ("Mosaic Completion", 0),
    ("Percent Complete", 20),
    ("Project Priority", 100),
    ("Setting Soonest", 50),
    ("Target Switch Penalty", 33),
    ("Meridian Flip Penalty", 0),
    ("Smart Exposure Order", 0),
)
GUID_TABLES = (
    "project",
    "target",
    "exposureplan",
    "exposuretemplate",
    "acquiredimage",
    "profilepreference",
)
DEFAULT_STATES = (0, 1)  # draft, active; inactive (2) and closed (3) are not listed
STATES_SQL = ",".join(map(str, DEFAULT_STATES))
NEW_PROJECT = {
    "minimumtime": 30,
    "minimumaltitude": 0,
    "usecustomhorizon": 1,
    "horizonoffset": 0,
    "meridianwindow": 0,
    "filterswitchfrequency": 0,
    "enablegrader": 0,
    "ditherevery": 0,
}  # used only when a profile has no project to copy
NEW_TARGET = {"active": 1, "epochcode": 2, "roi": 100}


def _moved(have, found):
    """True when NINA's coordinates differ from the scheduler's."""
    return any(abs((have[a] or 0) - found[a]) > 1e-6 for a in ("ra", "dec", "rotation"))


class Store:
    def __init__(self, db_path, *, settings=None, dryrun=False):
        self.dryrun = (
            dryrun  # True: every write is logged as "[DRYRUN] Would ..." and skipped
        )
        self.db_path = Path(db_path)
        if not self.db_path.is_file():  # sqlite would silently create an empty DB
            raise FileNotFoundError(f"scheduler DB not found: {self.db_path}")
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        try:
            v = self.conn.execute("pragma user_version").fetchone()[0]
        except sqlite3.DatabaseError as e:  # not an SQLite file
            self.conn.close()
            raise RuntimeError(f"cannot read scheduler DB {self.db_path}: {e}") from e
        accepted = set(settings["accepted_schema_versions"]) if settings else set()
        missing = self.missing_structure()
        if missing:
            self.conn.close()
            raise RuntimeError(
                f"scheduler DB (user_version {v}) lacks what this app needs: "
                + ", ".join(missing)
            )
        if v not in KNOWN_USER_VERSIONS | accepted:
            self.conn.close()
            raise NewSchemaVersion(v)
        # AppConfig, or None (only the profile enable switch and NINA names need it)
        self.settings = settings
        self.nina = nina_profiles(settings["nina_profiles_dir"]) if settings else {}

    # ---- reading -------------------------------------------------------
    def label(self, pid):
        """Profile name: the NINA profile's name, else the id."""
        return self.nina.get(pid, {}).get("name") or pid

    def close(self):
        self.conn.close()

    def missing_structure(self):
        """'table.column' for everything in REQUIRED_COLUMNS the database lacks."""
        out = []
        for table, cols in REQUIRED_COLUMNS.items():
            have = {
                r[1].lower() for r in self.conn.execute(f"pragma table_info({table})")
            }
            out += [f"{table}.{c}" for c in cols.split() if c not in have]
        return out

    def profiles(self):
        """[(profile_id, label)] for enabled profiles that have projects, sorted by
        label. Equal labels get the id appended."""
        return self._labelled(
            r[0] for r in self.conn.execute("select distinct profileid from project")
        )

    def template_profiles(self):
        """[(profile_id, label, number of templates)] for every enabled profile the
        scheduler DB or NINA knows. Profiles without templates are included: a new
        NINA profile can be given its templates here."""
        count = dict(
            self.conn.execute(
                "select profileid, count(*) from exposuretemplate group by profileid"
            )
        )
        ids = [i for i, _, _, _ in self.all_profiles()]
        return [(i, label, count.get(i, 0)) for i, label in self._labelled(ids)]

    def _labelled(self, ids):
        """[(id, label)] for the enabled ones, sorted by label; equal labels get
        the start of the id appended."""
        pairs = [
            (i, self.label(i))
            for i in ids
            if not self.settings or self.settings.enabled(i)
        ]
        count = collections.Counter(label for _, label in pairs)
        return sorted(
            (
                (i, label if count[label] == 1 else f"{label} ({i[:8]})")
                for i, label in pairs
            ),
            key=lambda x: x[1].casefold(),
        )

    def all_profiles(self):
        """Every profile id known to the scheduler DB or NINA, enabled or not:
        [(id, label, in_db, in_nina)]."""
        db = {
            r[0]
            for r in self.conn.execute(
                "select profileid from project "
                "union select profileid from exposuretemplate"
            )
        }
        return sorted(
            ((i, self.label(i), i in db, i in self.nina) for i in db | set(self.nina)),
            key=lambda x: x[1].casefold(),
        )

    def templates(self, profile_id):
        """The profile's exposure templates as [{column (lower case): value}], in
        the order they were created, which is how the plugin lists them. Each also
        has `plans` (exposure plans that use it) and `with_frames` (those of them
        with frames acquired or accepted)."""
        used = "from exposureplan ep where ep.exposuretemplateid=et.id"
        return [
            {k.lower(): r[k] for k in r.keys()}
            for r in self.conn.execute(
                f"select et.*, (select count(*) {used}) plans, (select count(*) "
                f"{used} and (ep.acquired>0 or ep.accepted>0)) with_frames "
                "from exposuretemplate et where et.profileid=? order by et.id",
                (profile_id,),
            )
        ]

    def wheel_filters(self, profile_id):
        """Filter names of the profile's filter wheel in NINA; [] when unknown."""
        return self.nina.get(profile_id, {}).get("filters", [])

    def filters(self, profile_id):
        """Exposure template names of a profile, in template order."""
        return [
            r[0]
            for r in self.conn.execute(
                "select name from exposuretemplate where profileid=? order by id",
                (profile_id,),
            )
        ]

    def exposures(self, profile_id):
        return {
            r[0]: r[1]
            for r in self.conn.execute(
                "select name, defaultexposure from exposuretemplate where profileid=?",
                (profile_id,),
            )
        }

    def rows(self, profile_id, *, show_hidden=False):
        """One row per target name in the draft/active projects:
        dict(name, hidden, priority, cells={template: (desired, accepted, exposure_s)}).
        """
        q = f"""select p.priority, t.name tname, t.active, et.name fname,
                       ep.desired, ep.accepted, et.defaultexposure
                from project p join target t on t.projectid=p.id
                left join exposureplan ep on ep.targetid=t.id and ep.exposure<0
                left join exposuretemplate et on et.id=ep.exposureTemplateId
                where p.profileid=? and p.state in ({STATES_SQL})
                order by t.name collate nocase"""
        out = {}
        for r in self.conn.execute(q, (profile_id,)):
            row = out.setdefault(
                r["tname"],
                {
                    "name": r["tname"],
                    "hidden": True,
                    "priority": r["priority"],
                    "cells": {},
                },
            )
            row["hidden"] = row["hidden"] and not r["active"]
            row["priority"] = max(row["priority"], r["priority"])
            if r["fname"]:
                row["cells"][r["fname"]] = (
                    r["desired"] or 0,
                    r["accepted"] or 0,
                    r["defaultexposure"],
                )
        return [r for r in out.values() if show_hidden or not r["hidden"]]

    def _target_ids(self, profile_id, match, *, listed=False):
        """Ids of the profile's targets whose name satisfies match(name): in any
        project, or with `listed` only in the draft/active projects the UI shows."""
        states = f" and p.state in ({STATES_SQL})" if listed else ""
        return [
            r[0]
            for r in self.conn.execute(
                "select t.id, t.name from target t "
                f"join project p on p.id=t.projectid where p.profileid=?{states}",
                (profile_id,),
            )
            if match(r[1])
        ]

    def plan_target(self, profile_id, name, filter_name):
        """(target_id, template_id) for this target and filter template.

        One project per target: the target is found by name among the profile's
        draft/active projects; ValueError if it is missing or ambiguous.
        """
        ids = [
            r[0]
            for r in self.conn.execute(
                "select t.id from target t join project p on p.id=t.projectid "
                "where p.profileid=? and t.name=? "
                f"and p.state in ({STATES_SQL})",
                (profile_id, name),
            )
        ]
        tpl = self.conn.execute(
            "select id from exposuretemplate where profileid=? and name=?",
            (profile_id, filter_name),
        ).fetchall()
        if len(ids) != 1:
            raise ValueError(
                f"{name}: {len(ids)} draft/active projects hold a target with "
                "this name, expected 1"
            )
        if len(tpl) != 1:
            raise ValueError(f"exposure template {filter_name} is missing or ambiguous")
        return ids[0], tpl[0][0]

    # ---- writing -------------------------------------------------------
    def _transaction(self, work):
        """Run work() and commit, bumping the change counter in db_changes; roll
        everything back on any error."""
        c = self.conn
        start = c.total_changes
        try:
            result = work()
            if c.total_changes > start:
                c.execute(
                    "create table if not exists db_changes "
                    "(id integer primary key, change_count integer default 0)"
                )
                c.execute(
                    "insert into db_changes (id, change_count) values (1, 1) "
                    "on conflict (id) do update set change_count = change_count + 1"
                )
            c.commit()
            return result
        except Exception:
            c.rollback()
            raise

    def apply(self, profile_id, changes):
        """changes: {target_name: {"hidden": bool?, "counts": {template: int}}}.
        One transaction.
        Returns list of human-readable lines describing what was written."""
        if not changes:
            return []
        if self.dryrun:
            return [log.dryrun(logger, f"write {n}: {ch}") for n, ch in changes.items()]
        return self._transaction(lambda: self._apply(profile_id, changes))

    def _apply(self, profile_id, changes):
        log = []
        # The plugin works through a target's plans in the order they were created
        # (plan Id), so new plans follow the template order, not the typing order.
        order = {name: i for i, name in enumerate(self.filters(profile_id))}
        for name, ch in changes.items():
            # only what the list shows: a same-named target in an inactive or
            # closed project is not this one
            ids = self._target_ids(profile_id, lambda n: n == name, listed=True)
            if not ids:
                raise ValueError(f"target '{name}' not found in profile")
            if "hidden" in ch:
                self._set_active(name, ids, ch["hidden"], log)
            counts = ch.get("counts", {})
            for fname in sorted(counts, key=lambda f: order.get(f, len(order))):
                self._set_count(profile_id, name, fname, int(counts[fname]), log)
        return log

    def _set_active(self, name, ids, hidden, log):
        self.conn.executemany(
            "update target set active=? where id=?",
            [(0 if hidden else 1, i) for i in ids],
        )
        log.append(f"{name}: {'hidden' if hidden else 'shown'}")

    def _set_count(self, profile_id, name, fname, count, log):
        """Set one plan's desired count: update it, or create it when there is none."""
        c = self.conn
        if count < 0:
            raise ValueError(f"{name}/{fname}: negative count")
        if count > templates.MAX_INT:  # the plugin reads it into a 32-bit integer
            raise ValueError(f"{name}/{fname}: count above {templates.MAX_INT}")
        tid, tpl_id = self.plan_target(profile_id, name, fname)
        ep = c.execute(
            "select id, desired from exposureplan "
            "where targetid=? and exposureTemplateId=? and exposure<0",
            (tid, tpl_id),
        ).fetchall()
        if len(ep) > 1:
            raise ValueError(
                f"{name}/{fname}: {len(ep)} default-exposure plans, expected 0 or 1"
            )
        if ep and ep[0][1] != count:
            c.execute("update exposureplan set desired=? where id=?", (count, ep[0][0]))
            log.append(f"{name}/{fname}: {ep[0][1]} -> {count}")
        elif not ep and count > 0:
            c.execute(
                """insert into exposureplan (profileid, exposure, desired, acquired,
                       accepted, targetid, exposureTemplateId, enabled, guid)
                   values (?, -1, ?, 0, 0, ?, ?, 1, ?)""",
                (profile_id, count, tid, tpl_id, str(uuid.uuid4())),
            )
            log.append(f"{name}/{fname}: new plan {count}")

    # ---- exposure templates ----------------------------------------------
    def save_templates(self, profile_id, updates, new, delete=()):
        """updates: {template id: {column: value}}; new: [{column: value}] with a
        value for every column in templates.COLUMNS; delete: template ids.
        One transaction. Returns lines describing what was written."""
        if not updates and not new and not delete:
            return []
        if self.dryrun:
            what = (
                f"update {len(updates)}, add {len(new)} and delete {len(delete)} "
                "exposure templates"
            )
            return [log.dryrun(logger, what)]

        def work():
            lines = self._save_templates(profile_id, updates, new)
            return lines + [self._delete_template(profile_id, t) for t in delete]

        return self._transaction(work)

    def _delete_template(self, profile_id, tid):
        """Delete a template and the exposure plans that use it. Refused when one
        of those plans has frames: they are the record of what was taken."""
        c = self.conn
        owner = c.execute(
            "select name from exposuretemplate where id=? and profileid=?",
            (tid, profile_id),
        ).fetchone()
        if owner is None:
            raise ValueError(f"exposure template {tid} is not in this profile")
        plans = c.execute(
            "select targetid, acquired, accepted from exposureplan "
            "where exposuretemplateid=?",
            (tid,),
        ).fetchall()
        if any(p["acquired"] or p["accepted"] for p in plans):
            raise ValueError(
                f"{owner[0]}: exposure plans that use it have frames; not deleted"
            )
        # These rows point at a target's plans by position, so all of the target's
        # go when one of its plans goes. The plugin does exactly that when it deletes
        # a plan: SchedulerDatabaseContext.DeleteExposurePlan (plugin 5.9.6.1) calls
        # ClearExistingOverrideExposureOrders and ClearExistingFilterCadences for
        # the target first.
        tables = {r[0] for r in c.execute("select name from sqlite_master")}
        for table in set(PLAN_ORDER_TABLES) & tables:
            c.executemany(
                f"delete from {table} where targetid=?",
                {(p["targetid"],) for p in plans},
            )
        c.execute("delete from exposureplan where exposuretemplateid=?", (tid,))
        c.execute("delete from exposuretemplate where id=?", (tid,))
        return f"{owner[0]}: deleted with {len(plans)} empty exposure plans"

    def _save_templates(self, profile_id, updates, new):
        c, lines = self.conn, []
        for tid, cells in updates.items():
            if not set(cells) <= set(templates.COLUMNS):
                raise ValueError(f"not template columns: {sorted(cells)}")
            owner = c.execute(
                "select name from exposuretemplate where id=? and profileid=?",
                (tid, profile_id),
            ).fetchone()
            if owner is None:
                raise ValueError(f"exposure template {tid} is not in this profile")
            assign = ", ".join(f'"{k}"=?' for k in cells)
            c.execute(
                f"update exposuretemplate set {assign} where id=?",
                (*cells.values(), tid),
            )
            changed = ", ".join(f"{k}={v}" for k, v in cells.items())
            lines.append(f"{owner[0]}: {changed}")
        # Every column gets a value: the plugin cannot load a template with a null
        # in a numeric column.
        columns = ("profileid", "guid", *templates.COLUMNS)
        names = ", ".join(f'"{k}"' for k in columns)
        marks = ", ".join("?" * len(columns))
        for row in new:
            values = [row[k] for k in templates.COLUMNS]
            c.execute(
                f"insert into exposuretemplate ({names}) values ({marks})",
                (profile_id, str(uuid.uuid4()), *values),
            )
            lines.append(f"{row['name']}: new template")
        return lines

    # ---- NINA sync -------------------------------------------------------
    def _existing_targets(self, profile_id):
        """The profile's targets by normalised name (any project state)."""
        have = collections.defaultdict(list)
        for r in self.conn.execute(
            """select t.name, t.ra, t.dec, t.rotation, t.active, p.state
               from target t join project p on p.id=t.projectid
               where p.profileid=?""",
            (profile_id,),
        ):
            have[norm(r["name"])].append(r)
        return have

    @staticmethod
    def _gone(have, seen):
        """Names of active, default-state targets NINA no longer lists."""
        return sorted(
            {
                r["name"]
                for k, rs in have.items()
                if k not in seen
                for r in rs
                if r["active"] and r["state"] in DEFAULT_STATES
            }
        )

    def sync_plan(self, profile_id, found):
        """Compare NINA's saved targets with the scheduler.
        Returns dict(new, changed, gone)."""
        have = self._existing_targets(profile_id)
        seen, new, changed = set(), [], []
        for t in found:
            k = norm(t["name"])
            if k in seen:
                continue
            seen.add(k)
            if k not in have:
                new.append(t)
            elif _moved(have[k][0], t):
                h = have[k][0]
                changed.append(
                    {**t, "old": (h["ra"] or 0, h["dec"] or 0, h["rotation"] or 0)}
                )
        return {"new": new, "changed": changed, "gone": self._gone(have, seen)}

    def apply_sync(self, profile_id, *, create=(), update=(), deactivate=()):
        """Create targets (one project per target name, created active; mosaic panels
        share one), update coordinates, deactivate named targets."""
        if self.dryrun:
            what = (
                f"sync {len(create)} new, {len(update)} moved, "
                f"{len(deactivate)} inactive"
            )
            return [log.dryrun(logger, what)]
        return self._transaction(
            lambda: self._apply_sync(profile_id, create, update, deactivate)
        )

    def _apply_sync(self, profile_id, create, update, deactivate):
        c, log, now = self.conn, [], int(time.time())
        for t in create:
            base, panel = split_panel(t["name"])
            # a draft/active project only: a target added to an inactive or
            # closed one would never be scheduled or listed
            p = c.execute(
                "select id from project where profileid=? and name=? "
                f"and state in ({STATES_SQL}) order by id",
                (profile_id, base),
            ).fetchone()
            if p is None:
                pid = self._new_project(profile_id, base, bool(panel), now)
                log.append(f"project {base}")
            else:
                pid = p[0]
            if not c.execute(
                "select 1 from target where projectid=? and name=?", (pid, t["name"])
            ).fetchone():
                c.execute(
                    "insert into target (name, active, ra, dec, epochcode, rotation, "
                    "roi, projectid, guid) values (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        t["name"],
                        NEW_TARGET["active"],
                        t["ra"],
                        t["dec"],
                        NEW_TARGET["epochcode"],
                        t["rotation"],
                        NEW_TARGET["roi"],
                        pid,
                        str(uuid.uuid4()),
                    ),
                )
            log.append(f"new target {t['name']}")
        for t in update:
            ids = self._target_ids(profile_id, lambda n: norm(n) == norm(t["name"]))
            c.executemany(
                "update target set ra=?, dec=?, rotation=? where id=?",
                [(t["ra"], t["dec"], t["rotation"], i) for i in ids],
            )
            log.append(f"coordinates {t['name']}")
        for name in deactivate:
            c.executemany(
                "update target set active=0 where id=?",
                [
                    (i,)
                    for i in self._target_ids(
                        profile_id, lambda n: n == name, listed=True
                    )
                ],
            )
            log.append(f"inactive {name}")
        return log

    def _new_project(self, profile_id, name, mosaic, now):
        """Insert a project (state Active, priority 0) copying the most recent project
        of this profile, else defaults."""
        c = self.conn
        sib = c.execute(
            "select * from project where profileid=? order by id desc limit 1",
            (profile_id,),
        ).fetchone()
        row = (
            {k: v for k, v in dict(sib).items() if k.lower() != "id"}
            if sib
            else dict(NEW_PROJECT)
        )
        row.update(
            profileId=profile_id,
            name=name,
            state=1,
            priority=0,
            createdate=now,
            activedate=None,
            inactivedate=None,
            isMosaic=int(mosaic),
            guid=str(uuid.uuid4()),
        )
        cols = list(row)
        cur = c.execute(
            f"insert into project ({','.join(cols)}) "
            f"values ({','.join('?' * len(cols))})",
            [row[k] for k in cols],
        )
        c.executemany(
            "insert into ruleweight (name, weight, projectid) values (?, ?, ?)",
            [(w, v, cur.lastrowid) for w, v in WEIGHTS],
        )
        return cur.lastrowid

    # ---- guids -----------------------------------------------------------
    def missing_guids(self):
        out = {}
        for t in GUID_TABLES:
            try:
                n = self.conn.execute(
                    f"select count(*) from {t} where guid is null or guid=''"
                ).fetchone()[0]
            except sqlite3.OperationalError:
                continue  # table or column absent in this schema version
            if n:
                out[t] = n
        return out

    def backfill_guids(self):
        """Give every row with an empty guid a new one (what the plugin's own
        migration did once, at schema 22)."""
        todo = self.missing_guids()
        if todo and self.dryrun:
            log.dryrun(logger, f"fill {sum(todo.values())} missing guids")
            return 0
        return (
            self._transaction(lambda: sum(self._fill(t) for t in todo)) if todo else 0
        )

    def _fill(self, table):
        c = self.conn
        ids = [
            r[0]
            for r in c.execute(f"select Id from {table} where guid is null or guid=''")
        ]
        c.executemany(
            f"update {table} set guid=? where Id=?",
            [(str(uuid.uuid4()), i) for i in ids],
        )
        return len(ids)
