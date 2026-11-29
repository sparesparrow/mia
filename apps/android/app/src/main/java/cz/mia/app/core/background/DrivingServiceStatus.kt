package cz.mia.app.core.background

import javax.inject.Inject
import javax.inject.Singleton
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

enum class ServiceState {
	STOPPED, STARTING, RUNNING, PAUSED, STOPPING, ERROR
}

/**
 * The driving service's state for the whole app (REQ-AND-007). [DrivingService] writes it and the dashboard reads
 * it, so the Start and Stop buttons survive the activity being recreated and see the system stopping the service.
 */
@Singleton
class DrivingServiceStatus @Inject constructor() {
	private val _state = MutableStateFlow(ServiceState.STOPPED)
	val state: StateFlow<ServiceState> = _state.asStateFlow()

	fun set(state: ServiceState) {
		_state.value = state
	}
}

/** Start is offered when the service is not running, and again after an error so the user can retry. */
fun ServiceState.canStart(): Boolean = this == ServiceState.STOPPED || this == ServiceState.ERROR

/** Stop is offered while the service runs or is on its way up, and after an error. */
fun ServiceState.canStop(): Boolean =
	this == ServiceState.STARTING || this == ServiceState.RUNNING || this == ServiceState.PAUSED ||
		this == ServiceState.ERROR
