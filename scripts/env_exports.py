"""Print shell `export` lines for a .env file (used by scripts/with-env.sh).

Uses python-dotenv, the same parser the backend uses, so quoting and comments behave identically.
Variables already present in the environment are left untouched.
"""

import os
import shlex
import sys

from dotenv import dotenv_values

for key, value in dotenv_values(sys.argv[1]).items():
    if value is not None and key not in os.environ:
        print(f"export {key}={shlex.quote(value)}")
