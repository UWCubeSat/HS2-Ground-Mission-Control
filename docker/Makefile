# Containerized Yamcs, Mosquitto, Grafana and simulators. An alternative to `./mvnw yamcs:run`;
# the Maven workflow in the top-level README is unchanged. Run `make` for the list.
# Written for GNU Make 3.81 (macOS default), so no .ONESHELL.

SHELL := /bin/bash
MAKEFLAGS += --no-builtin-rules

COMPOSE        := docker compose
COMPOSE_ALL    := docker compose --profile '*'
YAMCS_URL      ?= http://localhost:8090
YAMCS_INSTANCE ?= myproject
MQTT_LINK      ?= tmtc
GRAFANA_PORT   ?= 3000
export GRAFANA_PORT
SMOKE_COUNT    ?= 10

# Local development key for the SDLS tc_frames link. Gitignored, never committed.
SDLS_KEY       ?= ../src/main/yamcs/etc/sdls-presharedkey-256bit

# Extra flags for the simulator / pytest targets, e.g. make sim-mqtt ARGS="--rate 5 --verbose"
ARGS ?=

.DEFAULT_GOAL := help

REPO_API = http://localhost:$(GRAFANA_PORT)/apis/provisioning.grafana.app/v0alpha1/namespaces/default/repositories
GRAFANA_USER ?= $(shell sed -n 's/^admin_user *= *//p' grafana/grafana.ini)
GRAFANA_PASSWORD ?= $(shell sed -n 's/^admin_password *= *//p' grafana/grafana.ini)
GRAFANA_AUTH = -u "$(GRAFANA_USER):$(GRAFANA_PASSWORD)"

YAMCS_USER     ?= grafana
YAMCS_PASSWORD ?= $(GRAFANA_PASSWORD)
YAMCS_CURL      = curl -u "$(YAMCS_USER):$(YAMCS_PASSWORD)"

# Usage: $(call print_message,ANSI_COLOR_CODE,Your message here)
define print_message
	@printf "\033[$(1)m%s\033[0m\n" "$(2)"
endef

.PHONY: help all up down clean status logs \
        yamcs-mqtt-install sdls-key yamcs-up yamcs-down yamcs-restart yamcs-logs yamcs-shell \
        mosquitto-up mosquitto-down mosquitto-logs mqtt-link-reset \
        grafana-up grafana-down grafana-restart grafana-logs grafana-shell grafana-connect \
        sim-mqtt sim-udp test smoke-test build

##@ Everything

all: up sim-mqtt ## start Mosquitto + Yamcs + Grafana, then run the MQTT simulator in the foreground

up: mosquitto-up yamcs-up grafana-up ## start Mosquitto, Yamcs and Grafana in the background

down: ## stop and remove every container from this setup (data volumes are kept)
	$(call print_message,33,Stopping all hs2-gmc containers...)
	$(COMPOSE_ALL) down --remove-orphans

clean: ## down, plus delete the Yamcs/Mosquitto/Grafana data volumes and the built images
	$(call print_message,33,Removing hs2-gmc containers, volumes and images...)
	$(COMPOSE_ALL) down --volumes --remove-orphans --rmi local
	$(call print_message,32,Done. Host target/ from Maven runs is untouched.)

build: ## rebuild the Yamcs, Grafana and Python images
	$(COMPOSE_ALL) build yamcs grafana sim-mqtt

status: ## show running containers and the Yamcs MQTT link status
	@$(COMPOSE_ALL) ps
	@printf "Yamcs link %s: " "$(MQTT_LINK)"; \
	  $(YAMCS_CURL) -fsS "$(YAMCS_URL)/api/links/$(YAMCS_INSTANCE)/$(MQTT_LINK)" 2>/dev/null \
	    | grep -oE '"(status|dataInCount)": *"?[A-Za-z0-9]+' | tr -d '"' | tr '\n' ' ' \
	  || printf "Yamcs not reachable at %s" "$(YAMCS_URL)"; echo

logs: ## follow logs from all running containers
	$(COMPOSE_ALL) logs -f

##@ Yamcs

# Host `./mvnw` runs need org.yamcs:yamcs-mqtt:0.2.2-hs2 in ~/.m2. The Yamcs image
# builds it (clone + inline patch + mvn install) while compiling, so copy it out of there.
yamcs-mqtt-install: ## copy the patched yamcs-mqtt from the Yamcs image into ~/.m2 (for host ./mvnw runs)
	$(COMPOSE) build yamcs
	@mkdir -p "$(HOME)/.m2/repository/org/yamcs"
	docker run --rm --entrypoint tar hs2-gmc-yamcs -C /root/.m2/repository/org/yamcs -cf - yamcs-mqtt \
	  | tar -xf - -C "$(HOME)/.m2/repository/org/yamcs"
	@printf "\033[32m%s\033[0m\n" "Installed yamcs-mqtt-0.2.2-hs2 into $(HOME)/.m2"

sdls-key: ## generate a random SDLS pre-shared key for local dev if one is missing
	@if [ -f "$(SDLS_KEY)" ]; then \
	  if [ "$$(wc -c < "$(SDLS_KEY)")" -ne 32 ]; then \
	    printf "\033[31m%s\033[0m\n" "Existing $(SDLS_KEY) is not 32 bytes; refusing to overwrite it. Replace it with a raw 32-byte key or remove it to generate one."; \
	    exit 1; \
	  fi; \
	else \
	  umask 077; \
	  mkdir -p "$$(dirname "$(SDLS_KEY)")"; \
	  head -c 32 /dev/urandom > "$(SDLS_KEY)"; \
	  chmod 600 "$(SDLS_KEY)"; \
	  printf "\033[33m%s\033[0m\n" "Generated $(SDLS_KEY) (gitignored; do not commit)"; \
	fi

yamcs-up: sdls-key ## build and start Yamcs in the background (waits until the web UI answers)
	$(call print_message,36,Building and starting Yamcs (first build downloads Maven deps and takes a few minutes)...)
	$(COMPOSE) up -d --build --wait --wait-timeout 300 yamcs
	$(call print_message,32,Yamcs is up: $(YAMCS_URL))

yamcs-down: ## stop Yamcs
	$(COMPOSE) rm -f -s yamcs

yamcs-restart: yamcs-down yamcs-up ## rebuild and restart Yamcs (picks up config/MDB edits)

yamcs-logs: ## follow Yamcs logs
	$(COMPOSE) logs -f yamcs

yamcs-shell: ## open a shell in the running Yamcs container
	$(COMPOSE) exec yamcs bash

##@ Mosquitto (test broker)

mosquitto-up: ## start the Mosquitto test broker on localhost:1883
	$(COMPOSE) up -d --wait mosquitto
	$(call print_message,32,Mosquitto is up on localhost:1883)

mosquitto-down: ## stop Mosquitto
	$(COMPOSE_ALL) rm -f -s mosquitto

mosquitto-logs: ## follow Mosquitto logs
	$(COMPOSE_ALL) logs -f mosquitto

# The Yamcs MQTT link does not retry a failed first connection. If Yamcs (in Docker
# or via Maven) started before the broker, bounce the link so it reconnects.
mqtt-link-reset:
	@status=$$($(YAMCS_CURL) -fsS "$(YAMCS_URL)/api/links/$(YAMCS_INSTANCE)/$(MQTT_LINK)" 2>/dev/null \
	    | grep -oE '"status": *"[A-Z]+"' | grep -oE '[A-Z]+' ); \
	if [ -n "$$status" ] && [ "$$status" != "OK" ]; then \
	  printf "\033[33m%s\033[0m\n" "Yamcs link $(MQTT_LINK) is $$status, re-enabling it..."; \
	  $(YAMCS_CURL) -fsS -X POST "$(YAMCS_URL)/api/links/$(YAMCS_INSTANCE)/$(MQTT_LINK):disable" >/dev/null; \
	  $(YAMCS_CURL) -fsS -X POST "$(YAMCS_URL)/api/links/$(YAMCS_INSTANCE)/$(MQTT_LINK):enable" >/dev/null; \
	fi; true

##@ Grafana

grafana-up: ## build and start Grafana with the Yamcs plugin (waits until it answers)
	@chmod -R a+rwX grafana/dashboards
	$(call print_message,36,Building and starting Grafana...)
	$(COMPOSE) up -d --build --wait --wait-timeout 180 grafana
	$(call print_message,32,Grafana is up: http://localhost:$(GRAFANA_PORT))
	@$(MAKE) --no-print-directory grafana-connect

grafana-down: ## stop Grafana (dashboards and users are kept)
	$(COMPOSE_ALL) rm -f -s grafana renderer

grafana-restart: grafana-down grafana-up ## restart Grafana (picks up grafana.ini and provisioning edits)

grafana-logs: ## follow Grafana logs
	$(COMPOSE_ALL) logs -f grafana renderer

grafana-shell: ## open a shell in the running Grafana container
	$(COMPOSE_ALL) exec grafana bash

define REPO_JSON
{
  "apiVersion": "provisioning.grafana.app/v0alpha1",
  "kind": "Repository",
  "metadata": { "name": "hs2-local" },
  "spec": {
    "title": "HS2 dashboards",
    "type": "local",
    "local": { "path": "/etc/grafana/dashboards" },
    "sync": { "enabled": true, "intervalSeconds": 60, "target": "folder" },
    "workflows": ["write"]
  }
}
endef
export REPO_JSON

grafana-connect: ## let UI saves write to grafana/dashboards (run once)
	@curl -fs $(GRAFANA_AUTH) $(REPO_API)/hs2-local >/dev/null \
	|| curl -fsS $(GRAFANA_AUTH) \
	     -H "Content-Type: application/json" \
	     -d "$$REPO_JSON" \
	     $(REPO_API) >/dev/null

##@ Simulators (ARGS="..." adds flags; Ctrl+C stops)

sim-mqtt: mosquitto-up mqtt-link-reset ## run mqtt_simulator.py against the Mosquitto container
	$(call print_message,36,Publishing to Mosquitto topic yamcs-tm. Watch it in $(YAMCS_URL))
	$(COMPOSE) run --rm sim-mqtt $(ARGS)

sim-udp: ## run the deprecated UDP simulator.py (needs the udp-in link re-enabled in yamcs.myproject.yaml)
	$(call print_message,33,Sending to yamcs:10015/udp. Yamcs only ingests it if the udp-in link is uncommented.)
	$(COMPOSE) run --rm sim-udp $(ARGS)

##@ Tests

test: ## run the Python unit tests (src/test/python) in a container
	$(COMPOSE) run --rm pytest $(ARGS)

smoke-test: mosquitto-up yamcs-up ## end to end: send SMOKE_COUNT packets via the MQTT sim and check Yamcs received them
	@$(MAKE) --no-print-directory mqtt-link-reset
	@before=$$($(YAMCS_CURL) -fsS "$(YAMCS_URL)/api/links/$(YAMCS_INSTANCE)/$(MQTT_LINK)" | grep -oE '"dataInCount": *"?[0-9]+' | grep -oE '[0-9]+$$'); \
	before=$${before:-0}; \
	$(COMPOSE) run --rm sim-mqtt --rate 5 --count $(SMOKE_COUNT) || exit 1; \
	sleep 2; \
	after=$$($(YAMCS_CURL) -fsS "$(YAMCS_URL)/api/links/$(YAMCS_INSTANCE)/$(MQTT_LINK)" | grep -oE '"dataInCount": *"?[0-9]+' | grep -oE '[0-9]+$$'); \
	after=$${after:-0}; got=$$((after - before)); \
	if [ "$$got" -ge "$(SMOKE_COUNT)" ]; then \
	  printf "\033[32m%s\033[0m\n" "PASS: Yamcs link $(MQTT_LINK) received $$got packets"; \
	else \
	  printf "\033[31m%s\033[0m\n" "FAIL: Yamcs link $(MQTT_LINK) received $$got of $(SMOKE_COUNT) packets"; exit 1; \
	fi

##@ Help

help: ## show this help
	@awk 'BEGIN {FS = ":.*##"; printf "Usage: make \033[36m<target>\033[0m [ARGS=\"...\"]\n"} \
	  /^##@/ {printf "\n\033[1m%s\033[0m\n", substr($$0, 5)} \
	  /^[a-zA-Z_-]+:.*##/ {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)