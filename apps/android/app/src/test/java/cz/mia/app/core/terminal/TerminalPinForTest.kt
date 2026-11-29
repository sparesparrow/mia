package cz.mia.app.core.terminal

// @req REQ-AND-030

import cz.mia.app.core.onboarding.KnownPi
import cz.mia.app.core.onboarding.fingerprintOf
import java.io.ByteArrayOutputStream
import java.io.File
import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/**
 * A Pi entered before the address follower existed has no pin of its own; the follower adopts the key the Terminal
 * already pinned for that host, or the one the onboarding wizard vouched for, so the address can still follow it.
 */
class TerminalPinForTest {
	private fun wire(type: String, body: ByteArray): ByteArray {
		val out = ByteArrayOutputStream()
		fun string(b: ByteArray) {
			out.write(byteArrayOf((b.size ushr 24).toByte(), (b.size ushr 16).toByte(), (b.size ushr 8).toByte(), b.size.toByte()))
			out.write(b)
		}
		string(type.toByteArray())
		string(body)
		return out.toByteArray()
	}

	private val keyA = wire("ssh-ed25519", ByteArray(32) { 1 })
	private val keyB = wire("ssh-ed25519", ByteArray(32) { 2 })
	private fun pins(): File = File(Files.createTempDirectory("pins").toFile(), "known_hosts")

	@Test
	fun theKeyTheTerminalPinnedForTheHostIsReturned() {
		val file = pins()
		TerminalHostKeys(file).check("10.179.75.165", 22, keyA)
		assertEquals(fingerprintOf(keyA), TerminalHostKeys(file).pinFor("10.179.75.165", 22))
		assertNull(TerminalHostKeys(file).pinFor("10.179.75.165", 2222))
		assertNull(TerminalHostKeys(file).pinFor("10.194.110.48", 22))
	}

	@Test
	fun aVouchedPiCountsOnPort22AndAPinWins() {
		val file = pins()
		val vouched = { listOf(KnownPi(fingerprintOf(keyB), "192.168.4.1"), KnownPi(fingerprintOf(keyB), "10.0.0.5")) }
		TerminalHostKeys(file).check("10.0.0.5", 22, keyA)
		val keys = TerminalHostKeys(file, vouched)
		assertEquals(fingerprintOf(keyB), keys.pinFor("192.168.4.1", 22))
		assertEquals(fingerprintOf(keyA), keys.pinFor("10.0.0.5", 22))
		assertNull(keys.pinFor("192.168.4.1", 8022))
	}

	@Test
	fun theHostsWhereThePiWasSeenBeforeAreItsPinsOnPort22AndItsVouchedHosts() {
		val file = pins()
		TerminalHostKeys(file).check("10.81.80.165", 22, keyA)
		TerminalHostKeys(file).check("mia", 22, keyA)
		TerminalHostKeys(file).check("10.0.0.7", 22, keyB)
		TerminalHostKeys(file).check("10.0.0.8", 2222, keyA)
		val keys = TerminalHostKeys(file) { listOf(KnownPi(fingerprintOf(keyA), "192.168.4.1"), KnownPi(fingerprintOf(keyB), "10.0.0.9")) }
		assertEquals(listOf("10.81.80.165", "mia", "192.168.4.1"), keys.hostsFor(fingerprintOf(keyA)))
		assertEquals(emptyList<String>(), keys.hostsFor("SHA256:nobody"))
	}
}
