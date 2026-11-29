package cz.mia.app.data.remote.websocket

// @req REQ-AND-022

import com.google.gson.Gson
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Before
import org.junit.Test
import java.util.concurrent.CompletableFuture
import java.util.concurrent.TimeUnit

/**
 * The telemetry socket's state against a real WebSocket server (#325): the state is what the socket last did, so
 * the dashboard chip cannot say "Pi offline" while the socket is open.
 */
class TelemetryWebSocketStateTest {
	private val server = MockWebServer()
	private val serverSocket = CompletableFuture<WebSocket>()
	private lateinit var socket: TelemetryWebSocket

	@Before
	fun setUp() {
		server.enqueue(MockResponse().withWebSocketUpgrade(object : WebSocketListener() {
			override fun onOpen(webSocket: WebSocket, response: Response) {
				serverSocket.complete(webSocket)
			}
		}))
		server.start()
		socket = TelemetryWebSocket("ws://${server.hostName}:${server.port}", Gson(), maxReconnectAttempts = 0)
	}

	@After
	fun tearDown() {
		socket.cleanup()
		server.shutdown()
	}

	@Test
	fun newSocketIsDisconnectedBeforeAnyCoroutineRuns() {
		assertEquals(WebSocketState.Disconnected, socket.stateFlow.value)
	}

	@Test
	fun connectEndsConnectedAndStaysConnected() = runBlocking {
		socket.connect()
		withTimeout(5_000) { socket.stateFlow.first { it == WebSocketState.Connected } }
		delay(300)
		assertEquals(WebSocketState.Connected, socket.stateFlow.value)
	}

	@Test
	fun serverCloseReportsDisconnected() = runBlocking {
		socket.connect()
		withTimeout(5_000) { socket.stateFlow.first { it == WebSocketState.Connected } }
		serverSocket.get(5, TimeUnit.SECONDS).close(1000, "bye")
		withTimeout(5_000) {
			socket.stateFlow.first { it == WebSocketState.Disconnected || it is WebSocketState.Error }
		}
		delay(300)
		assertNotEquals(WebSocketState.Connected, socket.stateFlow.value)
	}
}
