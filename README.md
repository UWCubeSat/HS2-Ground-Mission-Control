# Ground Mission Control

This repository holds the source code for HuskySat-2's ground control software. It is built upon a fork of the quickstart repository for YAMCS. Once complete, the software should be configured to meet our mission requirements, interface with 3rd party ground station providers, and convert F Prime command and telemetry dictionaries into YAMCS-compatible mission databases. 

## Prerequisites

* Java 17+
* Linux x64/aarch64, macOS x64/aarch64, or Windows x64

A copy of Maven is also required, however this gets automatically downloaded an installed by using the `./mvnw` shell script as detailed below.


## Running Yamcs

Here are some commands to get things started:

Compile this project:

    ./mvnw compile

Start Yamcs on localhost:

    ./mvnw yamcs:run

Same as yamcs:run, but allows a debugger to attach at port 7896:

    ./mvnw yamcs:debug
    
Delete all generated outputs and start over:

    ./mvnw clean

This will also delete Yamcs data. Change the `dataDir` property in `yamcs.yaml` to another location on your file system if you don't want that.


## Building the patched MQTT plugin

`pom.xml` depends on `org.yamcs:yamcs-mqtt:0.2.2-hs2`, a local build of
[yamcs/yamcs-mqtt](https://github.com/yamcs/yamcs-mqtt) 0.2.2 with the `cleanSession` link option
added. Maven Central only has 0.2.2, so install the patched build once per machine before compiling:

    ./mosquitto/install-yamcs-mqtt.sh

The script clones upstream `yamcs-mqtt-0.2.2` into a temp directory, applies
`mosquitto/yamcs-mqtt-0.2.2-hs2.patch`, and runs `./mvnw install`. Re-run it after pulling changes to
the patch. Skipping it fails the build with `Could not find artifact org.yamcs:yamcs-mqtt:jar:0.2.2-hs2`.

The changes are also kept on the `hs2-persistent-session` branch of our `yamcs-mqtt` fork.


## Running Mosquitto (MQTT broker)

Yamcs receives telemetry over MQTT (`tmtc` link in `yamcs.myproject.yaml`), so start the local broker on port 1883 before running Yamcs or `tools/pipeline_testing/MQTT_simulator.py`: `cd mosquitto && docker compose up -d` (stop it with `docker compose down`, view logs with `docker compose logs -f`).


## Telemetry

To push CCSDS packets into YAMCS over MQTT, first install the paho.mqtt library:
```
python3 -m venv venv
source venv/bin/activate
pip3 install paho.mqtt
```
And run the new MQTT script:
```
python3 src/main/simulator/mqtt_simulator.py
```
Make sure Mosquitto (MQTT Broker) is running.

## Telecommanding

This project defines a few example CCSDS telecommands. They are sent to UDP port 10025. The simulator.py script listens to this port. Commands  have no side effects. The script will only count them.


## Bundling

Running through Maven is useful during development, but it is not recommended for production environments. Instead bundle up your Yamcs application in a tar.gz file:

    ./mvnw package

## HS2 Ingest Pipeline

End-to-end validation and simulation tools for the F Prime → XTCE → Yamcs pipeline.

### Files
validate_xtce.py - Validates an XTCE XML file (well-formedness, sections, refs, duplicates)
test_simulator.py - Sends binary CCSDS-framed telemetry packets to Yamcs over UDP
hs2_mission.xml - Minimal but realistic XTCE file matching the simulator packet layout
test_pipeline.py - pytest suite (39 tests covering validator + simulator)
requirements_pipeline.txt - Python dependencies

### Install

```bash
pip install -r requirements_pipeline.txt
```

No external dependencies beyond pytest — everything uses Python stdlib.

---

### Part 1: Validate an XTCE file

```bash
python validate_xtce.py --input hs2_mission.xml
python validate_xtce.py --input hs2_mission.xml --verbose
```

Example output:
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
  [PASS] ✓ Element counts         7 parameters, 2 commands, 1 sequence containers.
============================================================
  Overall: ALL CHECKS PASSED
============================================================
```

Exit codes: `0` = all passed, `1` = checks failed, `2` = file not found.

---

### Part 2: Run the telemetry simulator

```bash
# Send 1 packet/sec forever to Yamcs on localhost:10015
python test_simulator.py --host 127.0.0.1 --port 10015 --rate 1

# Send 50 packets at 2/sec with debug logging
python test_simulator.py --host 127.0.0.1 --port 10015 --rate 2 --count 50 --verbose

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
python -m pytest test_pipeline.py -v
```

Expected: **39 passed**

Test classes:
- `TestWellFormedXML` — malformed, empty, non-XML inputs
- `TestRootElement` — correct and wrong root tags
- `TestRequiredSections` — missing TelemetryMetaData, ParameterSet, ContainerSet
- `TestDuplicateParameters` — duplicate parameter and command names
- `TestParameterRefs` — broken parameterRef and parameterTypeRef links
- `TestFullValidation` — end-to-end validate() against real hs2_mission.xml
- `TestPacketEncoding` — size, roundtrip, big-endian, edge values
- `TestTelemetryGenerators` — value ranges for temperature/voltage/status
- `TestUDPTransmission` — live loopback UDP send/receive with packet inspection

---

### Part 4: Loading hs2_mission.xml into Yamcs

#### 1. Place the XTCE file

```
yamcs/
└── mdb/
    └── hs2_mission.xml
```

#### 2. Configure yamcs.instance.yaml

```yaml
mdb:
  - type: xtce
    spec: mdb/hs2_mission.xml

dataLinks:
  - name: udp-in
    class: org.yamcs.tctm.UdpTmDataLink
    stream: tm_realtime
    host: 0.0.0.0
    port: 10015
```

#### 3. Configure the packet processor

In your processor config, tell Yamcs to decode incoming UDP frames as `HS2HousekeepingPacket`:

```yaml
streamConfig:
  tm:
    - name: tm_realtime
      rootContainer: /HS2/HS2HousekeepingPacket
```

#### 4. Start Yamcs, then start the simulator

```bash
# Terminal 1 — compile and start Yamcs
./mvnw compile
./mvnw yamcs:run

# Terminal 2 — simulator
python test_simulator.py --host 127.0.0.1 --port 10015 --rate 1 --verbose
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

