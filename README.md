# nina-scheduler-ui

[![test](https://github.com/jewzaam/nina-scheduler-ui/actions/workflows/test.yml/badge.svg)](https://github.com/jewzaam/nina-scheduler-ui/actions/workflows/test.yml) [![quality](https://github.com/jewzaam/nina-scheduler-ui/actions/workflows/quality.yml/badge.svg)](https://github.com/jewzaam/nina-scheduler-ui/actions/workflows/quality.yml) [![reachability](https://github.com/jewzaam/nina-scheduler-ui/actions/workflows/test-reachability.yml/badge.svg)](https://github.com/jewzaam/nina-scheduler-ui/actions/workflows/test-reachability.yml)
[![Python 3.14+](https://img.shields.io/badge/python-3.14+-blue.svg)](https://www.python.org/downloads/) [![Code style: black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)

Desktop app to manage NINA Target Scheduler targets by exposure count and active state.

## Documentation

- [User guide](docs/user-guide.md): the routine, every window, Sync from NINA, exposure templates, Settings, keyboard, troubleshooting.
- [How it works](docs/how-it-works.md): what is read and written in the database, safety, code layout.

## Overview

You set how many images you want per filter for each target and switch targets active or inactive; the app writes that to the scheduler plugin's SQLite database.

- Edit desired image counts per filter and see progress and remaining hours.
- Disable a target in the scheduler without deleting anything.
- Bring new targets and changed coordinates over from NINA's saved targets (File > Sync from NINA).
- Edit all exposure templates of a profile side by side, add templates and copy settings from another profile (File > Templates).
- Nothing is written until Save, and a dry-run mode writes nothing at all.

It expects one project per target, with dither set on the exposure templates.

## Installation

### Development

    git clone https://github.com/jewzaam/nina-scheduler-ui.git
    cd nina-scheduler-ui
    make install-dev

### With pipx

From a checkout, `make install-pipx` installs the command `nina-scheduler-ui` in its own environment (needs [pipx](https://pipx.pypa.io) and Python 3.14).

### From Git

No runtime dependencies: Python 3.14 or newer with tkinter (the standard Windows installer includes it; on Debian/Ubuntu `sudo apt install python3-tk`).

    python -m venv .venv
    .venv\Scripts\python -m pip install git+https://github.com/jewzaam/nina-scheduler-ui.git

## Usage

Start it with `python -m nina_scheduler_ui` (it also runs straight from a checkout). To look around without writing anything:

    python -m nina_scheduler_ui --dryrun --log-file run.log

Options:

    python -m nina_scheduler_ui [--config PATH] [--db PATH] [--nina-profiles PATH] [--state PATH]
                                [--debug] [--dryrun] [--quiet] [--log-file PATH] [--scale FACTOR] [--version]

| option | meaning |
|---|---|
| `--config PATH` | app config file, created with defaults on first run |
| `--db PATH`, `--nina-profiles PATH` | scheduler database / NINA profiles folder for this run only |
| `--state PATH` | state file with sort order, window size and last profile |
| `--debug` | debug logging |
| `--dryrun` | write nothing: Save, Sync, guid fill, config and state are skipped and logged as `[DRYRUN] Would ...` |
| `--quiet`, `-q` | only warnings and errors (dry-run lines are always shown) |
| `--log-file PATH` | log to this file (appended, rotated at 2 MB, one backup) instead of stderr; uncaught exceptions go there too |
| `--scale FACTOR` | display scale, `1.5` = 150 %; default is detected, or set `NINA_SCHEDULER_UI_SCALE` |


Locations and per-profile settings live in `%LocalAppData%\nina-scheduler-ui\config.json` and are edited in the app under File > Settings; see the [user guide](docs/user-guide.md#files).

## Development

`make install-dev` creates `.venv` with the dev tools; `make check` runs the whole gate (black, flake8, mypy, xenon, pytest with 80 % coverage, reachability); `make run` starts the app. Layout and test notes are in [how it works](docs/how-it-works.md#code-layout).
