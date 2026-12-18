#!/usr/bin/env python3
"""
HS2 telemetry simulator: battery, temperature and voltage.

Pushes values straight into Yamcs through its HTTP API (yamcs-client), so no extra UDP
link is needed. Values appear as /FSRSim/battery_level, /FSRSim/temperature and
/FSRSim/voltage (local parameters defined in mdb/simulator.xtce.xml).

Sunlit part of the orbit: battery charges, temperature rises.
Eclipse: battery drains, temperature falls. Voltage tracks battery charge.

Usage:
  python3 fsr_telemetry_sim.py --verbose
  python3 fsr_telemetry_sim.py --rate 5 --orbit-seconds 60
"""

import argparse
import random
import sys
import time

PARAMS = {
    "battery": "/FSRSim/battery_level",
    "temp": "/FSRSim/temperature",
    "volts": "/FSRSim/voltage",
}


class SpacecraftModel:
    def __init__(self, orbit_s: float, sunlit_fraction: float = 0.6):
        self.orbit_s = orbit_s
        self.sunlit_s = orbit_s * sunlit_fraction
        self.t = 0.0
        self.battery = 85.0
        self.temp = 20.0
        eclipse_s = orbit_s - self.sunlit_s
        self.charge_rate = 14.0 / self.sunlit_s   # % per second
        self.drain_rate = 14.0 / eclipse_s        # % per second
        self.temp_tau = max(orbit_s / 3.0, 1.0)

    @property
    def sunlit(self) -> bool:
        return (self.t % self.orbit_s) < self.sunlit_s

    def step(self, dt: float):
        self.t += dt
        sun = self.sunlit
        rate = self.charge_rate if sun else -self.drain_rate
        self.battery += rate * dt + random.gauss(0, 0.02)
        self.battery = min(100.0, max(0.0, self.battery))

        target = 32.0 if sun else 8.0
        self.temp += (target - self.temp) * (dt / self.temp_tau)
        temp = self.temp + random.gauss(0, 0.15)

        volts = 6.4 + 1.9 * (self.battery / 100.0)
        volts -= 0.0 if sun else 0.06
        volts += random.gauss(0, 0.008)
        return self.battery, temp, volts


def push(processor, battery: float, temp: float, volts: float) -> None:
    values = {
        PARAMS["battery"]: float(battery),
        PARAMS["temp"]: float(temp),
        PARAMS["volts"]: float(volts),
    }
    try:
        processor.set_parameter_values(values)
    except AttributeError:  # older yamcs-client: one call per parameter
        for name, value in values.items():
            processor.set_parameter_value(name, value)


def main() -> int:
    p = argparse.ArgumentParser(description="HS2 battery/temperature/voltage simulator")
    p.add_argument("--yamcs", default="localhost:8090", help="Yamcs host:port (default: localhost:8090)")
    p.add_argument("--instance", default="fprime-project")
    p.add_argument("--processor", default="realtime")
    p.add_argument("--rate", type=float, default=1.0, help="updates per second")
    p.add_argument("--orbit-seconds", type=float, default=120.0)
    p.add_argument("--count", type=int, default=None, help="stop after N updates")
    p.add_argument("--verbose", action="store_true")
    a = p.parse_args()
    if a.rate <= 0 or a.orbit_seconds <= 0:
        print("--rate and --orbit-seconds must be > 0", file=sys.stderr)
        return 1

    from yamcs.client import YamcsClient  # imported here so --help works without yamcs-client

    client = YamcsClient(a.yamcs)
    processor = client.get_processor(instance=a.instance, processor=a.processor)

    model = SpacecraftModel(a.orbit_seconds)
    dt = 1.0 / a.rate
    print(f"Updating {', '.join(PARAMS.values())} on {a.yamcs} "
          f"({a.instance}/{a.processor}) at {a.rate} Hz. Ctrl+C to stop.")
    seq = 0
    try:
        while a.count is None or seq < a.count:
            battery, temp, volts = model.step(dt)
            push(processor, battery, temp, volts)
            if a.verbose or seq % 10 == 0:
                state = "SUN    " if model.sunlit else "ECLIPSE"
                print(f"#{seq:<6} {state} battery={battery:6.2f}%  "
                      f"temp={temp:6.2f}C  volt={volts:5.3f}V")
            seq += 1
            time.sleep(dt)
    except KeyboardInterrupt:
        print(f"\nStopped after {seq} updates.")
    return 0


if __name__ == "__main__":
    sys.exit(main())