package cz.mia.app.core.background

import kotlin.coroutines.cancellation.CancellationException

/**
 * Starts each manager in turn; one failing (no Bluetooth, no camera) does not stop the others. Returns the state the
 * service is in afterwards: RUNNING, or ERROR when every manager failed. Cancellation (Stop pressed while starting, or
 * the service destroyed) is not a failure: it propagates, so no state is reported over the STOPPED already set.
 */
internal suspend fun startManagers(
	starters: List<Pair<String, suspend () -> Unit>>,
	onFailure: (String, Exception) -> Unit,
): ServiceState {
	val failures = starters.mapNotNull { (name, start) ->
		try {
			start()
			null
		} catch (e: CancellationException) {
			throw e
		} catch (e: Exception) {
			onFailure(name, e)
			name
		}
	}
	return if (failures.size == starters.size) ServiceState.ERROR else ServiceState.RUNNING
}

/** Stops the managers in order. Returns STOPPED, or ERROR when one of them failed; cancellation propagates. */
internal suspend fun stopManagers(stoppers: List<suspend () -> Unit>): ServiceState =
	try {
		stoppers.forEach { it() }
		ServiceState.STOPPED
	} catch (e: CancellationException) {
		throw e
	} catch (e: Exception) {
		ServiceState.ERROR
	}
