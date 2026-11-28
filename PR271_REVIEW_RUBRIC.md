# PR #271 Review Rubric

Review target: `sparesparrow/mia#271`, branch `feat/phone-mic-audio`, current HEAD `54accbd`.

## Hard gates

Each gate is PASS, FAIL, or UNVERIFIED. A FAIL on any gate blocks merge.

1. **Android build evidence:** Current-head CI compiles Kotlin and runs the Android unit tests successfully. A build failure or missing test run is FAIL; do not label Android requirements CI-tested.
2. **Android compatibility and permissions:** Notification channels are only created on API 26+; Android 13+ notification permission is requested at runtime; with required permissions granted, the service promotes to foreground before capture; if permissions are absent/revoked, it stops promptly without activating capture; start/stop behavior works across the supported API range.
3. **Audio privacy and lifecycle:** Microphone/audio behavior is accurately bounded by the UI switch and listening state; startup/reconnect does not incur the Pi's five-second header timeout; docs state whether the microphone remains open while enabled and that on-device behavior is unproven until exercised.
4. **Pi WebSocket bounds and exposure:** `/ws/audio` remains disabled unless configured, fails closed if API auth is disabled or no key is configured, requires write-scope authentication when auth is enabled, accepts only the ADR-0021 framing, enforces a maximum binary message size, and does not bind an audio listener while phone-mic capture is disabled.
5. **Truthful requirements and Bluetooth claims:** Android requirements remain `implemented_untested` until CI proves compilation/tests; ADR-0021 says on-device behavior is unproven. Bluetooth audio is clearly documented as unavailable/not built, with unavailable selections rejected and not persisted.
6. **Release and phone-test artifacts:** GitHub Actions builds an installable debug APK plus its `androidTest` APK and uploads both with `if-no-files-found: error`; the release workflow publishes an APK asset. The phone-test build uses a distinct `.debug` application ID so the existing `cz.mia.app` installation and its data are untouched.
7. **Voice-test usability:** The Voice tab exposes the mic permission/notification flow and clearly says the microphone remains open while enabled, while frames go to the Pi only during listening. The app's Pi speaker route remains an available option; Bluetooth/phone audio stays unavailable until implemented.

## Scored criteria (0–4 each)

- **Correctness:** settings persistence is isolated; supported/unsupported audio choices match Pi-reported capabilities; streaming source selection and tail mute behavior match the documented contract.
- **Security and resource bounds:** auth scope, disabled-by-default behavior, framing validation, payload caps, queue limits, and listener binding are enforced at the actual boundaries.
- **Operational robustness:** service foreground lifecycle, permission-denied behavior, reconnect/backoff, and startup ordering are safe and recoverable.
- **Evidence and traceability:** tests exercise relevant positive and negative paths; requirement evidence references real test/build results; known limitations are precise.
- **Scope and maintainability:** changes are cohesive with the stated feature and do not imply Bluetooth or end-to-end behavior that has not been built or tested.
- **Build and install safety:** CI/release APK outputs are reproducible, named unambiguously, and do not overwrite the user's production package during device testing.

For every gate and scored criterion, include PASS/FAIL/UNVERIFIED (and score where applicable), file and line evidence, quoted evidence for non-obvious claims, and the next owner/action. Separate verified facts from inference. Do not edit files or run tests.
