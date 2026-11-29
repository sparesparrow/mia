# Android blocker fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the three Android blockers: onboarding SSH sign-in (#321), the stale "Pi offline" chip (#325), and the Start/Stop Service buttons that don't follow the real service state.

**Architecture:** There are three independent fixes in one PR, one commit each.
1. The onboarding SSH client offers the same `[ssh-ed25519, ecdsa-sha2-nistp256]` key algorithms as the terminal client. Pinning the host key still accepts only ed25519.
2. `TelemetryWebSocket` holds its state in a `MutableStateFlow` that is set synchronously, so later emissions can no longer overtake each other.
3. A Hilt `@Singleton DrivingServiceStatus` holds the service state. The service writes it and the dashboard reads it.

**Tech Stack:** Kotlin 1.9.22, Jetpack Compose, Hilt, sshj 0.38.0, java-websocket, JUnit4 + kotlinx-coroutines-test + okhttp `mockwebserver` (all already in `app/build.gradle`).

**Spec:** GitHub issues #321 and #325 (full text in `gh issue view 321|325`), plus the service-button finding from this session's gap review. Requirements: REQ-ONB-008, REQ-AND-022, REQ-AND-007.

## Context

The gap review of `apps/android` found three things that block work against the real Pi:
- The wizard's enroll and install upload can't sign in. sshj uses one `keyAlgorithms` list both to negotiate the host key and to sign the user key. The phone key is EC P-256, but the list holds only EdDSA, so sign-in fails with `UserAuthException: No KeyAlgorithm configured for key ecdsa-sha2-nistp256`.
- The dashboard chip stays on "Pi offline" while telemetry is flowing. The `init` emission of `Disconnected` can run after `Connected`, and the flow has `replay = 1`.
- The Start/Stop buttons keep their state in `remember { mutableStateOf(false) }`, so they show the wrong state after the activity is recreated or after the system stops the service.

## Global Constraints

- The package stays `cz.mia.app`. Don't touch generated code under `app/src/main/generated/`.
- Every new Kotlin test file has a `// @req REQ-XXX-NNN` comment (`tools/ci/traceability.py` scans `app/src/test/**/*.kt`).
- Pinning the host key (REQ-ONB-008) must still refuse every host key that isn't ed25519. `FingerprintPinVerifier` and `ed25519FingerprintOrNull` stay unchanged.
- Leave the requirement `evidence:` values as they are. ADR-0010 lets a requirement claim only evidence that exists, and nothing here is tested on a device. Only update `implemented_in`.
- Work on a new branch `fix/android-blockers` from `origin/main`, in a worktree (`superpowers:using-git-worktrees`). The current checkout is on `feat/pi-console-agents-setup`.
- The PR body ends with Claim / Proof / Not proven / Safety / Next owner (`.github/pull_request_template.md`) and says `Fixes #321`, `Fixes #325`.
- Save a copy of this plan as `docs/superpowers/plans/2026-11-29-android-blocker-fixes.md` in the first commit.

## Review Focus

1. **A Pi with only an ECDSA (or RSA) host key.** The pin check must still refuse it, and `SshHostKeyReader` must still return `null`. Now that ECDSA is offered, negotiation succeeds instead of failing. → Task 1 adds `ecdsaHostKeyIsStillRefusedByThePin`.
2. **The server closes the socket after it opened.** The state must become `Disconnected` and not stay `Connected`. → Task 2 adds `serverCloseReportsDisconnected`.
3. **The state right after construction.** It must be `Disconnected` synchronously, before any coroutine runs. → Task 2 adds `newSocketIsDisconnectedBeforeAnyCoroutineRuns`.
4. **Stopping the service fails (state `ERROR`).** Start and Stop must both stay enabled so the user can try again, instead of both being greyed out. → Task 3, `ServiceStateButtonsTest`.
5. **The system kills or stops the service without `ACTION_STOP`.** `onDestroy` must set the status to `STOPPED`. Only an emulator or device can test this, so it goes in the PR's "Not proven", and Task 3 adds an assertion to `DrivingServiceInstrumentedTest` for CI or a device run.

---

### Task 1: Onboarding SSH client offers ecdsa-sha2-nistp256 for sign-in (#321)

**Files:**
- Rename: `app/src/main/java/cz/mia/app/core/onboarding/Ed25519Ssh.kt` → `PiSshClient.kt`
- Modify: `core/onboarding/SshEnroller.kt:68`, `core/onboarding/PiDiscovery.kt:179-180` (call and comment), `core/onboarding/OnboardingViewModel.kt:115`
- Modify: `core/terminal/TerminalSshClient.kt`: delegate to the shared factory
- Test: `app/src/test/java/cz/mia/app/core/onboarding/PiSshClientTest.kt` (new, `// @req REQ-ONB-008`)

(All paths are relative to `apps/android/`; main sources are under `app/src/main/java/cz/mia/app/`.)

**Interfaces:**
- Produces: `val PI_SSH_KEY_ALGORITHMS: List<String> = listOf("ssh-ed25519", "ecdsa-sha2-nistp256")` and `fun newPinnedPiSshClient(): SSHClient` in package `cz.mia.app.core.onboarding`.
- `TERMINAL_KEY_ALGORITHMS` stays as an alias `= PI_SSH_KEY_ALGORITHMS`, and `newTerminalSshClient()` returns `newPinnedPiSshClient()`, so `SshTerminalTest` keeps compiling.

- [ ] **Step 1: Write the failing tests** in `PiSshClientTest`:
  - `offersEd25519FirstThenEcdsaP256`: `assertEquals(listOf("ssh-ed25519", "ecdsa-sha2-nistp256"), newPinnedPiSshClient().transport.config.keyAlgorithms.map { it.name })`
  - `terminalAndOnboardingShareOneList`: `assertEquals(PI_SSH_KEY_ALGORITHMS, TERMINAL_KEY_ALGORITHMS)`
  - `ecdsaHostKeyIsStillRefusedByThePin`: build an `ecdsa-sha2-nistp256` wire blob with the `wire(type, key)` helper copied from `SshEnrollerTest`. Assert `FingerprintPinVerifier(fp).accepts(ecdsa)` is false (where `fp` is the fingerprint of an ed25519 blob) and `ed25519FingerprintOrNull(ecdsa)` is null.
- [ ] **Step 2: Run** `cd apps/android && ./gradlew testDebugUnitTest --tests 'cz.mia.app.core.onboarding.PiSshClientTest'`. Expected: it fails to compile (`newPinnedPiSshClient` doesn't exist).
- [ ] **Step 3: Implement.** Rename the file and the function. Set `config.keyAlgorithms = listOf(KeyAlgorithms.EdDSA25519(), KeyAlgorithms.ECDSASHANistp256())` and keep the `check(... == PI_SSH_KEY_ALGORITHMS)` guard. Keep the BouncyCastle provider swap. Rewrite the KDoc: ed25519 comes first, so a Pi with an ed25519 host key presents that key. ECDSA is there only because sshj signs the user's P-256 key from the same list. The pin still refuses non-ed25519 host keys. Update the three callers and the `SshHostKeyReader` comment ("a Pi without an ed25519 key presents another type, which `ed25519FingerprintOrNull` turns into null"). Turn `TerminalSshClient.kt` into the alias and delegate.
- [ ] **Step 4: Run** `./gradlew testDebugUnitTest --tests 'cz.mia.app.core.onboarding.*' --tests 'cz.mia.app.core.terminal.*'`. Expected: PASS. Then run `grep -rn newEd25519SshClient app/src`. Expected: no hits.
- [ ] **Step 5: Commit** `fix(android): onboarding SSH signs in with the phone's P-256 key (#321, REQ-ONB-008)` (this commit also adds the plan copy under `docs/superpowers/plans/`).

### Task 2: Telemetry socket state can't be overtaken (#325)

**Files:**
- Modify: `app/src/main/java/cz/mia/app/data/remote/websocket/TelemetryWebSocket.kt`
- Modify: `spec/requirements/android.yaml`: add `TelemetryWebSocket.kt` to the `implemented_in` of REQ-AND-022
- Test: `app/src/test/java/cz/mia/app/data/remote/websocket/TelemetryWebSocketStateTest.kt` (new, `// @req REQ-AND-022`)

**Interfaces:**
- Produces: in `TelemetryWebSocket`, `override val stateFlow: StateFlow<WebSocketState>`. Overriding with a covariant type is allowed. The `TelemetryStream` interface keeps `SharedFlow`, so the fakes in `Cycle1TelemetrySourceTest` and `LEDMonitorViewModel` don't change.

- [ ] **Step 1: Write the failing tests.** Use `MockWebServer` with `MockResponse().withWebSocketUpgrade(listener)`, where the listener is an okhttp3 `WebSocketListener` that keeps the server-side `WebSocket`. Build `TelemetryWebSocket("ws://${server.hostName}:${server.port}", Gson(), maxReconnectAttempts = 0)`.
  - `newSocketIsDisconnectedBeforeAnyCoroutineRuns`: `assertEquals(WebSocketState.Disconnected, socket.stateFlow.value)` right after construction.
  - `connectEndsConnectedAndStaysConnected`: call `connect()`. Inside `runBlocking { withTimeout(5_000) { socket.stateFlow.first { it == WebSocketState.Connected } } }`, then `delay(300)` and assert `stateFlow.value == Connected`.
  - `serverCloseReportsDisconnected`: once Connected, call `serverSocket.close(1000, "bye")`. Wait for `first { it == Disconnected || it is WebSocketState.Error }`. Assert that the value isn't `Connected`.
  - Call `socket.cleanup()` and `server.shutdown()` in `@After`.
- [ ] **Step 2: Run** `./gradlew testDebugUnitTest --tests '*TelemetryWebSocketStateTest'`. Expected: it fails to compile, because a `SharedFlow` has no `.value`.
- [ ] **Step 3: Implement.**
  - Replace `_stateFlow` with `MutableStateFlow<WebSocketState>(WebSocketState.Disconnected)` and delete the `init` block.
  - Change every `_stateFlow.emit(x)` to a synchronous `_stateFlow.value = x`, placed before the `scope.launch` around it. This covers `attemptConnection` (Connecting), its catch block (Error), `disconnect`'s finally block, `onOpen`, `onClose`, `onError` and `scheduleReconnect` (Error).
  - In `onOpen` and `onClose`, only the resubscribe loop and the `scheduleReconnect()` call stay inside `scope.launch`.
- [ ] **Step 4: Run** `./gradlew testDebugUnitTest --tests '*TelemetryWebSocketStateTest' --tests '*Cycle1TelemetrySourceTest' --tests '*Cycle1TelemetryTest'`. Expected: PASS.
- [ ] **Step 5: Commit** `fix(android): telemetry socket state is set in order, so the chip follows the socket (#325, REQ-AND-022)`.

### Task 3: Dashboard service buttons follow the real DrivingService state

**Files:**
- Create: `app/src/main/java/cz/mia/app/core/background/DrivingServiceStatus.kt`
- Modify: `core/background/DrivingService.kt`. The `_serviceState` writes go through the status (lines 81-82, 164, 193, 208, 222, 226, 261, 266), `onDestroy` sets STOPPED, and `DrivingServiceEntryPoint` gets `fun serviceStatus(): DrivingServiceStatus`.
- Modify: `features/dashboard/DashboardViewModel.kt`: inject the status and expose `serviceState`.
- Modify: `MainActivity.kt` `DashboardScreen` (lines 171, 199-230): remove `isServiceRunning` and drive the buttons from `serviceState`.
- Modify: `app/src/androidTest/java/cz/mia/app/DrivingServiceInstrumentedTest.kt`: after stop or destroy, assert the injected status is `STOPPED`.
- Modify: `spec/requirements/android.yaml`: add `DrivingServiceStatus.kt` to the `implemented_in` of REQ-AND-007
- Test: `app/src/test/java/cz/mia/app/core/background/ServiceStateButtonsTest.kt` (new, `// @req REQ-AND-007`)

**Interfaces:**
- Produces, in `cz.mia.app.core.background`:
  - `@Singleton class DrivingServiceStatus @Inject constructor()` with `val state: StateFlow<ServiceState>` (initial value `STOPPED`) and `fun set(state: ServiceState)`
  - `fun ServiceState.canStart(): Boolean`, true for `STOPPED` and `ERROR`
  - `fun ServiceState.canStop(): Boolean`, true for `STARTING`, `RUNNING`, `PAUSED` and `ERROR`
- `DrivingService.serviceState` stays public as `get() = status.state`, so the instrumented test keeps compiling. `status` is a `lateinit` that `onCreate` sets from the entry point.
- `DashboardViewModel.serviceState: StateFlow<ServiceState>`

- [ ] **Step 1: Write the failing test.** `ServiceStateButtonsTest` covers all six `ServiceState` values. In `startAndStopFollowTheState`, assert that STOPPED is (start=true, stop=false), STARTING is (false, true), RUNNING is (false, true), PAUSED is (false, true), STOPPING is (false, false) and ERROR is (true, true). In `statusStartsStoppedAndKeepsTheLastValue`, assert that `DrivingServiceStatus().state.value == STOPPED`, and that after `set(RUNNING)` the value is `RUNNING`.
- [ ] **Step 2: Run** `./gradlew testDebugUnitTest --tests '*ServiceStateButtonsTest'`. Expected: it fails to compile.
- [ ] **Step 3: Implement** `DrivingServiceStatus.kt`, then wire `DrivingService`, `DashboardViewModel` and `DashboardScreen`. In the screen, `val serviceState by vm.serviceState.collectAsState()`, with `enabled = serviceState.canStart()` and `serviceState.canStop()`. In `onDestroy`, call `status.set(ServiceState.STOPPED)` before `serviceScope.cancel()`.
- [ ] **Step 4: Run** the whole suite: `./gradlew assembleDebug testDebugUnitTest`. Expected: BUILD SUCCESSFUL. Then `./gradlew compileDebugAndroidTestKotlin`. Expected: the instrumented test compiles.
- [ ] **Step 5: Commit** `fix(android): dashboard service buttons follow the real DrivingService state (REQ-AND-007)`.

## Execution

**Recommendation: Native.** I implement it myself here (`superpowers:executing-plans`), and at the end one reviewer checks the whole branch. The three tasks are small, don't share any interfaces, and a mistake is caught by unit tests and the device check. If you want an independent review of each task, choose Subagent-driven instead.

## Verification

- `cd apps/android && ./gradlew assembleDebug testDebugUnitTest lint` is green.
- `cd /root/mia && python tools/ci/traceability.py check` (or the CI form with `--pytest-report`) still finds every `@req` ID.
- On a phone with the debug APK, against the prototype Pi (`ssh mia`, Tailscale 100.85.214.18), hold `/root/phone/state/agent.lock` if this phone drives it:
  1. Run the Install-MIA wizard's enroll step. It must get past sign-in, and `journalctl` on the Pi must show the `mia-enroll` login.
  2. Do a fresh install with an unreachable Pi address, then change it in Settings to the reachable Pi. The chip must switch to "Pi online".
  3. Start the service, rotate the phone, and leave and come back. Stop must stay enabled. After the service is stopped from the notification or by force-stop, Start must be enabled.
- Results that came from a device go in the PR's "Proof". Everything else goes in "Not proven".
