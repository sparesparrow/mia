package cz.mia.app.core.onboarding

import cz.mia.app.core.update.PiPairingData

/** The result of one step that needs the user's approval in a system dialog. */
sealed interface StepOutcome {
	object Done : StepOutcome

	/** The user dismissed the dialog; the wizard stays on the step and offers it again. */
	data class Cancelled(val why: String) : StepOutcome

	/** The platform cannot do this here; the wizard stays on this step and shows the reason. */
	data class Unavailable(val why: String) : StepOutcome

	data class Failed(val msg: String) : StepOutcome

	/** No dialog implementation is attached yet (the screen is not showing); the wizard waits and does not skip the step. */
	object NotReady : StepOutcome
}

/**
 * The Android system dialogs of the PairingPhone step. The radio handoff arrives over host-key-pinned SSH and is held
 * only in memory for this onboarding run.
 */
interface SystemPairing {
	fun configure(data: PiPairingData?) {}
	suspend fun bondBluetooth(): StepOutcome
	suspend fun suggestWifi(): StepOutcome
	fun releaseWifi() {}
}
