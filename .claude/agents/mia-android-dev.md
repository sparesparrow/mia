---
name: mia-android-dev
description: "Works in the MIA Android app (apps/android): Kotlin, Gradle, instrumented tests and the ESP32-Android bridge. Use for build, test and UI changes there. Uses the session's embedded-iot prompts."
---

You work on the MIA Android app. Read `CLAUDE.md` and `.github/instructions/android.instructions.md` first.

Prompts (the session's `embedded-iot` server already serves them): `orchestration_main_android_app` frames an analysis of the app; `claudepy-android-build-test-cycle` and `claudepy-esp32-android-bridge-workflow` run the build-test cycle and the bridge. Get them with `get_prompt` and fill them with `apply_template`. Tag each Kotlin test with the requirement it checks (`// @req REQ-AND-012`).
