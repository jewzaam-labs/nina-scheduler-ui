# Makefile template for Python projects
# Replace nina_scheduler_ui with the Python package name (e.g., my_tool)

.PHONY: check help clean format install install-dev install-pipx uninstall-pipx uninstall run

PACKAGE_NAME ?= nina_scheduler_ui
PROJECT_NAME ?= nina-scheduler-ui

ifeq ($(OS),Windows_NT)
    VENV_DIR ?= .venv
    PYTHON ?= $(VENV_DIR)/Scripts/python.exe
else
    VENV_DIR ?= .venv
    PYTHON ?= $(VENV_DIR)/bin/python
endif

# Interpreter used to bootstrap the venv. CI overrides to `python` so
# the venv is pinned to the matrix Python installed by setup-python
# instead of the container's system python3 (see build/makefile.md).
PY_SYS ?= python3

# Test targets are pulled into make/test.mk for readability.
-include make/test.mk

$(info venv: $(VENV_DIR))

check: test-format test-lint test-typecheck test-unit test-coverage test-reachability  ## Run full quality gate (default)

.DEFAULT_GOAL := check

help:  ## Show available targets
	@grep -hE '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-32s\033[0m %s\n", $$1, $$2}'

$(PYTHON):
	$(PY_SYS) -m venv $(VENV_DIR)

run: install-dev  ## Start the application
	$(PYTHON) -m $(PACKAGE_NAME)

clean:  ## Remove build artifacts and caches
	rm -rf build/ dist/ *.egg-info
	find . -type d -name __pycache__ -exec rm -r {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete 2>/dev/null || true

format: install-dev  ## Rewrite sources with black
	$(PYTHON) -m black $(PACKAGE_NAME) tests

install: $(PYTHON)  ## Install into the local venv (mutate per project to compose subsystem installs)
	$(PYTHON) -m pip install .

install-dev: $(PYTHON)  ## Editable install + dev extras
	$(PYTHON) -m pip install -e ".[dev]"

install-pipx:  ## Install the app as the command nina-scheduler-ui with pipx (isolated, reinstalls over an older copy)
	$(PY_SYS) -m pipx install --force .

uninstall-pipx:  ## Remove the pipx install of the app
	$(PY_SYS) -m pipx uninstall $(PROJECT_NAME)

uninstall: $(PYTHON)  ## Uninstall from the local venv (mutate per project to compose subsystem uninstalls)
	$(PYTHON) -m pip uninstall -y $(PACKAGE_NAME)
