# highlightreel. Works from WSL and from Windows (Chocolatey make): either way it runs the
# Windows Python in .venv, because the app must run on Windows next to the game.
#
#   make setup            venv, packages, config.toml (first time)
#   make run              watch ESO and save clips (Ctrl+C stops)
#   make watch            watch and print only, no OBS
#   make monitors         list screens; then e.g. make run MONITOR=1
#   make check-obs        test the OBS connection and replay buffer
#   make fake             no game: fake a 3x streak and save a real clip (KILLS=5 for more)
#   make fake DUEL=60     no game: fake a 60 s duel and save the whole thing
#   make snap             grab the strip region to logs/ and decode it
#   make addon            copy the addon into ESO's AddOns folder
#   make replay LOG=logs/2026-12-13.jsonl
#   make test

PY := .venv/Scripts/python.exe
BOOT_PY ?= py.exe -3.13
MONITOR ?=
KILLS ?= 3
DUEL ?=
LOG ?=

APP := $(PY) -m highlightreel $(if $(MONITOR),--monitor $(MONITOR),)

.PHONY: help setup run watch monitors check-obs fake snap addon replay test

help:
	@echo "make setup | run | watch | monitors | check-obs | fake | snap | addon | replay LOG=... | test"
	@echo "options: MONITOR=n  KILLS=n  DUEL=seconds"

setup:
	$(BOOT_PY) -m venv .venv
	$(PY) -m pip install -q -e ".[dev]"
	$(PY) -c "import os, shutil; os.path.exists('config.toml') or shutil.copy('config.example.toml', 'config.toml')"
	@echo "ready. Set your OBS password in config.toml, then: make check-obs"

run:
	$(APP) run

watch:
	$(APP) run --no-obs

monitors:
	$(APP) monitors

check-obs:
	$(APP) check-obs

fake:
	$(APP) fake $(KILLS) $(if $(DUEL),--duel $(DUEL),)

snap:
	$(APP) snap

addon:
	$(APP) install-addon

replay:
	$(if $(LOG),,$(error give LOG=logs/<day>.jsonl))
	$(APP) replay $(LOG)

test:
	$(PY) -m pytest -q
