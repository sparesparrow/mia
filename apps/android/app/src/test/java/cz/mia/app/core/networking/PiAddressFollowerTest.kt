package cz.mia.app.core.networking

// @req REQ-AND-030

import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The Pi gets another address on every network (hotspot, home Wi-Fi, USB tether). The app follows it there, but only to
 * a host that shows the Pi's pinned SSH host key, so the API key never goes to another machine.
 */
class PiAddressFollowerTest {
	private val pi = "SHA256:pi"
	private val other = "SHA256:router"

	private class FakeNet(
		val open: Set<String>,
		val keys: Map<String, String>,
		val found: List<String> = emptyList(),
	) {
		val handshakes = mutableListOf<String>()
		val probes = mutableListOf<String>()
		var scans = 0

		fun follower() = PiAddressFollower(
			isOpen = { host, port -> probes += "$host:$port"; host in open },
			fingerprint = { host -> handshakes += host; keys[host] },
			candidates = { _ -> scans++; found },
		)
	}

	private val old = PiEndpoint("http", "10.179.75.165", 8000)

	@Test
	fun firstReachableCheckPinsTheHostKey() = runTest {
		val net = FakeNet(open = setOf(old.host), keys = mapOf(old.host to pi))
		assertEquals(FollowOutcome.Pinned(pi), net.follower().check(old, pinned = null))
	}

	@Test
	fun theSameReachablePiIsVerifiedOnceAndThenLeftAlone() = runTest {
		val net = FakeNet(open = setOf(old.host), keys = mapOf(old.host to pi))
		val follower = net.follower()
		assertEquals(FollowOutcome.Unchanged, follower.check(old, pi))
		assertEquals(FollowOutcome.Unchanged, follower.check(old, pi))
		assertEquals(listOf(old.host), net.handshakes)
		assertEquals(0, net.scans)
	}

	@Test
	fun anUnreachablePiIsFoundAtTheHostThatShowsThePinnedKey() = runTest {
		val net = FakeNet(
			open = setOf("192.168.1.1", "10.194.110.48"),
			keys = mapOf("192.168.1.1" to other, "10.194.110.48" to pi),
			found = listOf("192.168.1.1", "10.194.110.48"),
		)
		assertEquals(FollowOutcome.Moved("10.194.110.48"), net.follower().check(old, pi))
		assertTrue("candidates are probed on the Pi's API port", "10.194.110.48:8000" in net.probes)
	}

	@Test
	fun aHostWithAnotherKeyIsNeverChosen() = runTest {
		val net = FakeNet(open = setOf("192.168.1.1"), keys = mapOf("192.168.1.1" to other), found = listOf("192.168.1.1"))
		assertEquals(FollowOutcome.NotFound, net.follower().check(old, pi))
	}

	@Test
	fun withoutAPinTheAddressIsNeverMoved() = runTest {
		val net = FakeNet(open = setOf("10.194.110.48"), keys = mapOf("10.194.110.48" to pi), found = listOf("10.194.110.48"))
		assertEquals(FollowOutcome.NotFound, net.follower().check(old, pinned = null))
		assertEquals(emptyList<String>(), net.handshakes)
	}

	@Test
	fun anotherMachineAtTheOldAddressIsLeftForThePi() = runTest {
		val net = FakeNet(
			open = setOf(old.host, "192.168.1.100"),
			keys = mapOf(old.host to other, "192.168.1.100" to pi),
			found = listOf("192.168.1.100"),
		)
		assertEquals(FollowOutcome.Moved("192.168.1.100"), net.follower().check(old, pi))
	}

	@Test
	fun closedDuplicateAndCurrentCandidatesCostNoHandshake() = runTest {
		val net = FakeNet(
			open = setOf("10.194.110.48"),
			keys = mapOf("10.194.110.48" to pi),
			found = listOf(old.host, "10.0.0.9", "10.194.110.48", "10.194.110.48"),
		)
		assertEquals(FollowOutcome.Moved("10.194.110.48"), net.follower().check(old, pi))
		assertEquals(listOf("10.194.110.48"), net.handshakes)
		assertEquals(1, net.probes.count { it == "10.194.110.48:8000" })
	}

	@Test
	fun aPiThatCameBackIsVerifiedAgain() = runTest {
		var up = true
		val handshakes = mutableListOf<String>()
		val follower = PiAddressFollower(
			isOpen = { _, _ -> up },
			fingerprint = { host -> handshakes += host; pi },
			candidates = { emptyList() },
		)
		follower.check(old, pi)
		up = false
		assertEquals(FollowOutcome.NotFound, follower.check(old, pi))
		up = true
		follower.check(old, pi)
		assertEquals(listOf(old.host, old.host), handshakes)
	}

	@Test
	fun endpointKeepsSchemeAndPortWhenTheHostChanges() {
		val endpoint = PiEndpoint.of("http://10.179.75.165:8000/")!!
		assertEquals(PiEndpoint("http", "10.179.75.165", 8000), endpoint)
		assertEquals("http://10.194.110.48:8000", endpoint.withHost("10.194.110.48").address())
		assertEquals("https://[fd7a::1]:8443", PiEndpoint("https", "fd7a::1", 8443).address())
		assertNull(PiEndpoint.of("not a url"))
	}

	@Test
	fun localSubnetHostsAreBoundedToOne24AndSkipOurOwnAddress() {
		val tether = localSubnetHosts("10.194.110.34", 24)
		assertEquals(253, tether.size)
		assertTrue("10.194.110.48" in tether)
		assertFalse("10.194.110.34" in tether || "10.194.110.0" in tether || "10.194.110.255" in tether)
		assertEquals((1..14).map { "192.168.43.$it" } - "192.168.43.10", localSubnetHosts("192.168.43.10", 28))
		assertEquals(253, localSubnetHosts("10.25.181.185", 8).size)
		assertEquals(emptyList<String>(), localSubnetHosts("100.72.8.43", 32))
	}

	@Test
	fun onlyTetherHotspotAndWifiLinksAreSwept() {
		listOf("rndis0", "ap0", "swlan0", "wlan0", "usb0", "ncm0", "eth0").forEach { assertTrue(it, isLocalLink(it)) }
		listOf("tun1", "ccmni1", "lo", "dummy0", "rmnet_data0").forEach { assertFalse(it, isLocalLink(it)) }
	}
}
