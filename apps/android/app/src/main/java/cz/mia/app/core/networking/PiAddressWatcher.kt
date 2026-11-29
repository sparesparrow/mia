package cz.mia.app.core.networking

import android.content.Context
import android.util.Log
import cz.mia.app.core.onboarding.KnownPiStore
import cz.mia.app.core.onboarding.PrefsKnownPiStorage
import cz.mia.app.core.onboarding.SshHostKeyReader
import cz.mia.app.core.storage.PreferencesRepository
import cz.mia.app.core.terminal.TerminalHostKeys
import dagger.hilt.android.qualifiers.ApplicationContext
import java.io.File
import java.io.IOException
import java.net.Inet4Address
import java.net.InetSocketAddress
import java.net.NetworkInterface
import java.net.Socket
import javax.inject.Inject
import javax.inject.Singleton
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch
import kotlinx.coroutines.runInterruptible

/**
 * Keeps the stored Pi address pointing at the Pi (REQ-AND-030). Checks at once when the address changes and then every
 * [CHECK_INTERVAL_MS]; while the Pi cannot be found (a parked car with the Pi off) the wait doubles up to
 * [MAX_INTERVAL_MS], so the sweep does not run the battery down. Nothing happens while Settings holds no address.
 *
 * Candidates are the hosts the Pi was seen at before, its mDNS announcement and the hosts with the API port open on the
 * phone's USB tether, hotspot and Wi-Fi subnets. [PiAddressFollower] decides, by the pinned host key, which of them is the Pi.
 */
@Singleton
class PiAddressWatcher @Inject constructor(
	@ApplicationContext private val context: Context,
	private val connection: PiConnectionProvider,
	private val prefs: PreferencesRepository,
	private val mdns: MdnsDiscovery,
) {
	private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
	private val follower = PiAddressFollower(
		isOpen = { host, port -> isOpen(host, port, PROBE_TIMEOUT_MS) },
		fingerprint = { host -> runInterruptible { SshHostKeyReader(HANDSHAKE_TIMEOUT_MS).fingerprint(host) } },
		candidates = ::candidates,
	)
	private var started = false

	@Synchronized
	fun start() {
		if (started) return
		started = true
		scope.launch {
			connection.connections.map { it.apiBaseUrl }.distinctUntilChanged().collectLatest {
				var wait = CHECK_INTERVAL_MS
				while (true) {
					val outcome = checkOnce()
					wait = if (outcome == FollowOutcome.NotFound) (wait * 2).coerceAtMost(MAX_INTERVAL_MS) else CHECK_INTERVAL_MS
					delay(wait)
				}
			}
		}
	}

	private suspend fun checkOnce(): FollowOutcome? =
		try {
			val endpoint = PiEndpoint.of(connection.current().apiBaseUrl)
			if (prefs.readPiSettings().address.isBlank() || endpoint == null) {
				null
			} else {
				follower.check(endpoint, pinFor(endpoint.host)).also { outcome ->
					when (outcome) {
						is FollowOutcome.Pinned -> prefs.setPiHostFingerprint(outcome.fingerprint)
						is FollowOutcome.Moved -> {
							Log.i(TAG, "Pi moved from ${endpoint.host} to ${outcome.host}")
							connection.follow(endpoint.withHost(outcome.host).address())
						}
						else -> Unit
					}
				}
			}
		} catch (e: CancellationException) {
			throw e
		} catch (e: Exception) {
			Log.w(TAG, "Pi address check failed", e)
			null
		}

	/**
	 * The pinned key, or for a Pi entered before this pin existed, the key already trusted for that host: the one the
	 * Terminal pinned on port 22, or the one the onboarding wizard vouched for. It is pinned here from then on.
	 */
	private suspend fun pinFor(host: String): String? {
		prefs.piHostFingerprint()?.let { return it }
		val earlier = trustedHostKeys().pinFor(host, 22) ?: return null
		prefs.setPiHostFingerprint(earlier)
		return earlier
	}

	private fun trustedHostKeys() = TerminalHostKeys(File(File(context.noBackupFilesDir, "terminal"), "known_hosts")) {
		KnownPiStore(PrefsKnownPiStorage(context)).known()
	}

	/**
	 * Where to look: the hosts this Pi was seen at before (the Terminal's pins and the wizard's vouched hosts, which can
	 * include a Tailscale name or address that works on any network), its mDNS announcement, then the local subnets.
	 */
	private suspend fun candidates(port: Int): List<String> {
		val seenBefore = prefs.piHostFingerprint()?.let { trustedHostKeys().hostsFor(it) }.orEmpty()
		val announced = try {
			mdns.discoverApi(MDNS_TIMEOUT_MS).map { it.substringBeforeLast(':') }
		} catch (e: CancellationException) {
			throw e
		} catch (e: Exception) {
			emptyList()
		}
		return seenBefore + announced + sweep(port)
	}

	/** Hosts on the local subnets with [port] open, probed [SWEEP_PARALLELISM] at a time. */
	private suspend fun sweep(port: Int): List<String> = coroutineScope {
		localHosts().chunked(SWEEP_PARALLELISM).flatMap { chunk ->
			chunk.map { host -> async { host.takeIf { isOpen(it, port, SWEEP_TIMEOUT_MS) } } }.awaitAll().filterNotNull()
		}
	}

	private fun localHosts(): List<String> =
		try {
			NetworkInterface.getNetworkInterfaces()?.toList().orEmpty()
				.filter { it.isUp && !it.isLoopback && isLocalLink(it.name) }
				.flatMap { nif ->
					nif.interfaceAddresses.filter { it.address is Inet4Address }.flatMap {
						localSubnetHosts(it.address.hostAddress ?: "", it.networkPrefixLength.toInt())
					}
				}
				.distinct()
		} catch (e: Exception) {
			emptyList()
		}

	/** A TCP connect only: no request is sent, so no key leaves the phone. */
	private suspend fun isOpen(host: String, port: Int, timeoutMs: Int): Boolean = runInterruptible {
		try {
			Socket().use { it.connect(InetSocketAddress(host, port), timeoutMs) }
			true
		} catch (_: IOException) {
			false
		} catch (_: IllegalArgumentException) {
			false
		} catch (_: SecurityException) {
			false
		}
	}

	private companion object {
		const val TAG = "PiAddressWatcher"
		const val CHECK_INTERVAL_MS = 30_000L
		const val MAX_INTERVAL_MS = 300_000L
		const val PROBE_TIMEOUT_MS = 1_500
		const val SWEEP_TIMEOUT_MS = 400
		const val SWEEP_PARALLELISM = 64
		const val HANDSHAKE_TIMEOUT_MS = 3_000
		const val MDNS_TIMEOUT_MS = 2_000L
	}
}
