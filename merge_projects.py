#!/usr/bin/env python3
"""Merge per-filter-group scheduler projects (Name+LRGB, Name+SHO, ...) into ONE project per target, and move
dithering to the exposure templates ("Dither After Every") so the project split is no longer needed for it.

Standalone, stdlib only, safe by default:
  py merge_projects.py                 dry run against %LocalAppData%\\NINA\\SchedulerPlugin\\schedulerdb.sqlite (nothing written)
  py merge_projects.py --apply         backup, then write everything in ONE transaction
  py merge_projects.py --db PATH --profile NAME_OR_ID --groups LRGB,SHO --no-merge --no-dither --verbose

What it does, per profile:
 1. Dither: every exposure template whose "Dither After Every" is -1 (= use the project) gets an explicit value, the one its
    projects use today (majority vote over the projects whose plans use that template). Templates that already have a
    value are left alone (the plugin already prefers them). The effective dither of every exposure plan is checked before/after.
 2. Merge: projects named "<base>+<group>" (group = a suffix used by 3+ projects in the profile, or --groups) are folded
    into one project named "<base>": targets are moved (same-named targets are joined and their exposure plans moved),
    the survivor is the project with the most exposure plans, the others and their rule weights are deleted.
    Lone "<base>+<group>" projects are just renamed to "<base>".
Rules for the merged project: state = Active if any member WITH plans is Active, else the highest state among members with
plans (else the survivor's); priority = highest; mosaic flag = any; every other setting = the survivor's. Target `active` = any.
Override-exposure-order and filter-cadence rows of touched targets are deleted (their positions refer to the plan list).
Afterwards the database is checked (orphans, duplicate names, plan counts, effective dither) before anything is committed.
"""
import argparse
import collections
import os
import shutil
import sqlite3
import sys
import time

KNOWN_USER_VERSIONS = {23}
DEFAULT_DB = os.path.join(os.environ.get("LOCALAPPDATA", ""), "NINA", "SchedulerPlugin", "schedulerdb.sqlite")
ACTIVE = 1
CTX = [""]   # label of the step being executed, written as a comment into the captured SQL
WRITE_VERBS = {"insert", "update", "delete", "create", "drop", "replace"}


def squash(stmt):
    """Collapse whitespace between tokens only; string literals are kept byte for byte (names can hold double spaces)."""
    out, quote, pending = [], False, False
    for ch in stmt.strip():
        if ch == "'":
            quote = not quote
        if not quote and ch.isspace():
            pending = True
            continue
        if pending:
            out.append(" "); pending = False
        out.append(ch)
    return "".join(out)


def capture_sql(sql_list):
    """sqlite trace callback: keep write statements (with their bound values filled in), preceded by a comment when the step changes."""
    last = [None]

    def cb(stmt):
        words = stmt.split(None, 1)
        if not words or words[0].lower() not in WRITE_VERBS:
            return
        if CTX[0] != last[0]:
            last[0] = CTX[0]
            sql_list.append(f"-- {CTX[0]}")
        sql_list.append(squash(stmt) + ";")
    return cb


def norm(s):
    return s.casefold().strip()


def split_group(name, groups):
    """'Foo+LRGB' -> ('Foo', 'LRGB') when LRGB is a group; otherwise (name, None)."""
    if "+" in name:
        base, g = name.rsplit("+", 1)
        if g in groups:
            return base, g
    return name, None


def infer_groups(conn, profile_id, forced):
    if forced:
        return set(forced)
    c = collections.Counter(n.rsplit("+", 1)[-1] for (n,) in conn.execute("select name from project where profileid=?", (profile_id,)) if "+" in n)
    return {g for g, k in c.items() if k >= 3}


def effective_dither(conn):
    """{plan id: dither actually used} = template value unless -1, else the plan's project value."""
    return {r[0]: (r[1] if r[1] is not None and r[1] != -1 else r[2]) for r in conn.execute(
        """select ep.Id, et.ditherevery, p.ditherevery from exposureplan ep join exposuretemplate et on et.Id=ep.exposureTemplateId
           join target t on t.Id=ep.targetid join project p on p.Id=t.projectid""")}


def pick_dither(votes):
    """Majority value; on a tie prefer the smallest positive (dithers more often) over 0 (off)."""
    top = max(votes.values())
    tied = sorted(v for v, n in votes.items() if n == top)
    return next((v for v in tied if v > 0), tied[0])


def filter_group(conn, filtername, groups):
    """Group suffix (LRGB, SHO...) that plans of this physical filter belong to, anywhere in the DB (majority)."""
    c = collections.Counter()
    for (n,) in conn.execute("""select p.name from exposureplan ep join exposuretemplate et on et.Id=ep.exposureTemplateId
            join target t on t.Id=ep.targetid join project p on p.Id=t.projectid where et.filtername=?""", (filtername,)):
        base, g = split_group(n, groups)
        if g: c[g] += 1
    return c.most_common(1)[0][0] if c else None


def dither_to_templates(conn, profile_id, log, label, unused=None, groups=frozenset()):
    """Give every template at -1 an explicit value. Order: (1) the projects whose plans use it, majority; (2) another template
    of the same physical filter in this profile; (3) the filter's group (from plans anywhere) -> that group's project dither
    in this profile; (4) --unused-dither; else left at -1 and listed."""
    votes = collections.defaultdict(collections.Counter)
    who = collections.defaultdict(list)
    for tid, d, pname in conn.execute("""select distinct et.Id, p.ditherevery, p.name from exposureplan ep join exposuretemplate et on et.Id=ep.exposureTemplateId
            join target t on t.Id=ep.targetid join project p on p.Id=t.projectid where p.profileid=? and et.profileid=?""", (profile_id, profile_id)):
        votes[tid][d] += 1
        who[(tid, d)].append(pname)
    tpls = conn.execute("select Id, name, filtername, ditherevery from exposuretemplate where profileid=? order by Id", (profile_id,)).fetchall()
    value = {t["Id"]: t["ditherevery"] for t in tpls if t["ditherevery"] is not None and t["ditherevery"] != -1}   # already explicit
    out = 0

    def setv(t, val, why=""):
        nonlocal out
        conn.execute("update exposuretemplate set ditherevery=? where Id=?", (val, t["Id"]))
        value[t["Id"]] = val; out += 1
        log["dither_set"].append(f"  {label}: template {t['name']}: -1 -> {val}{why}")

    for t in tpls:                                                   # (1) used templates
        if t["Id"] in value or t["Id"] not in votes: continue
        tid, name, val = t["Id"], t["name"], pick_dither(votes[t["Id"]])
        if len(votes[tid]) > 1:
            log["dither_conflict_plans_allowed"] += conn.execute("""select count(*) from exposureplan ep join target t on t.Id=ep.targetid
                join project p on p.Id=t.projectid where ep.exposureTemplateId=? and p.ditherevery<>?""", (tid, val)).fetchone()[0]
            names = sorted({p for (t_, d), ps in who.items() if t_ == tid and d != val for p in ps})
            log["dither_conflicts"].append(f"  {label}: template {name}: projects use {dict(votes[tid])}, chose {val}; these change: "
                                           + ", ".join(names[:8]) + (f" (+{len(names) - 8} more)" if len(names) > 8 else ""))
        setv(t, val)
    for t in tpls:                                                   # unused templates
        if t["Id"] in value: continue
        sib = next((value[o["Id"]] for o in tpls if o["Id"] in value and o["filtername"] == t["filtername"]), None)
        if sib is not None:
            setv(t, sib, f"   (no plans use it; same filter {t['filtername']} as another template)"); continue
        g = filter_group(conn, t["filtername"], groups)
        pv = collections.Counter(r[0] for r in conn.execute("select ditherevery from project where profileid=? and name like ?", (profile_id, "%+" + (g or "<no-group>"))))
        if g and pv:
            setv(t, pick_dither(pv), f"   (no plans use it; filter {t['filtername']} belongs to {g}, whose projects here use {dict(pv)})"); continue
        if unused is not None:
            setv(t, unused, "   (no plans use it; --unused-dither)"); continue
        log["unresolved"].append(f"  {label}: template {name_of(t)} (no plans use it and its group is unknown, left at -1)")
    return out


def name_of(t):
    return t["name"]


def merge_profile(conn, profile_id, groups, log, verbose):
    sets = collections.defaultdict(list)
    for r in conn.execute("select * from project where profileid=? order by Id", (profile_id,)):
        base, g = split_group(r["name"], groups)
        sets[base].append(r)
    plan_counts = {r[0]: r[1] for r in conn.execute(
        "select t.projectid, count(*) from exposureplan ep join target t on t.Id=ep.targetid group by 1")}
    for base, members in sets.items():
        if len(members) == 1 and members[0]["name"] == base:
            continue                                   # nothing to do
        if not base.strip():
            log["notes"].append(f"  skipped projects with an empty target name: {[m['name'] for m in members]} (delete them in the plugin if unused)")
            continue
        members.sort(key=lambda r: (-plan_counts.get(r["Id"], 0), r["Id"]))
        surv, others = members[0], members[1:]
        sid = surv["Id"]
        CTX[0] = f"merge: {base or '(empty name)'}  (keep project {sid} '{surv['name']}', fold in {[o['name'] for o in others]})"
        log["sets"] += 1
        # --- state / priority / mosaic -------------------------------------------------
        withplans = [m for m in members if plan_counts.get(m["Id"], 0) > 0]
        states = [m["state"] for m in withplans]
        state = ACTIVE if ACTIVE in states else (max(states) if states else surv["state"])
        if len({m["state"] for m in members}) > 1: log["state_mixed"] += 1
        prio = max(m["priority"] or 0 for m in members)
        mosaic = max(m["isMosaic"] or 0 for m in members)
        for o in others:
            for col in ("minimumtime", "minimumaltitude", "maximumAltitude", "meridianwindow", "filterswitchfrequency", "usecustomhorizon", "horizonoffset", "enablegrader", "smartexposureorder"):
                if col in surv.keys() and surv[col] != o[col]:
                    log["notes"].append(f"  {base}: {col} differs ({surv['name']}={surv[col]} vs {o['name']}={o[col]}); kept {surv[col]}")
        # --- targets ---------------------------------------------------------------------
        by_name = {t["name"]: t for t in conn.execute("select * from target where projectid=?", (sid,))}
        touched = [t["Id"] for t in by_name.values()]
        for o in others:
            for t in conn.execute("select * from target where projectid=? order by Id", (o["Id"],)).fetchall():
                s = by_name.get(t["name"])
                if s is None:
                    conn.execute("update target set projectid=? where Id=?", (sid, t["Id"]))
                    by_name[t["name"]] = t; touched.append(t["Id"]); log["targets_moved"] += 1
                    continue
                if any(abs((s[k] or 0) - (t[k] or 0)) > 1e-6 for k in ("ra", "dec", "rotation")):
                    log["notes"].append(f"  {base}/{t['name']}: coordinates differ between groups; kept the survivor's")
                if t["active"] and not s["active"]:
                    conn.execute("update target set active=1 where Id=?", (s["Id"],))
                for ep in conn.execute("select * from exposureplan where targetid=?", (t["Id"],)).fetchall():
                    clash = conn.execute("select * from exposureplan where targetid=? and exposureTemplateId=?", (s["Id"], ep["exposureTemplateId"])).fetchone()
                    if clash is None:
                        conn.execute("update exposureplan set targetid=? where Id=?", (s["Id"], ep["Id"]))
                    elif not (ep["desired"] or ep["acquired"] or ep["accepted"]):
                        conn.execute("delete from exposureplan where Id=?", (ep["Id"],)); log["empty_plans_dropped"] += 1
                    elif not (clash["desired"] or clash["acquired"] or clash["accepted"]):
                        conn.execute("delete from exposureplan where Id=?", (clash["Id"],))
                        conn.execute("update exposureplan set targetid=? where Id=?", (s["Id"], ep["Id"])); log["empty_plans_dropped"] += 1
                    else:
                        raise RuntimeError(f"{base}/{t['name']}: both groups have a non-empty plan for the same template "
                                           f"({ep['Id']} and {clash['Id']}); resolve by hand")
                for tbl in ("acquiredimage", "flathistory"):
                    conn.execute(f"update {tbl} set targetId=? where targetId=?", (s["Id"], t["Id"]))
                touched.append(t["Id"])
                conn.execute("delete from target where Id=?", (t["Id"],)); log["targets_joined"] += 1
            conn.execute("update acquiredimage set projectId=? where projectId=?", (sid, o["Id"]))
            conn.execute("delete from ruleweight where projectid=?", (o["Id"],))
            conn.execute("delete from project where Id=?", (o["Id"],)); log["projects_deleted"] += 1
        for tbl in ("overrideexposureorderitem", "filtercadenceitem") if others else ():   # a plain rename leaves plan lists alone
            n = conn.execute(f"delete from {tbl} where targetid in ({','.join('?' * len(touched))})", touched).rowcount if touched else 0
            log["order_rows_deleted"] += max(n, 0)
        conn.execute("update project set name=?, state=?, priority=?, isMosaic=? where Id=?", (base, state, prio, mosaic, sid))
        if verbose: log["verbose"].append(f"  {base}: kept '{surv['name']}', merged {[o['name'] for o in others]} state->{state}")


def verify(conn, pre_plans, pre_effective, log):
    problems = []
    q = lambda s: conn.execute(s).fetchone()[0]
    if q("select count(*) from target t where not exists (select 1 from project p where p.Id=t.projectid)"): problems.append("targets without a project")
    if q("select count(*) from exposureplan ep where not exists (select 1 from target t where t.Id=ep.targetid)"): problems.append("exposure plans without a target")
    if q("select count(*) from ruleweight r where not exists (select 1 from project p where p.Id=r.projectid)"): problems.append("rule weights without a project")
    if q("select count(*) from (select profileid, name from project group by 1,2 having count(*)>1)"): problems.append("duplicate project names in a profile")
    if q("select count(*) from project p where not exists (select 1 from target t where t.projectid=p.Id)"): log["notes"].append("  some projects have no targets (existed before or emptied)")
    if q("pragma integrity_check") != "ok": problems.append("integrity_check failed")
    if q("select count(*) from exposureplan") != pre_plans - log["empty_plans_dropped"]: problems.append("exposure plan count changed unexpectedly")
    post = effective_dither(conn)
    changed = [i for i, d in pre_effective.items() if i in post and post[i] != d]
    log["effective_dither_changed"] = len(changed)
    if len(changed) > log["dither_conflict_plans_allowed"]:
        problems.append(f"{len(changed)} plans would dither differently than before (only conflict losers are expected)")
    return problems


def snapshot(conn, pid, groups):
    """{base: [dict(name, group, dither, plans)]} for one profile, before anything changes."""
    plans = collections.defaultdict(list)
    for pr, ep in conn.execute("select t.projectid, ep.Id from exposureplan ep join target t on t.Id=ep.targetid"):
        plans[pr].append(ep)
    out = collections.defaultdict(list)
    for r in conn.execute("select Id, name, ditherevery from project where profileid=? order by name", (pid,)):
        base, g = split_group(r["name"], groups)
        out[base].append({"name": r["name"], "group": g, "dither": r["ditherevery"], "plans": plans.get(r["Id"], [])})
    return out


def group_key(m):
    return (m["group"] != "LRGB", m["group"] or "")


def profile_report(label, snap, post_eff, stats, templates, before_proj, after_proj, changes_only):
    """Lines for one profile: summary, template dither after, then every project (by name) with dither before -> after per group."""
    lines = [f"== {label} ==",
             f"   projects {before_proj} -> {after_proj}   (sets merged/renamed {stats['sets']}, duplicate targets joined {stats['targets_joined']}, "
             f"mixed states resolved {stats['state_mixed']})",
             "   dither after every, per template:  " + "   ".join(f"{n} {d}" for n, d in templates)]
    rows, changed = [], 0
    for base in sorted(snap, key=str.casefold):
        before, after, star = [], [], False
        for m in sorted(snap[base], key=group_key):
            g = m["group"] or "-"
            vals = sorted({post_eff[p] for p in m["plans"] if p in post_eff})
            before.append(f"{g} {m['dither']}")
            if not vals:
                after.append(f"{g} -"); continue
            mark = "*" if vals != [m["dither"]] else ""
            star = star or bool(mark)
            after.append(f"{g} {'/'.join(map(str, vals))}{mark}")
        changed += star
        if star or not changes_only:
            rows.append(f"   {(base or '(empty name)')[:44]:<44} {'   '.join(before):<26} ->  {'   '.join(after)}")
    lines.append(f"   {'project':<44} {'dither BEFORE (project)':<26}     dither AFTER (template)   [* = changes; - = group has no plans]")
    lines += rows
    lines.append(f"   projects whose dither changes: {changed} of {len(snap)}")
    return lines


def profile_names(config):
    try:
        import json
        with open(config, encoding="utf-8") as f:
            return {p["profile_id"]: p["profile_name"] for p in json.load(f)["profiles"]}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _run(conn, db, apply=False, profile=None, groups=None, merge=True, dither=True, verbose=False, force=False, out=print, config=None, unused_dither=None, changes_only=False, sql_file=None):
    v = conn.execute("pragma user_version").fetchone()[0]
    if v not in KNOWN_USER_VERSIONS and not force:
        out(f"scheduler DB user_version {v} is not one this script was verified against ({sorted(KNOWN_USER_VERSIONS)}); use --force to override")
        return 2
    log = collections.defaultdict(int)
    for k in ("dither_set", "dither_conflicts", "notes", "verbose", "unresolved", "profiles"): log[k] = []
    names = profile_names(config) if config else {}
    profiles = [r[0] for r in conn.execute("select distinct profileid from project order by 1")]
    if profile:
        profiles = [p for p in profiles if p == profile]
        if not profiles:
            out(f"no profile with id {profile}"); return 2
    pre_plans = conn.execute("select count(*) from exposureplan").fetchone()[0]
    pre_eff = effective_dither(conn)
    pre_proj = conn.execute("select count(*) from project").fetchone()[0]
    gmap = {pid: infer_groups(conn, pid, groups) for pid in profiles}
    allg = set().union(*(infer_groups(conn, r[0], groups) for r in conn.execute('select distinct profileid from project').fetchall()))
    snaps = {pid: snapshot(conn, pid, gmap[pid]) for pid in profiles}
    start = conn.total_changes
    report, stats, sql = [], {}, []
    backup = None
    try:
        if apply:  # consistent pre-image of the untouched file, before anything is changed
            bdir = os.path.join(os.path.dirname(os.path.abspath(db)), "schedulerdb-backups")
            os.makedirs(bdir, exist_ok=True)
            backup = os.path.join(bdir, f"schedulerdb-before-merge-{time.strftime('%Y%m%d-%H%M%S')}.sqlite")
            dst = sqlite3.connect(backup); conn.backup(dst); dst.close()
            out(f"backup: {backup}")
        conn.execute("begin")
        conn.set_trace_callback(capture_sql(sql))
        for pid in profiles:
            label = names.get(pid, pid[:8])
            CTX[0] = f"dither: templates of {label}"
            log["profiles"].append((label, conn.execute("select count(*) from project where profileid=?", (pid,)).fetchone()[0]))
            if dither: dither_to_templates(conn, pid, log, label, unused_dither, allg)
        if dither and not profile:   # profiles that have templates but no projects: nothing to infer from
            for pid, in conn.execute("select distinct profileid from exposuretemplate where profileid not in (select profileid from project)").fetchall():
                label = names.get(pid, pid[:8])
                CTX[0] = f"dither: templates of {label} (profile without projects)"
                for t in conn.execute("select Id, name, ditherevery from exposuretemplate where profileid=?", (pid,)).fetchall():
                    if t["ditherevery"] not in (None, -1): continue
                    if unused_dither is not None:
                        conn.execute("update exposuretemplate set ditherevery=? where Id=?", (unused_dither, t["Id"]))
                        log["dither_set"].append(f"  {label}: template {t['name']}: -1 -> {unused_dither}   (profile has no projects; --unused-dither)")
                    else:
                        log["unresolved"].append(f"  {label}: template {t['name']} (profile has no projects, left at -1)")
        if merge:
            for pid in profiles:
                c0 = {k: v for k, v in log.items() if isinstance(v, int)}
                merge_profile(conn, pid, gmap[pid], log, verbose)
                stats[pid] = {k: log[k] - c0.get(k, 0) for k in ("sets", "targets_joined", "state_mixed")}
        CTX[0] = "bookkeeping"
        problems = verify(conn, pre_plans, pre_eff, log)
        post_eff = effective_dither(conn)
        for pid, (label, b) in zip(profiles, [(l, b) for l, b in log["profiles"]]):
            tpl = [(r[0], r[1]) for r in conn.execute("select name, ditherevery from exposuretemplate where profileid=? order by Id", (pid,))]
            report += profile_report(label, snaps[pid], post_eff, stats.get(pid, {"sets": 0, "targets_joined": 0, "state_mixed": 0}), tpl, b,
                                     conn.execute("select count(*) from project where profileid=?", (pid,)).fetchone()[0], changes_only) + [""]
        post_proj = conn.execute("select count(*) from project").fetchone()[0]
        log["profiles"] = [(l, b, conn.execute("select count(*) from project where profileid=?", (pid,)).fetchone()[0]) for (l, b), pid in zip(log["profiles"], profiles)]
        if conn.total_changes > start:
            conn.execute("create table if not exists db_changes (id integer primary key, change_count integer default 0)")
            conn.execute("insert into db_changes (id, change_count) values (1, 1) on conflict (id) do update set change_count = change_count + 1")
        if problems:
            conn.rollback()
            out("ABORTED, nothing written. Problems found:"); [out("  - " + p) for p in problems]
            return 3
        conn.set_trace_callback(None)
        if apply:
            conn.commit()
        else:
            conn.rollback()
    except Exception as e:
        conn.rollback()
        out(f"ABORTED, nothing written: {e}")
        return 3
    # report
    out(f"{'APPLIED' if apply else 'DRY RUN (nothing written; add --apply to write)'}: {db}")
    out(f"  projects {pre_proj} -> {post_proj}   ({log['sets']} sets merged/renamed, {log['projects_deleted']} projects removed, "
        f"{log['targets_joined']} duplicate targets joined, {log['targets_moved']} targets moved)")
    out(f"  mixed project states resolved: {log['state_mixed']}; empty duplicate plans dropped: {log['empty_plans_dropped']}; "
        f"override/cadence rows removed: {log['order_rows_deleted']}")
    out(f"  exposure templates given an explicit dither: {len(log['dither_set'])}")
    inferred = [l for l in log["dither_set"] if "no plans use it" in l]
    if inferred:
        out(f"  of those, {len(inferred)} are templates no plan uses today; their value was inferred:")
        for l in inferred: out(l)
    if log["unresolved"]:
        out(f"  templates still at -1 (unused, so no effect today; set them in the plugin or pass --unused-dither N): {len(log['unresolved'])}")
        for l in log["unresolved"]: out(l)
    if log["dither_conflicts"]:
        out("  DITHER CONFLICTS (projects of one filter used different values; majority chosen, minority plans will change):")
        for l in log["dither_conflicts"]: out(l)
    out(f"  plans whose effective dither differs from before: {log['effective_dither_changed']}")
    for l in log["notes"][:40]: out(l)
    if len(log["notes"]) > 40: out(f"  ... {len(log['notes']) - 40} more notes")
    for l in log["verbose"]: out(l)
    out("")
    for l in report: out(l)
    script = ["BEGIN;"] + sql + ["COMMIT;"]
    if apply:
        path = os.path.splitext(backup)[0].replace("before-merge", "applied") + ".sql"
        with open(path, "w", encoding="utf-8") as f: f.write("\n".join(script) + "\n")
        out(f"SQL that was applied ({len(sql)} statements): {path}")
    else:
        if sql_file:
            with open(sql_file, "w", encoding="utf-8") as f: f.write("\n".join(script) + "\n")
            out(f"SQL written to {sql_file}")
        out(f"-- ===== SQL that --apply would run ({len(sql)} statements; runnable as a script, e.g. in sqlite3) =====")
        for l in script: out(l)
    return 0


def run(db, *a, **kw):
    conn = sqlite3.connect(db, timeout=15)
    conn.row_factory = sqlite3.Row
    try:
        return _run(conn, db, *a, **kw)
    finally:
        conn.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--apply", action="store_true", help="write the changes (default is a dry run)")
    ap.add_argument("--profile", help="only this NINA profile id")
    ap.add_argument("--groups", help="comma separated group suffixes (default: suffixes used by 3+ projects per profile)")
    ap.add_argument("--no-merge", action="store_true"); ap.add_argument("--no-dither", action="store_true")
    ap.add_argument("--verbose", action="store_true"); ap.add_argument("--force", action="store_true")
    ap.add_argument("--config", default=os.path.expandvars(r"%Dropbox%\Family Room\Astrophotography\Data\database-config.json"),
                    help="database-config.json, only used to print profile names")
    ap.add_argument("--changes-only", action="store_true", help="in the per-profile project tables list only projects whose dither changes")
    ap.add_argument("--sql-file", help="dry run: also write the SQL to this file")
    ap.add_argument("--unused-dither", type=int, help="dither value for templates no exposure plan uses (default: leave them at -1)")
    a = ap.parse_args(argv)
    if not os.path.isfile(a.db):
        print(f"scheduler DB not found: {a.db}"); return 2
    return run(a.db, a.apply, a.profile, a.groups.split(",") if a.groups else None, not a.no_merge, not a.no_dither, a.verbose, a.force, config=a.config, unused_dither=a.unused_dither, changes_only=a.changes_only, sql_file=a.sql_file)


if __name__ == "__main__":
    sys.exit(main())
