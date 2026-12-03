# Architecture decision records

Each file records one decision: what was decided, why, and what it costs. A decision
that changes gets a new record that supersedes the old one; old records are not edited
beyond their status line.

| ADR | Decision | Status |
|---|---|---|
| [0001](0001-record-decisions-and-keep-the-backlog-in-issues.md) | Record decisions as ADRs; keep the backlog in GitHub Issues | Accepted |
| [0002](0002-separate-requirements-code-and-tests.md) | Separate requirements, production code and tests at the top level | Accepted |
| [0003](0003-zeromq-control-plane-and-telemetry.md) | ZeroMQ control plane on 5555, telemetry PUB/SUB on 5556 | Accepted |
| [0004](0004-flatbuffers-wire-format.md) | FlatBuffers wire format with committed bindings | Accepted |
| [0005](0005-raspberry-pi-edge-with-fastapi-gateway.md) | Raspberry Pi 4B edge runtime with a FastAPI gateway on 8000 | Accepted |
| [0006](0006-passive-vehicle-access-by-default.md) | Vehicle access is passive by default | Accepted |
| [0007](0007-simulation-fallback-for-hardware.md) | Hardware code must fall back to simulation | Accepted |
| [0008](0008-audi-a4-8h-primary-citroen-secondary.md) | Audi A4 Cabriolet 8H is the primary vehicle; Citroën C4 is secondary on 5557 | Accepted |
| [0009](0009-canonical-vehicle-telemetry-envelope.md) | Canonical vehicle telemetry envelope v1 | Accepted |
| [0010](0010-evidence-based-requirement-status.md) | Requirement status is evidence-based | Accepted |
| [0011](0011-voice-state-machine-single-source.md) | One voice state machine is the single source of commands and feedback | Proposed |
| [0012](0012-voice-confirmation-window-and-action-classes.md) | Uncertain voice commands run after a 5 s window, by action class | Proposed |
| [0013](0013-message-envelope-and-abstract-channel.md) | Message envelope and an abstract channel for voice and console traffic | Proposed |
| [0014](0014-voice-data-and-privacy.md) | Voice data stays local, with a bounded retention | Proposed |
| [0015](0015-personas-are-data.md) | Personas are data, not code | Accepted |
| [0016](0016-android-reaches-the-pi-over-plain-http.md) | The Android app reaches the Pi over plain HTTP, with the API key in a header | Accepted |
| [0017](0017-mqtt-topic-namespace.md) | One MQTT topic contract: `spec/interfaces/topics.md` | Proposed |
| [0018](0018-per-install-plate-key-and-black-book.md) | Plate hashes use a per-install key; the black book outlives retention | Proposed |
| [0019](0019-voice-settings-live-on-the-pi.md) | Voice settings live on the Pi, are read back by peers and persist | Proposed |
| [0020](0020-the-voice-router-owns-the-machine.md) | The voice router owns the machine; mia-api relays /ws/voice to it over ZeroMQ | Proposed |
| [0021](0021-phone-microphone-streaming.md) | The car's microphone is the phone's, streamed to the Pi | Accepted |
| [0022](0022-claude-agent-dispatch.md) | Fixed, read-only Claude Code dispatch for unmatched voice intents | Accepted |
| [0023](0023-phone-driven-software-update.md) | The phone updates the Pi: a verified package streamed over SSH | Proposed |
| [0024](0024-account-vehicle-and-pi-identity.md) | MIA account, vehicle and Pi identity boundaries | Accepted |
| [0025](0025-vehicle-onboarding.md) | Vehicle onboarding: a server-signed grant authorizes first contact and pairing | Proposed |
| [0026](0026-mqtt-broker-users-and-topic-acl.md) | MQTT broker: one user per client role, with a topic ACL | Proposed |
| [0027](0027-vercel-is-the-primary-web-address.md) | Vercel is the primary web address; GitHub Pages is a mirror | Accepted |
| [0028](0028-in-app-ssh-terminal.md) | The app has an SSH terminal to the Pi, separate from the update key | Proposed |
| [0029](0029-pi-web-console.md) | The Pi serves its own web console (settings, live voice and agent handoffs, setup checklist), read-only toward the car, local by default | Proposed |
| [0030](0030-mia-product-mark-and-suzmatra-maker-mark.md) | MIA is the product mark in every header and footer; SUZMATRA is the maker's mark; the homepage is black and gold | Accepted |
| [0031](0031-audio-routing-bluetooth-usb-jack-and-phone.md) | MIA is heard on the best speaker there is (Bluetooth via BlueALSA, USB, jack, or the phone) and hears the microphone the driver chose | Accepted |
| [0032](0032-voice-alerts-and-driver-hints.md) | MIA speaks unasked only for alerts (Pi, speaker, car link) and setup hints; the Pi warns from car data while no phone is connected | Proposed |
| [0033](0033-schema-versioning-and-evolution.md) | Version protocols at the envelope boundary; evolve FlatBuffers additively against frozen baselines | Accepted |

## Template

```markdown
# NNNN. Title

- Status: Proposed | Accepted | Superseded by NNNN
- Date: YYYY-MM-DD
- Requirements: REQ-...

## Context
Why a decision is needed and what constrains it.

## Decision
What we do.

## Consequences
What gets easier, what gets harder, what we now must keep true.

## Sources
Where the decision is evidenced (code, docs, commits).
```
