package cz.mia.app.core.background

// @req REQ-AND-007

import org.junit.Assert.assertEquals
import org.junit.Test

/** The dashboard's Start and Stop buttons follow the driving service's real state, not a flag in the screen. */
class ServiceStateButtonsTest {
	@Test
	fun startAndStopFollowTheState() {
		val expected = mapOf(
			ServiceState.STOPPED to (true to false),
			ServiceState.STARTING to (false to true),
			ServiceState.RUNNING to (false to true),
			ServiceState.PAUSED to (false to true),
			ServiceState.STOPPING to (false to false),
			// A failed start or stop leaves both open, so the user can try again.
			ServiceState.ERROR to (true to true),
		)
		assertEquals(ServiceState.values().toSet(), expected.keys)
		for ((state, buttons) in expected) {
			assertEquals("canStart for $state", buttons.first, state.canStart())
			assertEquals("canStop for $state", buttons.second, state.canStop())
		}
	}

	@Test
	fun statusStartsStoppedAndKeepsTheLastValue() {
		val status = DrivingServiceStatus()
		assertEquals(ServiceState.STOPPED, status.state.value)
		status.set(ServiceState.RUNNING)
		assertEquals(ServiceState.RUNNING, status.state.value)
	}
}
