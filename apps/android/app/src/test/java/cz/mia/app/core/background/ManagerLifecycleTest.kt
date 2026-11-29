package cz.mia.app.core.background

// @req REQ-AND-007

import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/**
 * Starting and stopping the driving service's managers. A cancelled start or stop (Stop pressed while starting, or
 * the service destroyed) must not report a state afterwards, or it would overwrite STOPPED in the shared status.
 */
@OptIn(ExperimentalCoroutinesApi::class)
class ManagerLifecycleTest {
	@Test
	fun oneFailingManagerStillEndsRunningAndAllFailingEndsError() = runTest {
		val failed = mutableListOf<String>()
		val ok: suspend () -> Unit = {}
		val bad: suspend () -> Unit = { throw IllegalStateException("no camera") }
		assertEquals(ServiceState.RUNNING, startManagers(listOf("A" to ok, "B" to bad)) { name, _ -> failed += name })
		assertEquals(listOf("B"), failed)
		assertEquals(ServiceState.ERROR, startManagers(listOf("B" to bad)) { _, _ -> })
	}

	@Test
	fun cancelledStartReportsNoState() = runTest {
		var result: ServiceState? = null
		val started = mutableListOf<String>()
		val job = launch {
			result = startManagers(
				listOf(
					"MQTT" to suspend { delay(2_500) },
					"DVR" to suspend { started += "DVR" },
				),
			) { _, _ -> }
		}
		advanceTimeBy(100)
		job.cancel()
		advanceUntilIdle()
		assertNull(result)
		assertEquals(emptyList<String>(), started)
	}

	@Test
	fun stopEndsStoppedOrErrorAndACancelledStopReportsNoState() = runTest {
		assertEquals(ServiceState.STOPPED, stopManagers(listOf(suspend {})))
		assertEquals(ServiceState.ERROR, stopManagers(listOf(suspend { throw IllegalStateException("busy") })))

		var result: ServiceState? = null
		val job = launch { result = stopManagers(listOf(suspend { delay(1_000) })) }
		advanceTimeBy(100)
		job.cancel()
		advanceUntilIdle()
		assertNull(result)
	}
}
