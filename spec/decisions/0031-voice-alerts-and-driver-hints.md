# 0031. MIA speaks unasked only to say that something the driver relies on changed, and to help set her up

- Status: Proposed
- Date: 2026-11-28
- Requirements: REQ-VOICE-049, REQ-VOICE-050, REQ-VOICE-051, REQ-VOICE-019
- Builds on: ADR-0030 (audio routing), ADR-0011 (one machine), ADR-0015 (personas), ADR-0012 (verbosity)

## Context
Until now MIA spoke unasked only for car warnings and incoming messages, and the car warnings came from the phone's
own OBD rules, so without the phone in the car nothing warned at all. With ADR-0030 her voice moves between a
Bluetooth speaker, a USB card, the jack and the phone; a driver who does not hear that she moved, or that the speaker
dropped, thinks she is broken. The car Pi has no screen: the first rides need her to say how to finish the setup (pair
a speaker, open the phone's voice screen for a microphone, plug in the OBD adapter). A voice that talks too much is
switched off, so every unasked sentence needs a reason and a limit.

## Decision
**Two kinds of unasked speech, both a new internal command `Notice`.** Car warnings stay `SafetyWarning` (they
interrupt and start with the shared fragment, REQ-VOICE-019).
- An **alert** tells the driver that something they rely on stopped or came back: the Pi is hot (80 °C, the firmware's
  throttling point; clear below 72 °C), under-voltage now, storage under 500 MB, a Bluetooth speaker connected or
  lost, the car's data lost or back. It is said when MIA is idle, waits while she is busy (the same alert once, at most
  four), comes before waiting messages and is said in quiet mode too, because quiet means "no chatter", not "do not
  tell me the speaker is gone".
- A **hint** helps: ready (where she is heard), how to pair a speaker, how to use the phone's microphone, how to
  connect the car, and three feature tips. It is said only when MIA is idle and not quiet, and dropped otherwise: a
  stale tip is worse than none. Setup hints come once per start, at least 45 s apart; tips only while real car data
  shows the car standing still, 30 minutes apart, three per start.

`Notice` never crosses the wire: a console cannot make MIA say an alert, and the FlatBuffers schema is unchanged.

**One pure engine, one thread.** `services/voice_alerts.py` gets `Facts` every 10 s (Pi temperature from
`/sys/class/thermal`, `vcgencmd get_throttled`, free storage, the ADR-0030 output and input, the console heartbeat,
`GET /telemetry/cycle1`) and answers with commands. Every condition has a raise level, a clear level and a repeat
interval; a change of speaker is believed on the second look, so a Bluetooth link that flickers is not announced. The
voice router runs the collector in a daemon thread and hands its commands to the machine in its own loop, so the
machine stays single-threaded. `VOICE_ALERTS=0` turns it off, `VOICE_HINTS=0` keeps only the alerts.

**Car warnings from the Pi, without doubling.** The Pi raises the same four warnings with the phone's limits, only
from fresh (≤30 s), real (not simulated) car data with the ignition not off, and only while no phone console is
connected; the phone raises them while it is. The Pi's latches keep following the readings while the phone warns, so
when the phone leaves in the middle of a problem the Pi speaks at the next repeat (5 minutes), not at once.

**Asking how the car is.** "Car status" is a reading that answers from the canonical envelope (ADR-0009): battery,
engine speed or "engine off", coolant, and "simulated" when it is. The old engine answer read a `vehicle` key that
`/telemetry` never had, so it always said there was no data.

## Consequences
- Without OBD data there are no tips and no car warnings from the Pi; only setup hints and Pi alerts.
- A hint that arrives while MIA is busy is lost, by design. The pairing hint may then never be heard on that start.
- The thresholds and timings are first guesses for the first rides and live in one file to be tuned.
- The voice router now reads the Pi's audio devices every 10 s (cached 3 s in ADR-0030's probe) and calls the API
  every 10 s: four small subprocesses and one loopback request.

## Not proven
Tested as pure functions and through the machine only. Nothing was heard on the car Pi; its thermal and throttling
readings under load, the speaker announcements with a real Bluetooth speaker, and every car-data path (the car Pi has
no OBD source yet) are untried.
