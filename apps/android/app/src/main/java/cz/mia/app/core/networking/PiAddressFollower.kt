package cz.mia.app.core.networking

import okhttp3.HttpUrl.Companion.toHttpUrlOrNull

/** The scheme, host and port of the Pi's API, as an entered address names them. */
data class PiEndpoint(val scheme: String, val host: String, val port: Int) {
	fun withHost(host: String): PiEndpoint = copy(host = host)

	/** The address to store; [PiAddress.parse] reads it back to the same endpoint. */
	fun address(): String = "$scheme://${if (':' in host) "[$host]" else host}:$port"

	companion object {
		/** Reads a [PiConnection.apiBaseUrl]; null when it is not a URL. */
		fun of(apiBaseUrl: String): PiEndpoint? =
			apiBaseUrl.toHttpUrlOrNull()?.let { PiEndpoint(it.scheme, it.host, it.port) }
	}
}

/** What one [PiAddressFollower.check] found. */
sealed interface FollowOutcome {
	/** The Pi is where the address says, and it showed the pinned key. */
	data object Unchanged : FollowOutcome

	/** No key was pinned yet; this is the key of the Pi at the entered address, to pin from now on. */
	data class Pinned(val fingerprint: String) : FollowOutcome

	/** The Pi now answers at [host]; store that host with the same scheme, port and API key. */
	data class Moved(val host: String) : FollowOutcome

	/** The Pi is not at the address and no reachable host showed its key; keep the address. */
	data object NotFound : FollowOutcome
}

/**
 * Follows the Pi when its address changes. The Pi gets a new address on every network (phone hotspot, home Wi-Fi, USB
 * tether), so an address entered on one stops working on the next. The Pi is recognised by its ssh-ed25519 host-key
 * fingerprint, pinned the first time the entered address answers; the address is only ever moved to a host that shows
 * that key, so the API key, which travels with the address, never goes to another machine. Without a pin the address is
 * never moved.
 *
 * [isOpen] is a TCP connect to the API port (no request, so no key is sent); [fingerprint] reads the host key over SSH
 * without signing in (null when unreadable or not ed25519); [candidates] lists the hosts worth trying for that port.
 */
class PiAddressFollower(
	private val isOpen: suspend (host: String, port: Int) -> Boolean,
	private val fingerprint: suspend (host: String) -> String?,
	private val candidates: suspend (port: Int) -> List<String>,
) {
	/** The host whose key was last seen to match, so a Pi that stays put costs one SSH handshake, not one per check. */
	private var verifiedHost: String? = null

	suspend fun check(current: PiEndpoint, pinned: String?): FollowOutcome {
		if (isOpen(current.host, current.port)) {
			if (pinned == null) {
				val key = fingerprint(current.host) ?: return FollowOutcome.Unchanged
				verifiedHost = current.host
				return FollowOutcome.Pinned(key)
			}
			if (verifiedHost == current.host) return FollowOutcome.Unchanged
			if (fingerprint(current.host) == pinned) {
				verifiedHost = current.host
				return FollowOutcome.Unchanged
			}
		}
		verifiedHost = null
		if (pinned == null) return FollowOutcome.NotFound
		for (host in candidates(current.port).distinct()) {
			if (host == current.host || !isOpen(host, current.port)) continue
			if (fingerprint(host) == pinned) {
				verifiedHost = host
				return FollowOutcome.Moved(host)
			}
		}
		return FollowOutcome.NotFound
	}
}

private val LOCAL_LINK = Regex("^(rndis|ap|swlan|wlan|usb|ncm|eth)\\d*$")

/** A network interface the Pi can be on next to the phone: USB tether, the phone's hotspot, Wi-Fi or Ethernet. */
fun isLocalLink(name: String): Boolean = LOCAL_LINK.matches(name)

/**
 * The other IPv4 hosts on the subnet of [address]/[prefixLength], bounded to one /24 so a sweep stays small: a wider
 * prefix (a /8 on a carrier link, a /16 LAN) yields the /24 around [address]. Excludes [address] itself and the network
 * and broadcast addresses; a /31 or /32 has none.
 */
fun localSubnetHosts(address: String, prefixLength: Int): List<String> {
	val parts = address.split('.').map { it.toIntOrNull() ?: return emptyList() }
	if (parts.size != 4 || parts.any { it !in 0..255 } || prefixLength > 30) return emptyList()
	val ip = parts.fold(0L) { acc, b -> (acc shl 8) or b.toLong() }
	val bits = prefixLength.coerceIn(24, 30)
	val mask = (0xFFFFFFFFL shl (32 - bits)) and 0xFFFFFFFFL
	val network = ip and mask
	val broadcast = network or (mask.inv() and 0xFFFFFFFFL)
	return (network + 1 until broadcast)
		.filter { it != ip }
		.map { n -> listOf(24, 16, 8, 0).joinToString(".") { ((n shr it) and 0xFF).toString() } }
}
