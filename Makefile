.PHONY: all help init setup setup-dev build build-dev run run-dev stop logs logs-frontend \
	logs-backend logs-worker shell-frontend shell-backend test install android-init keystore apk \
	install-apk logcat dev web-build

all: help

uid := $(shell id -u)
gid := $(shell id -g)

PROJECT_NAME := murmur

# Machine-specific settings, not in git: local.mk (e.g. KEYSTORE, KEY_ALIAS,
# APP_ID, ANDROID_HOME) and server.mk (e.g. DATA_DIR, MURMUR_MODELS_DIR). Use
# ?= in them so environment variables still win.
-include local.mk
-include server.mk

DATA_DIR ?= $(CURDIR)/data
export MURMUR_DATA_DIR ?= $(DATA_DIR)
# Whisper models, downloaded once by the worker (about 0.5 GB for small).
export MURMUR_MODELS_DIR ?= $(CURDIR)/models

# Android build: local SDK, no Android Studio needed.
export ANDROID_HOME ?= /opt/Android/SDK
BUILD_TOOLS ?= $(lastword $(sort $(wildcard $(ANDROID_HOME)/build-tools/*)))

# `make run localdb=1` also starts the bundled Postgres (profile localdb).
PROD_PROFILES := --profile prod $(if $(localdb),--profile localdb)

# Release signing key: generated once with `make keystore` (or an existing
# keystore set in local.mk), kept outside git. Android only installs updates
# signed with the same key, so back it up.
KEYSTORE ?= $(HOME)/.android/murmur-release.jks
KEY_ALIAS ?= murmur

# Android application id of the APK. Empty: the default in
# frontend/android/app/build.gradle. Set it (e.g. in local.mk) to build your
# own fork under your own id, or to keep updating an install made under
# another id: Android only updates an app with the same id and signing key.
APP_ID ?=

UNSIGNED_APK := frontend/android/app/build/outputs/apk/release/app-release-unsigned.apk
APK := build/murmur.apk

# --- Server (docker) ---

# Create the data dir as the current user; a bind mount of a missing dir
# would otherwise be created by docker as root and be unwritable.
init:
	@mkdir -p "$(MURMUR_DATA_DIR)" "$(MURMUR_MODELS_DIR)"
	@echo "Data directory ready: $(MURMUR_DATA_DIR) (models: $(MURMUR_MODELS_DIR))"

setup: build
setup-dev: build-dev

build:
	uid=$(uid) gid=$(gid) docker compose -p $(PROJECT_NAME) --profile prod build

build-dev:
	uid=$(uid) gid=$(gid) docker compose -p $(PROJECT_NAME) --profile dev build

run:
	$(MAKE) init
	$(MAKE) stop
	@if [ -z "$$(docker images -q murmur-backend)" ]; then $(MAKE) build; fi
	docker compose -p $(PROJECT_NAME) $(PROD_PROFILES) up -d

run-dev:
	$(MAKE) init
	$(MAKE) stop
	@if [ -z "$$(docker images -q murmur-backend-dev)" ]; then $(MAKE) build-dev; fi
	docker compose -p $(PROJECT_NAME) --profile dev up

stop:
	@docker compose -p $(PROJECT_NAME) --profile dev down 2>/dev/null || true
	@docker compose -p $(PROJECT_NAME) --profile prod down 2>/dev/null || true
	@docker compose -p $(PROJECT_NAME) --profile localdb down 2>/dev/null || true

logs: logs-frontend logs-backend logs-worker

logs-frontend:
	@docker logs murmur-frontend

logs-backend:
	@docker logs murmur-backend

logs-worker:
	@docker logs murmur-worker

shell-frontend:
	@docker exec -it murmur-frontend /bin/sh

shell-backend:
	@docker exec -it murmur-backend /bin/sh

# Runs the backend tests inside the dev container (start it with make run-dev).
test:
	docker exec murmur-backend-dev python -m pytest -q -p no:cacheprovider

# --- Phone app ---

install:
	cd frontend && npm install

android-init:
	@test ! -d frontend/android || { echo "frontend/android already exists"; exit 1; }
	cd frontend && npm run build:app && npx cap add android
	@echo "Android project created. Commit frontend/android."

keystore:
	@test ! -f "$(KEYSTORE)" || { echo "$(KEYSTORE) already exists, not overwriting"; exit 1; }
	keytool -genkeypair -v -keystore "$(KEYSTORE)" -alias $(KEY_ALIAS) \
		-keyalg RSA -keysize 4096 -validity 36500 -dname "CN=murmur"
	@echo "Back up $(KEYSTORE) and its password. Losing it means reinstalling the app."

apk:
	@test -d frontend/android || { echo "Run make android-init first"; exit 1; }
	@test -f "$(KEYSTORE)" || { echo "Run make keystore first"; exit 1; }
	cd frontend && npm run build:app && npx cap sync android
	cd frontend/android && ./gradlew assembleRelease $(if $(APP_ID),-PmurmurAppId=$(APP_ID))
	mkdir -p build
	"$(BUILD_TOOLS)/zipalign" -p -f 4 $(UNSIGNED_APK) build/murmur-aligned.apk
	"$(BUILD_TOOLS)/apksigner" sign --ks "$(KEYSTORE)" --ks-key-alias $(KEY_ALIAS) \
		--out $(APK) build/murmur-aligned.apk
	"$(BUILD_TOOLS)/apksigner" verify $(APK)
	@echo "Signed APK: $(APK) (app id: $(or $(APP_ID),default from build.gradle))"

install-apk:
	"$(ANDROID_HOME)/platform-tools/adb" install -r $(APK)

logcat:
	"$(ANDROID_HOME)/platform-tools/adb" logcat -s MurmurRecorder MurmurStore MurmurSync Capacitor

# --- Web without docker ---

dev:
	cd frontend && npm run dev

web-build:
	cd frontend && npm run build

help:
	@echo "murmur"
	@echo ""
	@echo "Server (docker):"
	@echo "  make run-dev        backend (SQLite, dev key) + frontend with hot reload"
	@echo "  make run            production containers (needs MURMUR_* settings, see README;"
	@echo "                      localdb=1 also starts the bundled Postgres)"
	@echo "  make build[-dev]    build images"
	@echo "  make stop           stop all murmur containers"
	@echo "  make logs           container logs"
	@echo "  make test           backend tests in the running dev container"
	@echo ""
	@echo "Phone app:"
	@echo "  make install        npm install in frontend/ (also links the recorder plugin)"
	@echo "  make android-init   once: generate the Capacitor Android project (frontend/android)"
	@echo "  make keystore       once: create the release signing key at $(KEYSTORE)"
	@echo "  make apk            build and sign $(APK) (asks for the keystore password)"
	@echo "  make install-apk    install $(APK) on the USB-connected phone via adb"
	@echo "  make logcat         follow the recorder's log on the connected phone"
	@echo ""
	@echo "Web without docker:"
	@echo "  make dev            vite dev server (capture screen: /capture.html, fake recorder)"
	@echo "  make web-build      production web build into frontend/dist"
