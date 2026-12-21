#!/usr/bin/env bash
# Installs org.yamcs:yamcs-mqtt:0.2.2-hs2 into the local Maven repository (~/.m2).
# Clones upstream yamcs-mqtt-0.2.2, applies yamcs-mqtt-0.2.2-hs2.patch (same folder)
# and runs ./mvnw install. Used by docker/yamcs/Dockerfile; re-run whenever the patch changes.
set -euo pipefail

# This script lives in docker/yamcs/, so the repository root is two levels up.
repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
work="${TMPDIR:-/tmp}/yamcs-mqtt-hs2"
patch_file="$repo_root/docker/yamcs/yamcs-mqtt-0.2.2-hs2.patch"
# Anchored so pom.xml's commented-out <yamcsVersion> line is not matched first.
yamcs_version=$(sed -n 's/^[[:space:]]*<yamcsVersion>\([^<]*\)<\/yamcsVersion>.*/\1/p' "$repo_root/pom.xml" | head -n1)

if [ -z "$yamcs_version" ]; then
    echo "Could not read <yamcsVersion> from pom.xml" >&2
    exit 1
fi

rm -rf "$work"
git clone --quiet --branch yamcs-mqtt-0.2.2 https://github.com/yamcs/yamcs-mqtt.git "$work"
git -C "$work" apply "$patch_file"

sh "$repo_root/mvnw" -f "$work/pom.xml" "-DyamcsVersion=$yamcs_version" install
