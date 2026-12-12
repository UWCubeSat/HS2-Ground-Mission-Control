# HuskySat-2 Ground Mission Control

Ground segment software for HuskySat-2 (HS2). It runs [Yamcs](https://yamcs.org) as the ground system through the `fprime-yamcs` launcher, in place of `fprime-gds`. Commands are encrypted with SDLS (AES-256-GCM) before they leave the ground. Telemetry and events are shown in the Yamcs web UI, and optionally in Grafana.

The ground team owns the **Yamcs <-> radio** interface: telemetry and telecommands going to and from Yamcs. The flight software and the radio chain (GNU Radio + bladeRF) are separate pieces; see [How the pieces connect](#how-the-pieces-connect).

**Status:** this repo currently runs end to end against the F Prime **LedBlinker prototype** (`prototypes/fprime-yamcs-led-blinker`). The HS2 flight dictionary and the third-party ground station integrations are not wired in yet. Add Grafana later. This is specifically for the LEDBlinker commands and FSR.

## Contents

1. [How the pieces connect](#how-the-pieces-connect)
2. [Repository map](#repository-map)
3. [Requirements](#requirements)
4. [Quick start](#quick-start)
5. [Configuration](#configuration)
6. [Deployment](#6-the-deployment-starts-automatically)
7. [Tools, simulators and tests](#tools-simulators-and-tests)
8. [Troubleshooting](#troubleshooting)

## How the pieces connect

```
 F Prime deployment                  fprime-yamcs launcher                 Yamcs server
 (LedBlinker, later HS2 FSW)         (started by you; it also starts the deployment)                      (started by the launcher)

 LedBlinkerDeployment  <--- TCP 50000 --->  GDS comm bridge  <--- UDP --->  UDP_TM_IN        50000  (telemetry in)
                                                                            UDP_TC_OUT       50001  (commands out, SDLS-encrypted)
                                                                            UDP_TM_SPLIT_IN  50002  (split TlmChan packets)
                                                                            Web UI / REST    8090
```

* The launcher starts Yamcs and two helper processes (`fprime-yamcs-events`, `fprime-yamcs-tlmchan`). You do not start those yourself.
* In the radio demo, GNU Radio / the bladeRF replaces the TCP bridge to the deployment. Yamcs still sees the same UDP ports.
* Every command is encrypted in `UDP_TC_OUT` using the pre-shared key file described in [SDLS key](#sdls-key).

## Repository map

| Path | What it is |
|------|-----------|
| `prototypes/fprime-yamcs-led-blinker/` | F Prime LedBlinker project. **Run everything for the prototype from this folder.** |
| `prototypes/fprime-yamcs-led-blinker/yamcs-config/` | Yamcs config used with the launcher: `etc/yamcs.yaml` (server), `etc/yamcs.fprime-project.yaml` (links, SDLS, services), `mdb/fprime.xtce.xml` (base F Prime packet definitions) |
| `prototypes/fprime-yamcs-led-blinker/old-yamcs-files/` | Older config copies, kept for reference only |
| `prototypes/fprime-yamcs-led-blinker/LedBlinker/toggle_led.py` | Script that sends the LED command through the Yamcs API |
| `prototypes/fprime-yamcs-led-blinker/requirements-working.txt` | Known-good Python package versions |
| `src/main/yamcs/` | HS2 Yamcs instance (`myproject`): XTCE files in `mdb/`, CDH commands in `commands/`, SDLS link config and key location in `etc/`. Not loaded by the launcher by default. |
| `src/main/python/` | `fprime_to_xtce.py` and `validate_xtce.py` command-line tools |
| `src/main/simulator/` | `simulator.py`, a UDP simulator that replays `testdata.ccsds` |
| `src/main/leaf_space/` | Placeholder files for the Leaf Space ground station integration (empty for now) |
| `src/test/python/` | pytest suites and the HS2 telemetry simulator (`pipeline_testing/test_simulator.py`) |
| `grafana-yamcs/` | Grafana provisioning files and compose file |
| `.github/workflows/` | CI: ruff + pytest on every push, and a daily sync of CDH commands |

## Requirements

* Linux (tested on Ubuntu with Python 3.10). macOS and Windows x64 also work for Yamcs.
* Python 3.10 or newer with `venv` and `pip`
* `git`, and a C/C++ toolchain plus CMake (installed by the requirements file) to build the F Prime deployment
* `openssl` (generates the SDLS key) and `tcpdump` (optional, to check encryption)
* Docker (optional, only for Grafana)
* Java is **not** needed: `fprime-yamcs` installs its own runtime (`fprime-jre`)

## Quick start

All commands are run from the prototype folder unless stated otherwise.

### 1. Get the code

```bash
git clone <this repo's URL> ~/HS2-Ground-Mission-Control
cd ~/HS2-Ground-Mission-Control/prototypes/fprime-yamcs-led-blinker
```

The F Prime framework lives in `lib/fprime`. If you already have a working copy there, leave it alone. If the folder is empty, clone it:

```bash
git clone https://github.com/nasa/fprime.git lib/fprime
```

Only if the build in step 4 fails with framework or version errors: the dictionary in this repo was generated with framework commit `0d78cd40`, so switch the clone to that commit (`-C lib/fprime` runs the command inside that folder) and rebuild:

```bash
git -C lib/fprime checkout 0d78cd40
```

### 2. Create the Python environment

```bash
python3 -m venv fprime-venv
source fprime-venv/bin/activate
pip install -r requirements-working.txt
```

This installs `fprime-yamcs`, the Yamcs jars (`fprime-yamcs-bundle`), the Java runtime, `fprime-util`, and `yamcs-client`. Re-run `source fprime-venv/bin/activate` in every new terminal.

### 3. Create the SDLS key

The key is a secret. It is listed in `.gitignore` and must never be committed. Create it once (or copy the team's shared key; it must be the same 32-byte key the flight software uses):

```bash
openssl rand -out ~/HS2-Ground-Mission-Control/src/main/yamcs/etc/sdls-presharedkey-256bit 32
```

Then open `yamcs-config/etc/yamcs.fprime-project.yaml` and set `keyFile` (under `UDP_TC_OUT` -> `encryption`) to the **absolute path of that file on your machine**.

### 4. Build the LedBlinker deployment

```bash
fprime-util generate
fprime-util build
```

The build takes a few minutes the first time. The launcher needs this build to exist so it has a deployment to start.

### 5. Start Yamcs

```bash
source fprime-venv/bin/activate
fprime-yamcs --yamcs-config-dir ./yamcs-config
```

Wait until the log shows the HTTP server is up, then open <http://localhost:8090> (use the machine's hostname or IP instead of `localhost` if your browser is on another computer).

Check that Yamcs really loaded **your** config and not the launcher's built-in default. In another terminal:

```bash
ps -eo args | grep [j]ava | tr ' ' '\n' | grep -A1 -- --etc-dir
```

The path after `--etc-dir` should end in `yamcs-config`. If it points into `fprime-venv/.../fprime_yamcs/...`, the config directory flag was not applied.

### 6. The deployment starts automatically

Like `fprime-gds`, `fprime-yamcs` launches the built deployment itself, so there is nothing to start in a second terminal. Watch the terminal from step 5: you should see the deployment's output and its connection to the bridge on port 50000.

Only if the deployment does **not** start (or you want to run it yourself, for example on another machine), run it by hand in a second terminal. `fprime-yamcs --help` lists the flag that turns off the automatic launch (`fprime-gds` calls it `--no-app`):

```bash
find build-artifacts -type f -name LedBlinkerDeployment -perm -u+x   # prints the binary's path
<that path> -a 127.0.0.1 -p 50000
```

(`-a` is the address of the TCP bridge and `-p` its port.)

### 7. Check that it works

In the Yamcs web UI, instance `fprime-project`:

| Page | You should see |
|------|----------------|
| **Links** | `UDP_TM_IN`, `UDP_TM_SPLIT_IN` and `UDP_TC_OUT` listed as enabled, with telemetry counters rising |
| **Events** | Startup events from the deployment |
| **Telemetry / Parameters** | F Prime channels from the deployment updating, plus the Yamcs system parameters (`jvm`, `fs`) |

### 8. Send a command

Either use the web UI (**Commands** -> `/LedBlinker_LedBlinkerDeployment/LedBlinker/led/BLINKING_ON_OFF`, argument `onOff` = `ON` or `OFF`), or from a terminal:

```bash
python LedBlinker/toggle_led.py ON
python LedBlinker/toggle_led.py OFF
```

Open **Commands -> Command History** to see the result. To prove the command left the ground encrypted:

```bash
sudo tcpdump -i lo -X port 50001      # run this BEFORE sending the command
```

You should see random-looking bytes, not readable command data. To check a saved capture against your key:

```bash
sudo tcpdump -i lo -nn -w capture.pcap 'udp port 50001'
pip install cryptography
python ../../src/main/yamcs/etc/verify_sdls.py capture.pcap ~/HS2-Ground-Mission-Control/src/main/yamcs/etc/sdls-presharedkey-256bit
```

### 9. Stop everything

Press `Ctrl+C` in each terminal. Yamcs stores its data in `yamcs-data/` (ignored by git). Delete that folder to start with a clean archive.

## Tools, simulators and tests

Run these from the **repo root**. They use only the Python standard library plus `pytest` (and optionally `lxml`).

```bash
pip install pytest lxml
python -m pytest           # 73 tests, a few seconds
```

CI (`.github/workflows/unit-tests.yml`) runs `ruff check .` and `pytest` on every push.

| Tool | Command | Purpose |
|------|---------|---------|
| XTCE validator | `python src/main/python/validate_xtce.py --input src/main/yamcs/mdb/hs2_mission.xml` | Checks an XTCE file is well-formed and consistent |
| F Prime -> XTCE converter | `python src/main/python/fprime_to_xtce.py --input <dictionary.json> --output <out.xml> --validate` | Converts an F Prime JSON dictionary. `fprime-yamcs` already has a built-in converter, so you rarely need this. |
| HS2 telemetry simulator | `python src/test/python/pipeline_testing/test_simulator.py --host 127.0.0.1 --port 10015 --rate 1` | Sends synthetic 22-byte housekeeping packets to a Yamcs UDP port |
| Yamcs sample simulator | `cd src/main/simulator && python simulator.py` | Replays `testdata.ccsds` to UDP 10015 and counts commands received on UDP 10025 |

More detail: `src/test/python/xtce_testing/README_FPRIME_TO_XTCE.md` and `src/test/python/pipeline_testing/README_PIPELINE.md`.

> **Note:** both simulators send to UDP port 10015, which belongs to the `myproject` instance in `src/main/yamcs/`. The launcher setup above only loads `fprime-project`, which listens on 50000/50002, so the simulators have nothing to talk to until that link is enabled. For live test data today, use the LedBlinker deployment, (or the Yamcs system parameters (`jvm`, `fs`) in Grafana once this read me is updated)

## Troubleshooting

| Symptom | Explanation and fix |
|---------|---------------------|
| Orange `UnexpectedSequenceCount` event after every command | Expected. Yamcs sends every command with sequence count 0, so F Prime's `ApidManager` logs the warning and resynchronizes its count (the APID 1 telemetry counter drops back to 1). |
| `Cannot lock interval ... for parameter group 0` in the Yamcs log | Raised by the parameter archive filler (`RealtimeArchiveFiller`). Cause not yet confirmed (suspected: the two telemetry links writing to the archive at the same time). It concerns the archive, not the command path. |
| Yamcs fails to start with a key/file error | `keyFile` in `yamcs.fprime-project.yaml` is wrong or the key file does not exist. See [step 3](#3-create-the-sdls-key). |
| `serverId` change has no effect | You edited a file that is not loaded, or edited the instance file instead of `yamcs.yaml`. Use the `ps` check in [step 5](#5-start-yamcs). |
| No telemetry, Links show 0 packets | Check the step 5 terminal for deployment errors (was it built in step 4?). If you run the deployment by hand, confirm it uses port 50000. |
| `permission denied` running Docker | Use `sudo docker ...`, or add your user to the `docker` group and log in again. |
| Grafana container name already in use | `sudo docker rm -f grafana-yamcs` and run it again. |
| `docker compose` is not a command | Use the `docker run` command in the Grafana section. |
| Grafana cannot reach Yamcs | The data source host must be reachable from the container: `localhost:8090` with `--network host`, `host.docker.internal:8090` otherwise. |