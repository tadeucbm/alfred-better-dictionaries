#!/bin/bash
# Live PT->EN translation script-filter shim. Invoked by Alfred with the query as $1.
# Bootstraps the workflow venv if needed, then runs pyapp/translate.py.

set -uo pipefail

# Ensure AlfredExtraPane is up so the preview pane renders the result.
open -g ./AlfredExtraPane.app 2> /dev/null || true

WORKFLOW_DATA_DIR="${alfred_workflow_data:-$HOME/Library/Application Support/Alfred/Workflow Data/mr.pennyworth.betterDicts}"
VENV_PY="$WORKFLOW_DATA_DIR/.venv/bin/python"

if [ ! -x "$VENV_PY" ]; then
  # Fall back to system python3; translate.py only uses the stdlib.
  VENV_PY="$(command -v python3)"
fi

exec "$VENV_PY" ./pyapp/translate.py "$@"
