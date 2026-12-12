#!/usr/bin/env bash
# Upload the runner, the dbt project and system.yaml to Resources/<slug>, then deploy every job
# in system.yaml's outputs.jobs, or only those of the cadences named: bash deploy.sh [hourly|daily|weekly ...]
# It sets no schedule: that comes after the backfill.
set -euo pipefail
cd "$(dirname "$0")"
SLUG=$(basename "$PWD")
DEST=/hopsfs/Resources/$SLUG
mkdir -p "$DEST"
# Emptied first, so a model deleted here does not go on running there.
rm -rf "$DEST/dbt"
cp -r dbt "$DEST/dbt"
rm -rf "$DEST/dbt/target" "$DEST/dbt/logs"
cp run_silver.py system.yaml "$DEST/"
python3 - "$@" <<'PY' | while IFS=$'\t' read -r job cadence; do
import sys, yaml
for job in yaml.safe_load(open("system.yaml"))["outputs"]["jobs"]:
    if len(sys.argv) == 1 or job["cadence"] in sys.argv[1:]:
        print(job["name"], job["cadence"], sep="\t")
PY
  hops job deploy "$job" "Resources/$SLUG/run_silver.py" --env dbt-pipeline \
    --args "--cadence $cadence --code-dir $DEST" \
    --description "$SLUG: builds the $cadence silver tables from bronze" < /dev/null
done
