"""Data layer for the scheduler UI: read target rows, apply edits. No UI code, stdlib only."""
import json
import shutil
import sqlite3
import time
import uuid
from pathlib import Path

from nina_targets import norm, split_panel

KNOWN_USER_VERSIONS = {23}  # verified schema; anything else needs force=True
# Rule weights every project gets (the values your existing projects carry; the plugin stores them x100)
WEIGHTS = (("Meridian Window Priority", 75), ("Mosaic Completion", 0), ("Percent Complete", 20), ("Project Priority", 100),
           ("Setting Soonest", 50), ("Target Switch Penalty", 33), ("Meridian Flip Penalty", 0), ("Smart Exposure Order", 0))
GUID_TABLES = ("project", "target", "exposureplan", "exposuretemplate", "acquiredimage", "profilepreference")
DEFAULT_STATES = (0, 1)     # draft, active; 2/3 are your processing stages


class Store:
    def __init__(self, db_path, config_path=None, force=False):
        self.db_path = Path(db_path)
        if not self.db_path.is_file():  # sqlite would silently create an empty DB
            raise FileNotFoundError(f"scheduler DB not found: {self.db_path}")
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        v = self.conn.execute("pragma user_version").fetchone()[0]
        if v not in KNOWN_USER_VERSIONS and not force:
            raise RuntimeError(f"scheduler DB user_version {v} not verified (expected {sorted(KNOWN_USER_VERSIONS)})")
        self.config, self.defaults = {}, {}
        if config_path and Path(config_path).is_file():
            with open(config_path, encoding="utf-8") as f:
                cfg = json.load(f)
            self.config = {p["profile_id"]: p for p in cfg.get("profiles", [])}
            self.defaults = cfg.get("scheduler", {})

    # ---- reading -------------------------------------------------------
    def profiles(self):
        """[(profile_id, label)] for profiles that have projects."""
        ids = [r[0] for r in self.conn.execute("select distinct profileid from project order by 1")]
        return [(i, self.config.get(i, {}).get("profile_name", i)) for i in sorted(ids, key=lambda i: self.config.get(i, {}).get("profile_name", i))]

    def filters(self, profile_id):
        """Filter names in display order (config filter_order, else template order)."""
        names = [r[0] for r in self.conn.execute(
            "select name from exposuretemplate where profileid=? order by id", (profile_id,))]
        order = self.config.get(profile_id, {}).get("filter_order", "").split(",")
        return sorted(names, key=lambda n: order.index(n) if n in order else len(order))

    def exposures(self, profile_id):
        return {r[0]: r[1] for r in self.conn.execute(
            "select name, defaultexposure from exposuretemplate where profileid=?", (profile_id,))}

    def _group_of(self, profile_id, filter_name):
        for g in self.config.get(profile_id, {}).get("filter_groups", []):
            if filter_name in g["filters"]:
                return g["name"]
        # fallback: group (project name suffix) where this filter already has a plan
        r = self.conn.execute("""select p.name from exposureplan ep
            join exposuretemplate et on et.id=ep.exposureTemplateId
            join target t on t.id=ep.targetid join project p on p.id=t.projectid
            where p.profileid=? and et.name=? limit 1""", (profile_id, filter_name)).fetchone()
        return r[0].rsplit("+", 1)[-1] if r else None

    def rows(self, profile_id, states=DEFAULT_STATES, show_hidden=False):
        """One row per target name: dict(name, hidden, priority, cells={filter: (desired, accepted, exposure_s) or None})."""
        q = f"""select p.name pname, p.priority, p.state, t.id tid, t.name tname, t.active,
                   et.name fname, ep.desired, ep.accepted, et.defaultexposure
                from project p join target t on t.projectid=p.id
                left join exposureplan ep on ep.targetid=t.id and ep.exposure<0
                left join exposuretemplate et on et.id=ep.exposureTemplateId
                where p.profileid=? and p.state in ({",".join("?" * len(states))})
                order by t.name collate nocase"""
        out = {}
        for r in self.conn.execute(q, (profile_id, *states)):
            row = out.setdefault(r["tname"], {"name": r["tname"], "hidden": True, "priority": r["priority"], "cells": {}})
            if r["active"]:
                row["hidden"] = False
            row["priority"] = max(row["priority"], r["priority"])
            if r["fname"]:
                row["cells"][r["fname"]] = (r["desired"] or 0, r["accepted"] or 0, r["defaultexposure"])
        rows = [r for r in out.values() if show_hidden or not r["hidden"]]
        return rows

    def plan_target(self, profile_id, name, filter_name):
        """(target_id, template_id) holding the plan for this filter; ValueError if the filter has no home."""
        group = self._group_of(profile_id, filter_name)
        tid = next((r[0] for r in self.conn.execute(
            "select t.id, p.name from target t join project p on p.id=t.projectid where p.profileid=? and t.name=? and p.state in (0, 1)",
            (profile_id, name)) if group and r[1].endswith("+" + group)), None)
        tpl = self.conn.execute("select id from exposuretemplate where profileid=? and name=?", (profile_id, filter_name)).fetchall()
        if group is None:
            raise ValueError(f"filter {filter_name} is not in any filter group (add it to filter_groups in the config)")
        if tid is None or len(tpl) != 1:
            raise ValueError(f"{name} has no active '{group}' project for filter {filter_name} (or template missing/ambiguous)")
        return tid, tpl[0][0]

    # ---- writing -------------------------------------------------------
    def apply(self, profile_id, changes):
        """changes: {target_name: {"hidden": bool?, "counts": {filter: int}}}. One transaction, backup first.
        Returns list of human-readable lines describing what was written."""
        if not changes:
            return []
        self.backup()
        log = []
        c = self.conn
        start = c.total_changes
        try:
            for name, ch in changes.items():
                targets = c.execute("""select t.id, p.name from target t join project p on p.id=t.projectid
                                       where p.profileid=? and t.name=?""", (profile_id, name)).fetchall()
                if not targets:
                    raise ValueError(f"target '{name}' not found in profile")
                if "hidden" in ch:
                    c.execute(f"update target set active=? where id in ({','.join('?' * len(targets))})",
                              (0 if ch["hidden"] else 1, *[t[0] for t in targets]))
                    log.append(f"{name}: {'hidden' if ch['hidden'] else 'shown'}")
                for fname, count in ch.get("counts", {}).items():
                    count = int(count)
                    if count < 0:
                        raise ValueError(f"{name}/{fname}: negative count")
                    tid, tpl_id = self.plan_target(profile_id, name, fname)
                    ep = c.execute("select id, desired from exposureplan where targetid=? and exposureTemplateId=? and exposure<0",
                                   (tid, tpl_id)).fetchall()
                    if len(ep) > 1:
                        raise ValueError(f"{name}/{fname}: {len(ep)} default-exposure plans, expected 0 or 1")
                    if ep:
                        if ep[0][1] != count:
                            c.execute("update exposureplan set desired=? where id=?", (count, ep[0][0]))
                            log.append(f"{name}/{fname}: {ep[0][1]} -> {count}")
                    elif count > 0:
                        c.execute("""insert into exposureplan (profileid, exposure, desired, acquired, accepted, targetid, exposureTemplateId, enabled, guid)
                                     values (?, -1, ?, 0, 0, ?, ?, 1, ?)""", (profile_id, count, tid, tpl_id, str(uuid.uuid4())))
                        log.append(f"{name}/{fname}: new plan {count}")
            if c.total_changes > start:  # same change counter your scripts keep
                c.execute("""create table if not exists db_changes (id integer primary key, change_count integer default 0)""")
                c.execute("""insert into db_changes (id, change_count) values (1, 1)
                             on conflict (id) do update set change_count = change_count + 1""")
            c.commit()
        except Exception:
            c.rollback()
            raise
        return log

    # ---- NINA sync -------------------------------------------------------
    def groups_for(self, profile_id):
        """Filter groups (project name suffixes) for a profile: from the config, else inferred from existing projects."""
        cfg = self.config.get(profile_id, {}).get("filter_groups")
        if cfg:
            return [{"name": g["name"], "priority": g.get("priority", 0), "ditherevery": g.get("ditherevery")} for g in cfg]
        seen = {}
        for (n,) in self.conn.execute("select name from project where profileid=?", (profile_id,)):
            if "+" in n: seen[n.rsplit("+", 1)[-1]] = seen.get(n.rsplit("+", 1)[-1], 0) + 1
        return [{"name": g, "priority": 0, "ditherevery": None} for g, c in sorted(seen.items(), key=lambda x: -x[1]) if c >= 3]

    def sync_plan(self, profile_id, found):
        """Compare NINA's saved targets with the scheduler. Returns dict(new, changed, gone, no_groups)."""
        have = {}
        for r in self.conn.execute("""select t.name, t.ra, t.dec, t.rotation, t.active, p.state from target t
                join project p on p.id=t.projectid where p.profileid=?""", (profile_id,)):
            have.setdefault(norm(r["name"]), []).append(r)
        seen, new, changed = set(), [], []
        for t in found:
            k = norm(t["name"])
            if k in seen: continue
            seen.add(k)
            if k not in have:
                new.append(t)
                continue
            h = have[k][0]
            if any(abs((h[a] or 0) - t[b]) > 1e-6 for a, b in (("ra", "ra"), ("dec", "dec"), ("rotation", "rotation"))):
                changed.append({**t, "old": (h["ra"], h["dec"], h["rotation"])})
        gone = sorted({r["name"] for k, rs in have.items() if k not in seen for r in rs if r["active"] and r["state"] in DEFAULT_STATES})
        return {"new": new, "changed": changed, "gone": gone, "groups": self.groups_for(profile_id)}

    def apply_sync(self, profile_id, create=(), update=(), deactivate=()):
        """Create targets (one project per filter group, created active), update coordinates, deactivate named targets."""
        c, log, now = self.conn, [], int(time.time())
        groups = self.groups_for(profile_id)
        if create and not groups:
            raise ValueError("no filter groups known for this profile (set filter_groups in the config)")
        self.backup()
        start = c.total_changes
        try:
            td = {"active": 1, "epochcode": 2, "roi": 100, **self.defaults.get("target_defaults", {})}
            for t in create:
                base, panel = split_panel(t["name"])
                for g in groups:
                    pname = f"{base}+{g['name']}"
                    p = c.execute("select id from project where profileid=? and name=?", (profile_id, pname)).fetchone()
                    if p is None:
                        pid = self._new_project(profile_id, pname, g, bool(panel), now)
                        log.append(f"project {pname}")
                    else:
                        pid = p[0]
                    if not c.execute("select 1 from target where projectid=? and name=?", (pid, t["name"])).fetchone():
                        c.execute("""insert into target (name, active, ra, dec, epochcode, rotation, roi, projectid, guid)
                                     values (?, ?, ?, ?, ?, ?, ?, ?, ?)""", (t["name"], td["active"], t["ra"], t["dec"], td["epochcode"],
                                  t["rotation"], td["roi"], pid, str(uuid.uuid4())))
                log.append(f"new target {t['name']}")
            for t in update:
                ids = [r[0] for r in c.execute("select t.id, t.name from target t join project p on p.id=t.projectid where p.profileid=?", (profile_id,)) if norm(r[1]) == norm(t["name"])]
                c.executemany("update target set ra=?, dec=?, rotation=? where id=?", [(t["ra"], t["dec"], t["rotation"], i) for i in ids])
                log.append(f"coordinates {t['name']}")
            for name in deactivate:
                ids = [r[0] for r in c.execute("select t.id, t.name from target t join project p on p.id=t.projectid where p.profileid=?", (profile_id,)) if r[1] == name]
                c.executemany("update target set active=0 where id=?", [(i,) for i in ids])
                log.append(f"inactive {name}")
            self._bump(start)
            c.commit()
        except Exception:
            c.rollback()
            raise
        return log

    def _new_project(self, profile_id, name, group, mosaic, now):
        """Insert a project (state Active) copying a sibling of the same group in this profile, else config defaults."""
        c = self.conn
        sib = c.execute("select * from project where profileid=? and name like ? order by id desc limit 1",
                        (profile_id, "%+" + group["name"])).fetchone()
        row = dict(sib) if sib else {"minimumtime": 30, "minimumaltitude": 0, "usecustomhorizon": 1, "horizonoffset": 0, "meridianwindow": 0,
                                    "filterswitchfrequency": 0, "enablegrader": 0, **self.defaults.get("project_defaults", {})}
        row.pop("Id", None); row.pop("id", None)
        row.update(profileId=profile_id, name=name, state=1, priority=group.get("priority") or 0, createdate=now,
                   activedate=None, inactivedate=None, isMosaic=int(mosaic), guid=str(uuid.uuid4()))
        if group.get("ditherevery") is not None: row["ditherevery"] = group["ditherevery"]
        row.setdefault("ditherevery", 0)
        cols = list(row)
        cur = c.execute(f"insert into project ({','.join(cols)}) values ({','.join('?' * len(cols))})", [row[k] for k in cols])
        for wname, w in WEIGHTS:
            c.execute("insert into ruleweight (name, weight, projectid) values (?, ?, ?)", (wname, w, cur.lastrowid))
        return cur.lastrowid

    def _bump(self, start):
        c = self.conn
        if c.total_changes > start:  # same change counter your scripts keep
            c.execute("create table if not exists db_changes (id integer primary key, change_count integer default 0)")
            c.execute("""insert into db_changes (id, change_count) values (1, 1)
                         on conflict (id) do update set change_count = change_count + 1""")

    def missing_guids(self):
        out = {}
        for t in GUID_TABLES:
            try: n = self.conn.execute(f"select count(*) from {t} where guid is null or guid=''").fetchone()[0]
            except sqlite3.OperationalError: continue  # table or column absent in this schema version
            if n: out[t] = n
        return out

    def backfill_guids(self):
        """Give every row with an empty guid a new one (what the plugin's own migration did once, at schema 22)."""
        todo = self.missing_guids()
        if not todo: return 0
        self.backup()
        c, start, n = self.conn, self.conn.total_changes, 0
        try:
            for t in todo:
                for (i,) in c.execute(f"select Id from {t} where guid is null or guid=''").fetchall():
                    c.execute(f"update {t} set guid=? where Id=?", (str(uuid.uuid4()), i)); n += 1
            self._bump(start); c.commit()
        except Exception:
            c.rollback(); raise
        return n

    def backup(self):
        d = self.db_path.parent / "schedulerdb-ui-backups"
        d.mkdir(exist_ok=True)
        dest = d / f"{self.db_path.stem}-{time.strftime('%Y%m%d-%H%M%S')}.sqlite"
        shutil.copy2(self.db_path, dest)
        for old in sorted(d.glob("*.sqlite"))[:-20]:  # keep the last 20
            old.unlink()
        return dest
