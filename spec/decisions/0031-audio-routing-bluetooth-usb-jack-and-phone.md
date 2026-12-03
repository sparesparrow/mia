# 0031. MIA is heard on the best speaker there is, and hears the microphone the driver chose

- Status: Accepted
- Date: 2026-11-28
- Requirements: REQ-VOICE-045, REQ-VOICE-046, REQ-VOICE-047, REQ-VOICE-048, REQ-VOICE-030, REQ-AND-031
- Supersedes: the "Bluetooth audio: the gap" section of ADR-0021

## Context
The car Pi (Raspberry Pi 4B, Debian 13) has one audio output, the 3.5 mm headphone jack, and no microphone input:
the jack's fourth pole is composite video. Until now TTS played to whatever `AUDIO_OUTPUT_DEVICE` named (or ALSA's
default), capture opened one device at start-up and stayed silent for good when there was none, and BlueZ had no
audio daemon, so Bluetooth speakers and headsets could not be used at all (ADR-0021). In a car, devices come and go:
a speaker is switched on after the engine, a headset walks out of range, a USB adapter is plugged in, the phone's
voice screen is opened and closed. The voice services run as root system units with no user session, so PipeWire or
PulseAudio would mean moving them into a user session.

## Decision
**Bluetooth audio is BlueALSA.** `bluez-alsa-utils` and `libasound2-plugin-bluez` (4.3.1 in Debian 13) give root
services plain ALSA names for Bluetooth audio, with no user session. A drop-in
(`infra/deploy/rpi/bluealsa/10-mia.conf`) runs `bluealsa -S -p a2dp-source -p hfp-ag -p hsp-ag`: the Pi plays to
speakers (A2DP source) and is the audio gateway for a headset or speakerphone microphone (HFP with CVSD, mSBC and
LC3-SWB, HSP). It is never an A2DP sink, so no phone can push its own audio into the car through the Pi.
`pcm.bluealsa` is a `plug`, so TTS's 22.05 kHz mono is converted by ALSA.

**One policy, three users.** `services/audio_route.py` probes `aplay -l`, `arecord -l`, `bluealsa-cli list-pcms`
and `bluetoothctl devices Connected` (cached for 3 s) and decides with pure functions:
- Output, per utterance, in `AUDIO_OUTPUT_ORDER` (default Bluetooth, USB, jack, HDMI). A Bluetooth speaker plays
  in A2DP unless its own microphone is in use, then in its call profile, so microphone and speaker never fight over
  the profile. `AUDIO_OUTPUT_DEVICE` still wins when set.
- Input: with `mic_transport=bluetooth` a Bluetooth headset or speakerphone microphone, else a USB microphone (a
  jack-plugged microphone needs a USB sound card on a Pi). The phone's microphone stays outside the policy:
  `MicSource` prefers it whenever it streams (ADR-0021). A Bluetooth microphone is used only when asked for, because
  opening it switches the device to its call profile and replies lose quality.
- `reply_output=phone_speaker` sends replies to the phone while its voice console is connected (below), otherwise
  to the Pi's own output. `pi_speaker` now means "the Pi's best output", not the jack.

`tts_service` synthesizes the whole utterance first, then plays it on the chosen route; when `aplay` fails the device
is excluded and the same audio plays on the next one, up to three tries. `audio_capture` defaults to the supervised
`arecord` loop (`services/capture_supervisor.py`): it records from the chosen microphone, asks again every 5 s,
switches when the answer changes, treats a second without data or an exit as a lost device, and paces 30 ms silence
in between, so the phone's frames and the wake word keep their tick. `mia-api` reports the same decision in
`GET /audio/settings` (`route`, `devices`), so the app shows what is really used.

**The phone speaker.** The Android app already receives every reply as `ConsoleEvent.Spoken` with its words. When the
stored choice is `phone_speaker`, the app says them with Android text-to-speech, warnings interrupting
(`PhoneSpeaker`). The API touches `voice-console.alive` in `MIA_RUNTIME_DIR` (`/run/mia`, a `RuntimeDirectory` of
`mia-api`) with every relay ping (2 s). While it is younger than 5 s, TTS plays nothing and waits for exactly as long
as the synthesized speech lasts, so the microphone gate and the voice machine see the real duration. No audio is
streamed to the phone.

**Pairing and staying connected.** The Pi initiates, so it never has to be discoverable. `services/bt_audio.py` scans,
picks the strongest unpaired device that offers Audio Sink, Handsfree or Headset (a phone or a computer that only
offers a gateway or a source is never taken for a speaker), pairs with the Just Works agent, trusts and connects it.
`POST /audio/bluetooth/pair` runs it in the background and returns at once, because the voice router executes actions
synchronously and a 25 s scan would freeze the voice machine. `mia-bt-audio.service` connects paired, trusted audio
devices every 20 s, backing off a device that fails from 20 s doubling to 5 minutes, and powers the adapter on.

**By voice.** "Which speaker", "pair speaker", "use the phone speaker", "use the car speaker", "use the Bluetooth
microphone" and "use the phone microphone" are routes. Asking is a reading; pairing and switching are comfort actions
and go through the cancel window (ADR-0012). The router now sends the Pi's own `MIA_API_KEY`: without it every
router call to the API was refused with 401 since authentication was turned on.

## Consequences
- The settings stay compatible: no new wire values, so an older app keeps working; it sees the extra `route`,
  `devices` and `pairing` fields and ignores them. `mic_transport=bluetooth` and `phone_speaker` stop being refused.
- `bluetooth_phone` stays unavailable: a phone is an audio gateway, not a speaker the Pi can play to.
- The phone speaker works only while the voice screen is open, because only then is the console connected. When it
  closes, the Pi takes over after at most 5 s; a reply in that gap is not heard.
- Synthesizing before playing adds the synthesis time to the first word of a long reply (piper is about three times
  faster than real time on a Pi 4); it buys the retry on the next device and the exact duration for the phone.
- Pairing the strongest speaker in pairing mode can, in a car park, pick a stranger's speaker that is also pairing.
  It only happens on the driver's explicit request and the answer names the device.
- HFP is a call profile: speech recognition over it is 16 kHz at best (mSBC) and 8 kHz with CVSD. Unmeasured.

## Not proven
BlueALSA is installed on the car Pi and its profiles were checked (A2DP source, HFP-AG with mSBC, HSP-AG), and
`bluetoothctl` output was read from a real scan. No speaker, headset, USB card or phone console has been connected:
playback and recording over BlueALSA, the fall back when a speaker drops, the `bluealsa-cli` PCM path format with a
device connected, the capture switch timing and the phone speaker hand-over are unheard. The Android part is compiled
and tested in GitHub Actions only.

## Sources
`apps/rpi-backend/py-api/services/audio_route.py`, `services/tts_service.py`, `services/capture_supervisor.py`,
`services/audio_capture.py`, `services/bt_audio.py`, `api/routers/audio_settings.py`, `api/voice_relay.py`,
`services/voice_command_router.py`, `apps/android/.../core/audio/PhoneSpeaker.kt`, `infra/systemd/mia-bt-audio.service`,
`infra/deploy/rpi/bluealsa/10-mia.conf`, ADR-0012, ADR-0019, ADR-0020, ADR-0021, BlueALSA 4.3.1 (`bluealsa(8)`).
