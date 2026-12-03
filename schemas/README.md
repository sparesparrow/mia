# MIA FlatBuffers Schemas

This directory contains the FlatBuffers schema definitions for the Modular IoT Assistant (MIA) system. FlatBuffers provides efficient, cross-platform serialization for high-performance messaging between system components.

## Schema Overview

### Core Message Types

#### GPIO Control Messages
- `GPIOCommand` - Configure GPIO pins (direction, value)
- `GPIOResponse` - GPIO operation responses

#### Sensor Telemetry
- `SensorTelemetry` - Generic sensor data (temperature, humidity, distance, pressure, etc.)
- `SensorType` - Enumeration of supported sensor types

#### System Status
- `SystemStatus` - System health and resource usage information

#### Command Acknowledgments
- `CommandAck` - Response to commands with success/failure status
- `CommandStatus` - Enumeration of possible command outcomes

#### Device Management
- `DeviceInfo` - Device registration and capability information
- `DeviceType` - Enumeration of device categories

#### LED Control (Phase 4.4)
- `LEDState` - LED display state and mode control
- `LEDMode` - Different system modes (Drive, Parked, Night, Service)
- `AIState` - AI assistant states for LED feedback

#### Vehicle Telemetry
- `vehicle_telemetry.fbs` - Canonical source for `VehicleTelemetry` and `DpfStatus`; every table field has a stable explicit ID, checked against `baseline/vehicle_telemetry.fbs` with `flatc --conform`
- `VehicleTelemetry` - Shared vehicle telemetry table included by `schemas/mia.fbs`
- `schemas/vehicle.fbs` - Thin wire wrapper that pins the PUB/SUB file identifier for vehicle telemetry
- `DpfStatus` - Diesel Particulate Filter regeneration states

#### Voice (`voice.fbs`)
- Namespace `MiaVoice`, file identifier `MIAV`; standalone, it does not include `mia.fbs`
- `Envelope` - routing header (version, service, session, op, status, seq) around a nested `VoiceMessage`
- `VoiceMessage` / `VoiceBody` - the commands a console may send and the events the voice state machine emits
- Python bindings in `schemas/generated/python/MiaVoice/`, C++ in `schemas/generated/cpp/voice_generated.h`
- `python tools/schemas/extract_enums.py` writes `schemas/generated/cpp/voice_enums.h` (enums only, for firmware)
- Wire contract: `spec/interfaces/voice.md`; decision: ADR-0013. CI regenerates and fails on any difference
- `schemas/baseline/voice.fbs` is the compatibility baseline (ADR-0004)

## Usage

### Generating Bindings

Run the generation script to create language-specific bindings:

```bash
# Generate all known schemas and targets
python schemas/generate.py --all

# Generate only Python bindings
python schemas/generate.py --all --no-cpp

# Generate only C++ bindings
python schemas/generate.py --all --no-python

# Specify custom output directory
python schemas/generate.py --output-dir /custom/path
```

### Python Usage Example

```python
import Mia.GPIOCommand as GPIOCommand
import Mia.SensorTelemetry as SensorTelemetry
import flatbuffers

# Create a GPIO command
builder = flatbuffers.Builder(1024)
pin = builder.CreateString("GPIO17")
GPIOCommand.GPIOCommandStart(builder)
GPIOCommand.GPIOCommandAddPin(builder, 17)
GPIOCommand.GPIOCommandAddDirection(builder, GPIOCommand.GPIODirection.Output)
GPIOCommand.GPIOCommandAddValue(builder, True)
GPIOCommand.GPIOCommandAddTimestamp(builder, int(time.time() * 1000000))
cmd = GPIOCommand.GPIOCommandEnd(builder)
builder.Finish(cmd)
buf = builder.Output()

# Parse received message
received = GPIOCommand.GPIOCommand.GetRootAs(buf, 0)
print(f"GPIO Pin: {received.Pin()}")
print(f"Direction: {received.Direction()}")
print(f"Value: {received.Value()}")
```

### C++ Usage Example

```cpp
#include "Mia/GPIOCommand.h"
#include "Mia/SensorTelemetry.h"

flatbuffers::FlatBufferBuilder builder(1024);

// Create GPIO command
auto cmd = Mia::CreateGPIOCommand(builder, 17, Mia::GPIODirection_Output, true, timestamp);
builder.Finish(cmd);

// Parse received message
auto received = Mia::GetGPIOCommand(buffer);
std::cout << "Pin: " << received->pin() << std::endl;
```

## Schema Evolution

When modifying schemas:

1. **Stable field IDs**: Every table field must declare an explicit `(id: N)`; never renumber or reuse an ID.
2. **Additive Changes**: Append new fields with the next unused ID; do not insert them into the middle of a table.
3. **Compatibility gate**: Update the schema and generated bindings, then run `flatc --conform schemas/baseline/<name>.fbs -- schemas/<name>.fbs`. Baselines change only in a reviewed compatibility migration.

## Integration Points

The schemas integrate with:

- **API Layer** (`apps/rpi-backend/py-api/api/main.py`) - REST endpoints and WebSocket streaming
- **Hardware Workers** (`apps/rpi-backend/py-api/hardware/gpio_worker.py`, `apps/rpi-backend/py-api/services/obd_worker.py`) - Device communication
- **Message Broker** (`apps/rpi-backend/shared/messaging/broker.py`) - Inter-process communication
- **Vehicle telemetry PUB/SUB path** — live `VehicleTelemetry` transport with `CTEL` file identifier and legacy-key compatibility in `schemas/generated/python/Mia/vehicle_codec.py`

Keep `schemas/vehicle_telemetry.fbs` as the single source of truth for live vehicle telemetry fields. Android consumes the JSON/MQTT surface instead of these FlatBuffers directly.

## Performance Characteristics

- **Zero-copy deserialization** - Direct access to serialized data
- **Cross-platform compatibility** - Works across Python, C++, Android, Arduino
- **Compact binary format** - Efficient network transmission
- **Type safety** - Compile-time schema validation

## Testing

Generated bindings include comprehensive tests. Run the test suite:

```bash
# Python tests
pytest tests/test_flatbuffers_*.py

# C++ tests (if applicable)
cd build && make test
```
