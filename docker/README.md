# Docker setup

An alternate, containerized way to run Yamcs, the Mosquitto test broker, the
simulators and the Python tests. The normal Maven workflow (`./mvnw yamcs:run`
from the repository root) is unchanged; use whichever you prefer.

## Prerequisites

* Docker with Compose v2 (`docker compose`)
* make
* curl (used by `status`, `smoke-test` and the simulator targets)

Run everything from this folder. `make` on its own lists all targets.

## What's here

| Path | Purpose |
|------|---------|
| `docker-compose.yml` | Services: `yamcs`, `mosquitto`, `sim-mqtt`, `sim-skyfield`, `sim-udp`, `pytest` |
| `Makefile` | The commands below |
| `yamcs/Dockerfile` | Yamcs image: Maven + Java 17, builds the patched yamcs-mqtt with `../mosquitto/install-yamcs-mqtt.sh`, compiles the project and runs `mvn yamcs:run` |
| `python/Dockerfile`, `python/requirements.txt` | Python 3.11 image for the simulators and pytest |
| `../mosquitto/config/mosquitto.conf` | Broker config, shared with non-Docker use (anonymous, port 1883, persistent sessions) |

## Common commands

Start the test broker and Yamcs, then stream simulated telemetry:

    make all                       # = make up + make sim-mqtt; Ctrl+C stops the simulator
    make all ARGS="--skyfield"     # skyfield mqtt option

Open http://localhost:8090. Stop everything with `make down`.

### 1. Simulators

All three live in `src/main/simulator/`. The repository is mounted into the
container, so code edits take effect on the next run without a rebuild.

    make sim-mqtt            # mqtt_simulator.py -> Mosquitto topic yamcs-tm
    make sim-skyfield        # mqtt_skyfield_simulator.py, sends only while the satellite is over a ground station
    make sim-udp             # deprecated simulator.py, replays testdata.ccsds to yamcs:10015/udp

Pass extra flags with `ARGS`:

    make sim-mqtt ARGS="--rate 5 --verbose"
    make sim-skyfield ARGS="--verbose"
    make sim-udp ARGS="--rate 10"

The MQTT simulators start Mosquitto automatically. If Yamcs is already running
(in Docker or via Maven) and its MQTT link failed because the broker was not up
yet, they re-enable the link so it reconnects.

`sim-udp` only reaches Yamcs if the `udp-in` link in
`src/main/yamcs/etc/yamcs.myproject.yaml` is uncommented. To point it at a
Maven-run Yamcs on your machine instead of the container, use
`ARGS="--tm_host host.docker.internal"`.

### 2. Mosquitto (testing only)

    make mosquitto-up        # broker on localhost:1883
    make mosquitto-logs
    make mosquitto-down

Mosquitto is only needed when running the MQTT simulators. It is published on
localhost:1883, so a Maven-run Yamcs can use it too.

### 3. Yamcs

    make yamcs-up            # build image, start, wait for the web UI
    make yamcs-logs
    make yamcs-restart       # rebuild after editing config, MDB or Java code
    make yamcs-shell
    make yamcs-down

The container sets `MQTT_BROKER=tcp://mosquitto:1883` for the `tmtc` link. To use
another broker, override it: `MQTT_BROKER=tcp://host.docker.internal:1883 make yamcs-up`.
Maven runs don't set it and keep using `tcp://127.0.0.1:1883`.

Yamcs data is kept in the `yamcs-data` Docker volume across restarts. It is
separate from `target/` on your machine, so the container and Maven runs don't
interfere (only one can hold port 8090 at a time).

### Tests

    make test                # pytest on src/test/python in a container
    make test ARGS="-k skyfield -v"
    make smoke-test          # up + send 10 packets via sim-mqtt + check Yamcs counted them

### Housekeeping

    make status              # containers + Yamcs MQTT link status and packet count
    make logs                # follow all logs
    make down                # stop everything, keep data volumes
    make clean               # also delete the data volumes and built images
