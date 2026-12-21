# Docker setup

An alternate, containerized way to run Yamcs, the Mosquitto test broker, Grafana,
the simulators and the Python tests. The normal Maven workflow (`./mvnw yamcs:run`
from the repository root) is unchanged; use whichever you prefer.

## Prerequisites

* Docker with Compose v2 (`docker compose`)
* make
* curl (used by `status`, `smoke-test` and the simulator targets)

Run everything from this folder. `make` on its own lists all targets.

## What's here

| Path | Purpose |
|------|---------|
| `docker-compose.yml` | Services: `yamcs`, `mosquitto`, `grafana`, `sim-mqtt`, `sim-skyfield`, `sim-udp`, `pytest` |
| `Makefile` | The commands below |
| `yamcs/Dockerfile` | Yamcs image: Maven + Java 17, builds the patched yamcs-mqtt with `yamcs/install-yamcs-mqtt.sh`, compiles the project and runs `mvn yamcs:run` |
| `yamcs/install-yamcs-mqtt.sh`, `yamcs/yamcs-mqtt-0.2.2-hs2.patch` | Builds `org.yamcs:yamcs-mqtt:0.2.2-hs2` (not on Maven Central): clone upstream 0.2.2, apply the patch, `mvn install` |
| `grafana/Dockerfile` | Grafana image with the [JAOPS Yamcs plugin](https://grafana.com/grafana/plugins/jaops-yamcs-app/) installed; both versions are pinned here |
| `grafana/grafana.ini` | Grafana config, meant to be edited |
| `grafana/custom.css` | UW purple and gold colors on Grafana's dark theme |
| `grafana/dashboards/` | Drop dashboard `.json` files here to load them into Grafana |
| `grafana/provisioning/` | Yamcs datasource, plugin and dashboard-folder setup, loaded when Grafana starts |
| `python/Dockerfile`, `python/requirements.txt` | Python 3.11 image for the simulators and pytest |
| `mosquitto/config/mosquitto.conf` | Broker config mounted into the `mosquitto` service (anonymous, port 1883, persistent sessions) |

## Common commands

Start the test broker, Yamcs and Grafana, then stream simulated telemetry:

    make all                       # = make up + make sim-mqtt; Ctrl+C stops the simulator
    make all ARGS="--skyfield"     # skyfield mqtt option

Open http://localhost:8090 (Yamcs) or http://localhost:3000 (Grafana). Stop everything with `make down`.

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
    make yamcs-mqtt-install  # copy the patched yamcs-mqtt from the image into ~/.m2 for host ./mvnw runs
    make sdls-key            # generate the local SDLS key (yamcs-up does this if missing)
    make yamcs-logs
    make yamcs-restart       # rebuild after editing config, MDB or Java code
    make yamcs-shell
    make yamcs-down

Yamcs needs `src/main/yamcs/etc/sdls-presharedkey-256bit` for the encrypted `tc_frames` link. The
file is gitignored and generated with 32 random bytes by `make sdls-key`; `make yamcs-up` (and
`make all` / `make smoke-test`) run it automatically if the key is missing. It is mounted into the
container read-only rather than baked into the image. For a shared or deployed instance, provide
your own key at that path instead of generating one.

The container sets `MQTT_BROKER=tcp://mosquitto:1883` for the `tmtc` link. To use
another broker, override it: `MQTT_BROKER=tcp://host.docker.internal:1883 make yamcs-up`.
Maven runs don't set it and keep using `tcp://127.0.0.1:1883`.

Yamcs data is kept in the `yamcs-data` Docker volume across restarts. It is
separate from `target/` on your machine, so the container and Maven runs don't
interfere (only one can hold port 8090 at a time).

### 4. Grafana

    make grafana-up          # build image, start, wait until it answers
    make grafana-logs
    make grafana-restart     # apply edits to grafana.ini, custom.css or provisioning/
    make grafana-shell
    make grafana-down

Open http://localhost:3000 and log in with `admin` / `admin`; Grafana asks for a new
password on first login. The `Yamcs` datasource is already connected to the `myproject`
realtime processor. To plot telemetry, add a panel, choose the `Yamcs` datasource and
type part of a parameter name, e.g. `HS2` for `/HS2/temperature`. The parameter list only
shows the first 100 matches, so before you type it contains only `FlightComputer` entries.

#### Loading dashboards from the repo

Put a dashboard `.json` file in `grafana/dashboards/`. Grafana loads it within about 10
seconds, no restart needed, and picks up later edits the same way. Subfolders become
Grafana folders. If a dashboard doesn't appear, look for an error in `make grafana-logs`.

To get the file for a dashboard you built in the UI, open it and choose the export icon >
Export as code > Download file. Leave "Share dashboard with another instance" off so it
stays linked to the `Yamcs` datasource.

Dashboards loaded this way can't be saved from the UI. To change one, edit it in Grafana,
then copy the JSON it offers into the file. Two things to watch for:

* A file replaces any dashboard in Grafana with the same ID, including the one it was
  exported from.
* Deleting the file deletes the dashboard from Grafana too.

`hs2-dashboard.json` opens first when you go to Grafana. To use another dashboard, set
`home_page` in `grafana/grafana.ini` to `/d/<dashboard ID>` and run `make grafana-restart`.

#### Configuration

To change the Grafana config, edit `grafana/grafana.ini` and run `make grafana-restart`.
No rebuild is needed. `admin_user` and `admin_password` only apply the first time
Grafana starts with an empty data volume.

To change the look, edit `grafana/custom.css`, run `make grafana-restart` and hard-refresh
the page (Cmd/Ctrl+Shift+R), since browsers cache the file for up to an hour. After
bumping the Grafana version, check that the styles still apply.

To change the Yamcs connection, edit `grafana/provisioning/datasources/yamcs.yaml`. For
a Maven-run Yamcs on your machine, override the address instead:
`YAMCS_ADDRESS=host.docker.internal:8090 make grafana-up`.

If port 3000 is taken, use `GRAFANA_PORT=3001 make grafana-up`.

Dashboards and users are kept in the `grafana-data` Docker volume across restarts.
Plugins installed from the Grafana UI are not; add those to `grafana/Dockerfile`.

### Tests

    make test                # pytest on src/test/python in a container
    make test ARGS="-k skyfield -v"
    make smoke-test          # Mosquitto + Yamcs, send 10 packets via sim-mqtt + check Yamcs counted them

### Housekeeping

    make status              # containers + Yamcs MQTT link status and packet count
    make logs                # follow all logs
    make down                # stop everything, keep data volumes
    make clean               # also delete the data volumes and built images
