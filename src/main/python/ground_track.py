#!/usr/bin/env python3
"""
This file copies the basilisk sim's TRUE position to yamcs for grafana rather than using the simDeployment

Notes:
Arguments still the same as hs2harness:
python HS2-Ground-Mission-Control/src/main/python/ground_track.py run scenarios/smoke.yaml --bench sil-fprime --clock realtime --accel 10

Reasoning:
Sim FS telemetry doesn't contain what the satellite ground tracks need, but the basilisk sim does.
ground_track.py is a simple script that taps into the basilisk sim's step_to function and publishes the satellite's 
position and attitude to yamcs for grafana.
"""

import base64
import json
import math
import os
import sys
import time
import urllib.request

from hs2harness import cli
from hs2harness.environment.basilisk_env import BasiliskEnvironment

URL = os.getenv("YAMCS_URL", "http://localhost:8090") + "/api/processors/myproject/realtime/parameters:batchSet"
E2 = 6.69437999e-3  # WGS84 eccentricity squared
_step_to = BasiliskEnvironment.step_to
_last = 0.0
_warned = False


def _publish(state):
    global _warned
    x, y, z = (float(v) for v in state.C_PN @ state.r_N)  # inertial -> Earth-fixed
    # body -> inertial quaternion from the inertial -> body matrix
    m = [[float(state.C_BN[j][i]) for j in range(3)] for i in range(3)]
    (a, b, c), (d, e, f), (g, h, k) = m
    q4 = [[1 + a - e - k, b + d, c + g, h - f],
          [b + d, 1 - a + e - k, f + h, c - g],
          [c + g, f + h, 1 - a - e + k, d - b],
          [h - f, c - g, d - b, 1 + a + e + k]]
    row = max(range(4), key=lambda i: q4[i][i])  # largest pivot, numerically stable
    scale = 2 * math.sqrt(q4[row][row])
    qx, qy, qz, qs = (v / scale for v in q4[row])
    lat = math.atan2(z, math.hypot(x, y) * (1 - E2))
    n = 6378137.0 / math.sqrt(1 - E2 * math.sin(lat) ** 2)
    values = {
        "altitude_m": math.hypot(x, y) * math.cos(lat) + z * math.sin(lat) - 6378137.0 ** 2 / n,
        "qx": qx, "qy": qy, "qz": qz, "qs": qs,
        "latitude": math.degrees(lat),
        "longitude": math.degrees(math.atan2(y, x)),
    }
    body = {"request": [{"id": {"name": f"/HS2Sim/{k}"},
                          "value": {"type": "DOUBLE", "doubleValue": v}} for k, v in values.items()]}
    login = f"{os.getenv('YAMCS_USER', 'operator')}:{os.getenv('YAMCS_PASSWORD', 'operate')}"
    headers = {"Content-Type": "application/json",
               "Authorization": "Basic " + base64.b64encode(login.encode()).decode()}
    request = urllib.request.Request(URL, json.dumps(body).encode(), headers)
    try:
        urllib.request.urlopen(request, timeout=0.5).close()
    except OSError as error:  # never stop the simulation because the ground side is down
        if not _warned:
            print(f"\nground track not sent: {error}", file=sys.stderr)
            _warned = True


def _tapped_step_to(self, t_s):
    global _last
    state = _step_to(self, t_s)
    if time.monotonic() - _last >= 1.0:  # at most 1 point per wall-clock second
        _last = time.monotonic()
        _publish(state)
    return state


if __name__ == "__main__":
    BasiliskEnvironment.step_to = _tapped_step_to
    sys.exit(cli.main())
