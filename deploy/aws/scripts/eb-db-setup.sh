#!/bin/bash
# Run by .ebextensions/02-database.config on the leader instance during each deploy.
set -euo pipefail

# Load the environment properties (MYSQL_*, SECRET_KEY, ...) set in the EB console or with `eb setenv`.
eval "$(/opt/elasticbeanstalk/bin/get-config environment | python3 -c '
import json, shlex, sys
for k, v in json.load(sys.stdin).items():
    print(f"export {k}={shlex.quote(v)}")
')"

FLASK=$(ls /var/app/venv/*/bin/flask | head -n 1)
"$FLASK" --app run.py init-db
if [ "${LOAD_DEMO_DATA:-0}" = "1" ]; then
  "$FLASK" --app run.py seed --demo-data
else
  "$FLASK" --app run.py seed --no-demo-data
fi
