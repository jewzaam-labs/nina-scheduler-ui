"""Every difference between two states of an SQLite file.

A test that only checks the cell it meant to change cannot see a write that went
somewhere else. These helpers compare the whole database, so a test states the
complete set of changes an action is allowed to make.

    python tests/dbdiff.py before.sqlite after.sqlite    prints the differences
"""

import sqlite3
import sys


def snapshot(path):
    """{(table, rowid): {column: value}} for every row of every table."""
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    try:
        tables = [
            r[0]
            for r in con.execute(
                "select name from sqlite_master "
                "where type='table' and name not like 'sqlite_%'"
            )
        ]
        return {
            (t, r["_rowid_"]): {k: r[k] for k in r.keys() if k != "_rowid_"}
            for t in tables
            for r in con.execute(f'select rowid as _rowid_, * from "{t}"')
        }
    finally:
        con.close()


def diff(before, after):
    """{(table, rowid): {column: (old, new)}} for two snapshots.

    A row that exists on one side only lists all its columns, with None for the
    side it is missing from."""
    out = {}
    for key in before.keys() | after.keys():
        old, new = before.get(key, {}), after.get(key, {})
        cells = {
            c: (old.get(c), new.get(c))
            for c in old.keys() | new.keys()
            if old.get(c) != new.get(c) or (key in before) != (key in after)
        }
        if cells:
            out[key] = cells
    return out


def report(before, after):
    """The differences as text lines, one per changed cell or added/removed row."""
    lines = []
    for key, cells in sorted(diff(before, after).items()):
        table, rowid = key
        if key not in before:
            row = ", ".join(f"{c}={v[1]!r}" for c, v in sorted(cells.items()))
            lines.append(f"{table} {rowid}: NEW ROW {row}")
        elif key not in after:
            lines.append(f"{table} {rowid}: ROW REMOVED")
        else:
            lines += [
                f"{table} {rowid}: {c} {old!r} -> {new!r}"
                for c, (old, new) in sorted(cells.items())
            ]
    return lines


if __name__ == "__main__":
    print("\n".join(report(snapshot(sys.argv[1]), snapshot(sys.argv[2]))))
