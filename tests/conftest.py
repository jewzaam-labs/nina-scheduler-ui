"""Test isolation: the default config, state and NINA folders resolve into a temp
directory, so no test can read or write the real %LOCALAPPDATA%."""

import os
import tempfile

SANDBOX = tempfile.mkdtemp(prefix="nina-scheduler-ui-tests-")
for var in ("LOCALAPPDATA", "HOME", "USERPROFILE"):
    os.environ[var] = SANDBOX
