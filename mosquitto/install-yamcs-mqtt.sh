#!/usr/bin/env bash
# Installs org.yamcs:yamcs-mqtt:0.2.2-hs2 into the local Maven repository (~/.m2).
# Run once per machine, and again whenever mosquitto/yamcs-mqtt-0.2.2-hs2.patch changes.
set -euo pipefail

repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
work="${TMPDIR:-/tmp}/yamcs-mqtt-hs2"
patch_file="$repo_root/mosquitto/yamcs-mqtt-0.2.2-hs2.patch"
yamcs_version=$(sed -n 's/.*<yamcsVersion>\([^<]*\)<\/yamcsVersion>.*/\1/p' "$repo_root/pom.xml" | head -n1)

if [ -z "$yamcs_version" ]; then
    echo "Could not read <yamcsVersion> from pom.xml" >&2
    exit 1
fi

rm -rf "$work"
git clone --quiet --branch yamcs-mqtt-0.2.2 https://github.com/yamcs/yamcs-mqtt.git "$work"
git -C "$work" apply "$patch_file"

sh "$repo_root/mvnw" -f "$work/pom.xml" "-DyamcsVersion=$yamcs_version" install
