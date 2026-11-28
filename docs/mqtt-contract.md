# MIA MQTT Contract

> **Single source of truth for MQTT topics, payload schemas, QoS, and the confirmation
> boundary between `mia/lights/*`, `mia/car/*`, and `vehicle/cmd/{vin}/io`.**
>
> This document derives from and supplements `spec/interfaces/topics.md` (ADR-0017) and
> ADR-0026 (broker authentication and ACL). Code changes that add or remove a topic must
> update `spec/interfaces/topics.md` and this document in the same PR.

---

## 1. Topic namespace map

| Namespace | Governed by | Status |
|---|---|---|
| `vehicle/#` | ADR-0017 / `spec/interfaces/topics.md` | Contract |
| `device/#` | ADR-0017 / `spec/interfaces/topics.md` | Contract |
| `system/#` | ADR-0017 / `spec/interfaces/topics.md` | Contract |
| `mia/lights/#` | ADR-0017 / `spec/interfaces/topics.md` | Contract |
| `zigbee2mqtt/#` | External (zigbee2mqtt bridge) | Pass-through |
| `mia/telemetry/#` | Legacy – ESP32 firmware (issue #191) | To migrate → `vehicle/telemetry/{vin}/obd` |
| `mia/alerts/#` | Legacy – ESP32 firmware (issue #191) | To migrate → `vehicle/alerts/{vin}` |
| `mia/{device_id}/{layer}/{data_type}` | Legacy – FlatBuffers gateway | To migrate (issue #191) |
| `mia/camera/service/health` | Legacy – USB camera service | To migrate (issue #191) |
| `hardware/arduino/led/#` | Legacy – hardware bridge | To migrate (issue #191) |

---

## 2. Contract topics

### 2.1 Vehicle telemetry — `vehicle/telemetry/{vin}/obd`

| Property | Value |
|---|---|
| **Direction** | Android app → broker; Pi backend (OBD worker) → broker |
| **QoS** | 1 (at-least-once) |
| **Retained** | false |
| **Publisher** | `android`, `pi-backend` (ACL roles) |
| **Consumer** | Pi backend, any subscriber |

**Payload** – JSON, validated against `schemas/vehicle_telemetry_envelope.schema.json` for
Cycle 1 envelopes; plain OBD dict otherwise:

```json
{
  "schema_version": 1,
  "message_type": "vehicle.telemetry",
  "device_id": "esp32-obd-001",
  "timestamp": "2025-01-15T10:30:00Z",
  "source": "obd-elm327",
  "confidence": 0.95,
  "signals": {
    "ignition":        { "value": true,  "unit": "bool", "source": "obd", "confidence": 1.0 },
    "battery_voltage": { "value": 13.8,  "unit": "V",    "source": "obd", "confidence": 0.98 },
    "engine_rpm":      { "value": 2100,  "unit": "rpm",  "source": "obd", "confidence": 0.99 },
    "coolant_temp_c":  { "value": 95,    "unit": "°C",   "source": "obd", "confidence": 0.99 }
  }
}
```

Each `signal` object: `value` (number or boolean), `unit`, `source`, `confidence` (0–1). The
Cycle 1 envelope requires `ignition`, `battery_voltage`, `engine_rpm`, and `coolant_temp_c`.
Additional signals (`vehicle_speed`, `fuel_level`, `engine_load`, `throttle_pos`,
`intake_temp`) are allowed as `additionalProperties` in extended envelopes.

**Frequency**: 10 Hz for critical signals; 1 Hz for ancillary signals.

---

### 2.2 Vehicle alerts — `vehicle/alerts/{vin}`

| Property | Value |
|---|---|
| **Direction** | Android app → broker; Pi backend → broker |
| **QoS** | 2 (exactly-once) |
| **Retained** | true |
| **Publisher** | `android`, `pi-backend` |
| **Consumer** | Android app, any subscriber |

One message per alert occurrence. The Android app does not republish sustained-condition reminders
(REQ-AND-019); those refresh the local notification only.

```json
{
  "severity": "warning",
  "code": "FUEL_LOW",
  "message": "Palivo dochází. Nejbližší čerpačka 4 km.",
  "action_required": true,
  "timestamp": "2025-01-15T10:30:00Z"
}
```

`severity`: `"warning"` | `"error"` | `"critical"`. `code` values:
`FUEL_LOW`, `ENGINE_OVERHEAT`, `BATTERY_LOW`, `BATTERY_HIGH`, `RPM_HIGH`, `DTC_DETECTED`.

---

### 2.3 ANPR events — `vehicle/events/{vin}/anpr`

| Property | Value |
|---|---|
| **Direction** | Android app → broker |
| **QoS** | 2 |
| **Retained** | false |
| **Publisher** | `android` |
| **Consumer** | Pi backend |

```json
{
  "plate_hash": "hmac-sha256-hex",
  "confidence": 0.92,
  "snapshot_id": "uuid-v4",
  "location": { "lat": 49.1951, "lng": 16.6068 },
  "timestamp": "2025-01-15T10:30:00Z"
}
```

The raw plate value is never transmitted; `plate_hash` is HMAC-SHA-256 over the plate string.

---

### 2.4 Device state — `device/state/{node-id}`

| Property | Value |
|---|---|
| **Direction** | Any node → broker |
| **QoS** | 1 |
| **Retained** | true |
| **Publisher** | `pi-backend`, `android` (via `device/health/+`) |
| **Frequency** | Every 30 s |

```json
{
  "node_id": "esp32-obd-001",
  "rssi": -45,
  "battery_level": 85,
  "fw_version": "1.0.0",
  "uptime": 86400,
  "timestamp": "2025-01-15T10:30:00Z"
}
```

---

### 2.5 IO commands — `vehicle/cmd/{vin}/io`

| Property | Value |
|---|---|
| **Direction** | Pi backend → ESP32 |
| **QoS** | 1 |
| **Retained** | false |
| **Publisher** | `pi-backend` **only** |
| **Safety class** | `confirm` |

```json
{
  "relay_1": "on",
  "led_status": "green",
  "buzzer": "short",
  "timestamp": "2025-01-15T10:30:00Z"
}
```

`relay_1`: `"on"` | `"off"`. `led_status`: `"green"` | `"yellow"` | `"red"` | `"off"`.
`buzzer`: `"short"` | `"long"` | `"off"`.

The ACL (ADR-0026) allows only `pi-backend` to publish here. No Android client, ESP32
firmware, or phone assistant may write this topic. A human-confirmed command from the
voice pipeline or phone assistant reaches this topic through the Pi REST API, which holds
the `pi-backend` MQTT role.

---

### 2.6 Session events — `system/session/{session-id}`

| Property | Value |
|---|---|
| **Direction** | Pi backend → all clients |
| **QoS** | 1 |
| **Retained** | false |
| **Publisher** | `pi-backend` |

```json
{
  "event": "created",
  "session_id": "uuid-v4",
  "timestamp": "2025-01-15T10:30:00Z"
}
```

`event`: `"created"` | `"handoff"` | `"resumed"` | `"ended"`.

---

### 2.7 System health — `system/health/{device-id}`

| Property | Value |
|---|---|
| **QoS** | 1 |
| **Retained** | true |
| **Frequency** | Every 60 s |
| **Publisher** | `pi-backend` |

---

### 2.8 Device discovery — `system/discovery/{device-type}`

| Property | Value |
|---|---|
| **QoS** | 0 |
| **Retained** | false |
| **Frequency** | On startup; every 5 min |

---

### 2.9 OTA updates — `system/ota/{device-id}`

| Property | Value |
|---|---|
| **QoS** | 2 |
| **Retained** | false |
| **Direction** | Pi backend → target device |
| **Publisher** | `pi-backend` |
| **Safety class** | `confirm` |

---

### 2.10 Privacy retention — `privacy/retention/{device-id}`

| Property | Value |
|---|---|
| **QoS** | 2 |
| **Retained** | false |
| **Direction** | Android → all devices |
| **Publisher** | `android` |

```json
{
  "data_type": "anpr",
  "retention_hours": 72,
  "records_deleted": 150,
  "timestamp": "2025-01-15T10:30:00Z"
}
```

`data_type`: `"anpr"` | `"telemetry"` | `"clips"`.

---

### 2.11 Security audit — `security/audit/{device-id}`

| Property | Value |
|---|---|
| **QoS** | 1 |
| **Retained** | true |
| **Retention** | 30 days |
| **Publisher** | `pi-backend`, `android` |

---

### 2.12 Home lights — `mia/lights/*`

The light topics cross into the OpenClaw home-automation system (outside this repository) and
zigbee2mqtt. No MIA service on the Pi reads them; the Pi does not publish them. They keep their
`mia/lights/` prefix to avoid breaking the light engine. The phone assistant (android-assistant
`mqtt_publish`) and the voice pipeline's light feedback are the only publishers.

| Topic | Payload | Publisher | Consumer | Safety class |
|---|---|---|---|---|
| `mia/lights/mood` | `{"mood": "<name>"}` | phone-assistant | light engine | `direct` |
| `mia/lights/effect` | `{"effect": "rainbow\|pulse\|breathe\|flash\|wave", "duration": <s>}` | phone-assistant | light engine | `direct` |
| `mia/lights/off` | _(empty)_ | phone-assistant | light engine | `direct` |
| `mia/lights/sound` | `{"enabled": <bool>, "mode": "<name>", "sensitivity": <0..1>}` | phone-assistant | light engine | `direct` |

**QoS**: 0 for all light topics (a lost change is harmless; the next one replaces it).  
**Retained**: false.

Mood names come from the mcp-prompts prompt `openclaw-home-command-interpreter`.

---

## 3. FlatBuffers telemetry (ZeroMQ, not MQTT)

The ESP32 passive CAN sniffer emits raw JSON `can_frame` lines over UART. The Pi serial bridge
reads them and publishes on ZeroMQ PUB port 5556 (`mcu/telemetry`). The vehicle telemetry PUB
runs on port 5557 (`ZMQ_VEHICLE_PORT`) and carries FlatBuffers-encoded frames with the
`MIAV` file identifier (see `schemas/voice.fbs` for the envelope format; vehicle data uses a
Citroën codec in `schemas/generated/python/Mia/vehicle_codec.py`).

These are **ZeroMQ topics, not MQTT**. They do not go through the broker and are not subject
to the ACL.

---

## 4. Legacy ESP32 topics (pending migration — issue #191)

The ESP32 OBD firmware (`apps/esp32/firmware-obd`) publishes on legacy prefixes until migrated:

| Legacy topic | Maps to (future) | Published by | QoS |
|---|---|---|---|
| `mia/telemetry/{device-id}` | `vehicle/telemetry/{vin}/obd` | `esp32-obd` | 0 |
| `mia/alerts/fuel` | `vehicle/alerts/{vin}` | `esp32-obd` | 1 |
| `mia/alerts/coolant` | `vehicle/alerts/{vin}` | `esp32-obd` | 1 |
| `mia/alerts/rpm` | `vehicle/alerts/{vin}` | `esp32-obd` | 1 |

The `esp32-obd` ACL role is scoped to `mia/telemetry/#` and `mia/alerts/#` only. When migration
is complete the role will be updated to `vehicle/telemetry/+/obd` and `vehicle/alerts/+`.

Legacy telemetry payload (sent by `telemetry_fanout_task` in `main.c`):

```json
{
  "rpm": 2100,
  "speed": 87,
  "coolant": 95,
  "fuel": 23,
  "load": 45,
  "throttle": 12,
  "intake": 28,
  "timestamp": 123456
}
```

Alert payload (sent by `ai_servis_obd_check_alerts`):

```json
{
  "severity": "warning",
  "param": "fuel_level",
  "value": 18,
  "threshold": 20,
  "timestamp": 123456
}
```

Alert thresholds: fuel < 20 %, coolant > 105 °C, RPM > 6000.

---

## 5. Confirmation boundary

The confirmation boundary separates topics that the phone assistant and voice pipeline may
publish immediately from those that require a human confirmation token routed through the Pi.

```
phone-assistant / voice pipeline
        │
        ├─── mia/lights/#  ──────────────────► light engine      (direct: no confirm)
        │
        └─── vehicle/cmd/{vin}/io  ──────────► REFUSED by ACL
        └─── zigbee2mqtt/+/set     ──────────► needs confirm
        └─── system/ota/#          ──────────► needs confirm
                 │
                 ▼
           Pi REST API  (holds pi-backend MQTT role)
                 │
                 └──► vehicle/cmd/{vin}/io  ──► ESP32
                 └──► zigbee2mqtt/+/set     ──► zigbee2mqtt
```

**Rules:**

1. `mia/lights/*` — safety class `direct`. The phone assistant and voice pipeline publish
   without asking. The ACL enforces this boundary: only `phone-assistant` may write
   `mia/lights/#`; it cannot write any other topic.

2. `vehicle/cmd/{vin}/io` — safety class `confirm`. Only `pi-backend` may publish it. Any
   confirmed car command from the phone assistant or voice pipeline travels through the Pi
   API (`POST /command`), which applies its own authorization before forwarding to MQTT.

3. `zigbee2mqtt/+/set` — safety class `confirm`. The Pi API acts as the confirmation gate;
   the phone assistant cannot write zigbee topics directly on the secure broker.

4. Everything outside `mia/lights/#` and `vehicle/cmd/{vin}/io` is undefined for
   `phone-assistant` and `esp32-obd`. The broker drops their publishes silently.

---

## 6. QoS reference

| Class | Use |
|---|---|
| **QoS 0** | Light changes, non-critical telemetry, discovery |
| **QoS 1** | OBD telemetry stream, device state, session events, health |
| **QoS 2** | Commands (IO, OTA), alerts, ANPR events, security/audit |

---

## 7. Retained-message policy

Retained messages act as a last-known-good value for a subscriber that connects late.

| Topic pattern | Retained |
|---|---|
| `vehicle/alerts/{vin}` | true |
| `device/state/{node-id}` | true |
| `system/health/{device-id}` | true |
| `security/audit/{device-id}` | true |
| All other contract topics | false |

Retained messages must be cleared with an empty payload publish when a device is decommissioned.

---

## 8. Related documents

- `spec/interfaces/topics.md` — the upstream topic contract (ADR-0017)
- `spec/decisions/0017-mqtt-topic-namespace.md`
- `spec/decisions/0026-mqtt-broker-users-and-topic-acl.md`
- `infra/edge/pi-gateway/services/mosquitto/acl` — broker ACL (the enforcement of this document)
- `schemas/vehicle_telemetry_envelope.schema.json` — Cycle 1 JSON schema
- `schemas/voice.fbs` — FlatBuffers envelope (ZeroMQ, not MQTT)
