# Ground Mission Control
<a href="https://github.com/UWCubeSat/HS2-Ground-Mission-Control/actions/workflows/unit-tests.yml">
<img src="https://github.com/UWCubeSat/HS2-Ground-Mission-Control/actions/workflows/unit-tests.yml/badge.svg"></a>

HuskySat-2 uses Yamcs for ground control. This repository includes a local telemetry demo and a tool that converts the F Prime FlightComputer dictionary into a Yamcs mission database. The local Yamcs instance is called `myproject`. It loads the FlightComputer database, the housekeeping database, and the Yamcs examples. Third-party ground station integration is planned.

## Contents

- [Prerequisites](#prerequisites)
- [Setup](#setup)
- [Running](#running)
- [Telemetry](#telemetry)
- [Telecommanding](#telecommanding)
- [Regenerate the FlightComputer database](#regenerate-the-flightcomputer-database)
- [Bundling](#bundling)
- [HS2 Ingest Pipeline](#hs2-ingest-pipeline)

## Prerequisites

- JDK 17 or newer
- Python 3.11 or newer for the simulators, converter, and tests
- Docker with Compose for the local Mosquitto broker

The Maven wrapper downloads Maven on first use. On Windows, use `mvnw.cmd` in place of `./mvnw`.

## Setup

### Build the patched MQTT plugin

`pom.xml` depends on `org.yamcs:yamcs-mqtt:0.2.2-hs2`, a local build of
[yamcs/yamcs-mqtt](https://github.com/yamcs/yamcs-mqtt) 0.2.2 with the `cleanSession` link option
added. Maven Central only has 0.2.2, so install the patched build once per machine before compiling:

```bash
make -C docker yamcs-mqtt-install
```

The target builds the Yamcs image, which runs
[docker/yamcs/install-yamcs-mqtt.sh](docker/yamcs/install-yamcs-mqtt.sh): it clones upstream
`yamcs-mqtt-0.2.2`, applies [docker/yamcs/yamcs-mqtt-0.2.2-hs2.patch](docker/yamcs/yamcs-mqtt-0.2.2-hs2.patch)
and runs `./mvnw install`, then copies the resulting artifact into `~/.m2`. Re-run it after pulling
changes to the patch. Skipping it fails the build with
`Could not find artifact org.yamcs:yamcs-mqtt:jar:0.2.2-hs2`.

The changes are also kept on the `hs2-persistent-session` branch of our `yamcs-mqtt` fork.

### Generate the SDLS key

The `tc_frames` link in [yamcs.myproject.yaml](src/main/yamcs/etc/yamcs.myproject.yaml) reads a 32-byte
AES-256 pre-shared key from `src/main/yamcs/etc/sdls-presharedkey-256bit`. The key is gitignored and
never committed, so generate one for local development (Docker's `make yamcs-up` does this automatically):

```bash
make -C docker sdls-key
```

## Running

Run these commands from the repository root. Start Mosquitto first if you are using the default MQTT link.

### Mosquitto (MQTT broker)

The `tmtc` link in [yamcs.myproject.yaml](src/main/yamcs/etc/yamcs.myproject.yaml) connects to `127.0.0.1:1883`. Start Mosquitto from the repository root.

```bash
make -C docker mosquitto-up
```

To view logs or stop the broker, run:

```bash
make -C docker mosquitto-logs
make -C docker mosquitto-down
```

The local broker allows anonymous connections.

### Yamcs

| Command | Purpose |
| --- | --- |
| `./mvnw compile` | Compile the Java sources |
| `./mvnw yamcs:run` | Start Yamcs with the [web UI](http://localhost:8090) available locally |
| `./mvnw yamcs:debug` | Start Yamcs with a debugger port at 7896 |
| `./mvnw clean` | Remove build output and the default local Yamcs data |

Yamcs stores development data under `target/yamcs/yamcs-data` by default. Set an absolute `dataDir` in [yamcs.yaml](src/main/yamcs/etc/yamcs.yaml) to keep it across Maven cleans.

### Docker (alternative)

Instead of Maven, Yamcs, the Mosquitto test broker, Grafana (with the Yamcs plugin), the simulators and the tests can all run in containers. See [docker/README.md](docker/README.md). In short, from `docker/`:

```bash
make all          # Mosquitto + Yamcs + Grafana, then the MQTT simulator
make help         # every target
```

## Telemetry

With Mosquitto and Yamcs running, open a second terminal at the repository root. Install the MQTT client and send 30 test packets.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install paho-mqtt
python src/main/simulator/mqtt_simulator.py --rate 1 --count 30
```

In the Yamcs web UI, select `myproject` and look for updates to `packet_id`, `temperature`, `voltage`, and `status` under `/HS2`. Omit `--count` to run until you press Ctrl+C.

The simulator sends 22-byte CCSDS housekeeping packets with APID 1 to `yamcs-tm`. Yamcs decodes them on the `tm_realtime` stream using `/HS2/HS2HousekeepingPacket`. To send telemetry over UDP instead, see the [HS2 Ingest Pipeline](#hs2-ingest-pipeline).

## Telecommanding

The generated FlightComputer definitions are available under `/FlightComputer_FlightComputer`, with one folder per F Prime module and component instance. For example, the TlmPacketizer's `SET_LEVEL` command is `/FlightComputer_FlightComputer/FlightComputer/tlmSend/SET_LEVEL`. In the web UI, **Commanding → Send a command** lets you browse these folders instead of one long list. The active MQTT link uses `yamcs-tc` for outgoing telecommands. The UDP development links on ports 10015 and 10025 are commented out in the default configuration.

Each command is a complete CCSDS space packet for APID 0: the primary header, the F Prime packet descriptor, the opcode, and the arguments. Yamcs leaves the packet length and sequence count at zero, so the link that sends the command must fill them in. Commands with bounded string arguments also need a length prefix in place of the current fixed-width encoding. An end-to-end test with FlightComputer is still needed to confirm delivery and acknowledgment.

The legacy [UDP replay simulator](src/main/simulator/simulator.py) can listen on port 10025 and count example telecommands without executing them.

## Regenerate the FlightComputer database

The F Prime build produces a dictionary of commands, arguments, telemetry channels, and events. The converter uses that dictionary to create an XTCE 1.2 file that Yamcs can load. Every command extends the abstract `FPrimeCommand`, which holds the CCSDS primary header and F Prime packet descriptor. The 32-bit big-endian opcode and the arguments follow. The converter stops with an error if the dictionary's APID, descriptor size, or opcode size no longer match that layout.

F Prime names such as `CdhCore.cmdDisp.CMD_NO_OP` are split on the dots: each prefix becomes a nested XTCE `SpaceSystem`, and the last part is the command, parameter, or container name. Shared parameter and argument types stay in the root `SpaceSystem`, and nested items refer to them by absolute path, such as `/FlightComputer_FlightComputer/Arg_Unsigned_32Type`. Commands with the same name in different components, such as `CLEAR_EVENT_THROTTLE` in `dpMgr` and `dpWriter`, each keep their own folder and opcode.

Use a built flight-software checkout and point `CDH_REPO` at it. The example assumes a sibling checkout named `HS2-CDH`. The output path below is the file loaded by the checked-in Yamcs instance.

```bash
CDH_REPO=../HS2-CDH
python src/main/python/fprime_to_xtce.py \
  --input "$CDH_REPO/build-artifacts/Linux/FlightComputer/dict/FlightComputerTopologyDictionary.json" \
  --output src/main/yamcs/commands/commands.xml \
  --validate

python src/main/python/validate_xtce.py \
  --input src/main/yamcs/commands/commands.xml
```

Both commands above check the XML structure. Use `xmlschema` for a strict check against the official XTCE 1.2 schema.

```bash
python -m pip install xmlschema
python - <<'PY'
import xmlschema

schema = xmlschema.XMLSchema("https://www.omg.org/spec/XTCE/20180204/SpaceSystem.xsd")
schema.validate("src/main/yamcs/commands/commands.xml")
print("PASS: commands.xml is XTCE XSD-valid")
PY
```

The [Sync CDH Commands workflow](.github/workflows/sync-cdh-commands.yml) can run on demand and is configured to run daily at 8 a.m. Pacific time. It checks out `UWCubeSat/HS2-FSW`, initializes the required F Prime submodules, builds the dictionary, regenerates and validates the XML, uploads the `hs2-cdh-xtce` artifact, and opens or updates a pull request when the generated file changes.

## Bundling

Build a Yamcs distribution archive under `target/` with `./mvnw package`.

## HS2 Ingest Pipeline

Use these tools to check the housekeeping database and send simulated telemetry to Yamcs over UDP. Run the examples from the repository root.

### Files

- [validate_xtce.py](src/main/python/validate_xtce.py) checks XML structure, references, and duplicates.
- [test_simulator.py](src/test/python/pipeline_testing/test_simulator.py) sends CCSDS-framed telemetry over UDP.
- [hs2_mission.xml](src/main/yamcs/mdb/hs2_mission.xml) defines the housekeeping packet layout.
- [test_pipeline.py](src/test/python/pipeline_testing/test_pipeline.py) covers the validator and simulator.
- [requirements_pipeline.txt](src/test/python/pipeline_testing/requirements_pipeline.txt) lists the pipeline test dependencies.

### Install

```bash
python -m pip install -r src/test/python/pipeline_testing/requirements_pipeline.txt
```

The validator and UDP simulator use Python's standard library. The tests also need pytest.

---

### Part 1: Validate an XTCE file

```bash
python src/main/python/validate_xtce.py --input src/main/yamcs/mdb/hs2_mission.xml
python src/main/python/validate_xtce.py --input src/main/yamcs/mdb/hs2_mission.xml --verbose
```

A successful run prints this report.

```
============================================================
  XTCE Validation Report: hs2_mission.xml
============================================================
  [PASS] ✓ Well-formed XML
  [PASS] ✓ Root element
  [PASS] ✓ TelemetryMetaData
  [PASS] ✓ ParameterTypeSet
  [PASS] ✓ ParameterSet
  [PASS] ✓ ContainerSet
  [PASS] ✓ CommandMetaData
  [PASS] ✓ MetaCommandSet
  [PASS] ✓ No duplicate parameters
  [PASS] ✓ No duplicate commands
  [PASS] ✓ Container parameterRefs
  [PASS] ✓ Parameter type refs
  [PASS] ✓ Argument type refs
  [PASS] ✓ Element counts
============================================================
  Overall: ALL CHECKS PASSED
============================================================
```

The validator exits with `0` when all checks pass, `1` when a check fails, or `2` when the file is missing.

---

### Part 2: Run the telemetry simulator

This UDP simulator requires the UDP link in Part 4. For the default MQTT setup, use the simulator in the Telemetry section.

```bash
# Send 1 packet/sec forever to Yamcs on localhost:10015
python src/test/python/pipeline_testing/test_simulator.py --host 127.0.0.1 --port 10015 --rate 1

# Send 50 packets at 2/sec with debug logging
python src/test/python/pipeline_testing/test_simulator.py --host 127.0.0.1 --port 10015 --rate 2 --count 50 --verbose

# Stop with Ctrl+C
```

#### Packet layout (22 bytes, big-endian)

| Offset | Bytes | Type    | Field       | Notes |
|--------|-------|---------|-------------|-------|
| 0      | 2     | uint16  | ccsds_word0 | version\|type\|sec_hdr\|apid |
| 2      | 2     | uint16  | ccsds_word1 | seq flags \| seq count |
| 4      | 2     | uint16  | ccsds_length| data bytes - 1 |
| 6      | 4     | uint32  | packet_id   | monotonic counter |
| 10     | 4     | float32 | temperature | degrees Celsius (~18–28 °C) |
| 14     | 4     | float32 | voltage     | volts (~3.25–3.35 V) |
| 18     | 4     | uint32  | status      | 0=IDLE, 1=ACTIVE, 2=ERROR |

---

### Part 3: Run the tests

```bash
python -m pytest src/test/python/pipeline_testing/test_pipeline.py -v
```

The UDP transmission tests require access to local loopback sockets.

The suite covers the following checks.

- `TestWellFormedXML` — malformed, empty, non-XML inputs
- `TestRootElement` — correct and wrong root tags
- `TestRequiredSections` — missing TelemetryMetaData, ParameterSet, ContainerSet
- `TestDuplicateParameters` — duplicate parameter and command names
- `TestParameterRefs` — broken parameterRef and parameterTypeRef links
- `TestFullValidation` — end-to-end validate() against real hs2_mission.xml
- `TestNestedSpaceSystems` — per-SpaceSystem duplicates and absolute/relative references, as written by `fprime_to_xtce.py`
- `TestPacketEncoding` — size, roundtrip, big-endian, edge values
- `TestTelemetryGenerators` — value ranges for temperature/voltage/status
- `TestUDPTransmission` — live loopback UDP send/receive with packet inspection

---

### Part 4: Use the housekeeping database with UDP

Yamcs already loads the housekeeping database. To use the UDP simulator, enable the UDP link and check that it feeds the housekeeping stream.

#### 1. Locate the XTCE file

```
src/main/yamcs/
└── mdb/
    └── hs2_mission.xml
```

#### 2. Enable the UDP telemetry link

Enable or update the `udp-in` entry under `dataLinks` in [yamcs.myproject.yaml](src/main/yamcs/etc/yamcs.myproject.yaml). Keep the existing MDB entries.

```yaml
dataLinks:
  - name: udp-in
    class: org.yamcs.tctm.UdpTmDataLink
    stream: tm_realtime
    port: 10015
    packetPreprocessorClassName: org.yamcs.tctm.GenericPacketPreprocessor
    packetPreprocessorArgs:
      timestampOffset: -1
      seqCountOffset: 2
```

#### 3. Check the telemetry stream

The existing `tm_realtime` stream selects `HS2HousekeepingPacket` for decoding.

```yaml
streamConfig:
  tm:
    - name: tm_realtime
      processor: realtime
      rootContainer: /HS2/HS2HousekeepingPacket
```

#### 4. Start Yamcs, then start the simulator

```bash
# Terminal 1 — compile and start Yamcs
./mvnw compile
./mvnw yamcs:run

# Terminal 2 — simulator
python src/test/python/pipeline_testing/test_simulator.py --host 127.0.0.1 --port 10015 --rate 1 --verbose
```

#### 5. Verify in Yamcs Web UI (http://localhost:8090)

| Where | What to check |
|-------|---------------|
| MDB → Parameters | `temperature`, `voltage`, `status`, `packet_id` all listed |
| MDB → Containers | `HS2HousekeepingPacket` present with 7 entries |
| MDB → Commands | `CMD_NO_OP`, `CMD_SET_LED` present |
| Telemetry → Realtime | All 4 parameters updating at 1 Hz |
| Telemetry → status | Cycling IDLE → ACTIVE → ERROR as expected |
| Archive | Packets accumulating in the archive browser |