#!/usr/bin/env bash
# The fast checks of this repository. CI runs this file on each pull request.
set -e
cd "$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1
python3 sessions.py selftest
python3 -m unittest discover -q -p "test_*.py"
