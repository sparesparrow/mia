# 0033. Schema versioning and evolution policy

- Status: Accepted
- Date: 2026-12-03
- Requirements: REQ-AUTO-008, REQ-AUTO-010, REQ-AND-012, REQ-NET-008, REQ-NET-009
- Supersedes: none; clarifies ADR-0004 and ADR-0009

## Context

MIA has more than one wire contract. FlatBuffers messages are used for compact binary
communication, the Cycle 1 vehicle telemetry envelope is JSON, and voice peers exchange
a versioned FlatBuffers envelope. A single schema_version field in every root table
would duplicate information for enveloped messages and would not help existing direct
FlatBuffers roots such as the CTEL telemetry transport.

Consumers also need a deterministic rule for additive fields, enum evolution, incompatible
changes and generated bindings. The current implementation already has two versioning
patterns: Envelope.version in schemas/voice.fbs and schema_version in
schemas/vehicle_telemetry_envelope.schema.json.

## Decision

### 1. Version the protocol boundary, not every payload

- A message carried inside a versioned envelope uses the envelope's version. Do not add a
  duplicate schema_version field to each nested payload or FlatBuffers root table.
- The voice envelope's version is an exact protocol version. A peer that receives an
  unsupported version must reject it with UnsupportedVersion; it must not guess or
  silently reinterpret the payload.
- JSON contracts that already define schema_version, including Cycle 1 vehicle telemetry,
  keep that field at the envelope level. A change to the required shape or meaning of that
  contract increments its version and updates its JSON Schema and consumers in the same change.
- A direct FlatBuffers root without an envelope relies on its transport contract and
  FlatBuffers file identifier where present, plus the compatibility rules below. A future
  transport that needs negotiation must add a versioned envelope; do not retrofit version
  fields into every existing table.

### 2. FlatBuffers evolution is additive

- Every table field declares an explicit numeric (id: N).
- Never renumber or reuse a field ID. New fields are appended with the next unused ID.
- Never change an existing field's type, default, meaning or optionality in place.
- Enum numeric values are permanent. New values are appended; removed values remain
  reserved and are never reused. Consumers must handle unknown enum values safely.
- Unions are append-only. Existing members must not be reordered or removed; new members
  are appended.
- A change that cannot obey these rules is a breaking change and requires a new protocol
  version or a new message/root identity, with an explicit migration plan for producers
  and consumers.

### 3. Compatibility is checked against frozen baselines

- The committed files in schemas/baseline/ are compatibility snapshots, not generated
  copies to be refreshed as part of routine schema generation.
- CI runs flatc --conform for each maintained baseline/source pair and fails on an
  incompatible change.
- Updating a baseline is a deliberate compatibility migration. The PR must explain the
  old and new wire layouts, identify affected producers and consumers, and include the
  migration or version boundary that makes the change safe.
- Generated bindings are derived artifacts. Run python schemas/generate.py --all,
  commit the resulting changes, and have CI regenerate and compare the relevant outputs.
  Never edit generated bindings by hand.

### 4. Compatibility window

- Additive FlatBuffers changes remain readable by older consumers that ignore unknown
  fields; producers must not begin relying on a new field until all deployed consumers
  that need it have been upgraded or have a safe fallback.
- For a versioned envelope, a consumer supports only the versions it explicitly
  implements. A protocol-version change is not a promise of automatic backward
  compatibility; rollout order and any dual-version period are specified by the
  interface that introduces the change.
- For JSON envelopes, consumers reject unsupported major schema versions. Additive
  optional fields may be introduced without changing the version only when the JSON
  Schema and all consumers explicitly tolerate unknown fields. Changes to required
  fields, types, units or semantics require a version increment.

## Consequences

- Root tables stay focused on payload data; version negotiation belongs at the transport
  or envelope boundary.
- A compatible FlatBuffers change still requires coordinated schema, generated-binding
  and interface-spec updates (ADR-0004).
- The Cycle 1 JSON envelope remains at version 1 until its contract changes; its existing
  requirement to update the schema and consumers for new signals or fields remains
  authoritative (ADR-0009).
- Incompatible changes are more explicit and may require a temporary dual-version
  implementation. This costs implementation effort but prevents silent reinterpretation
  of vehicle or voice messages.

## Sources

schemas/voice.fbs, schemas/vehicle_telemetry_envelope.schema.json,
spec/decisions/0004-flatbuffers-wire-format.md,
spec/decisions/0009-canonical-vehicle-telemetry-envelope.md,
spec/decisions/0013-message-envelope-and-abstract-channel.md,
schemas/README.md, issue #138.
