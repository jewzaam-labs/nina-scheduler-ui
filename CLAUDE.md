# CLAUDE.md

Desktop tool (Python 3.14, stdlib only: tkinter + sqlite3) to manage NINA Target Scheduler targets.

- What it is and how to run it: [README.md](README.md)
- Current state and next steps: [STATUS.md](STATUS.md)
- Screenshots: [docs/README.md](docs/README.md)
- Decisions and handoff: `.agent/decisions.md`, `.agent/NEXT.md`

Run `make check` before calling anything done. Tests never touch the real scheduler database; use copies.
