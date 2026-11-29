package cz.mia.app.core.onboarding

// @req REQ-ONB-008

import cz.mia.app.core.terminal.TERMINAL_KEY_ALGORITHMS
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test

/**
 * The SSH client used for onboarding (#321): sshj signs the phone's EC P-256 key from the same list it negotiates
 * host keys with, so the list must hold ecdsa-sha2-nistp256, while the host-key pin keeps refusing anything but ed25519.
 */
class PiSshClientTest {
	private fun wire(type: String, key: ByteArray): ByteArray {
		fun field(b: ByteArray) = byteArrayOf(0, 0, (b.size shr 8).toByte(), b.size.toByte()) + b
		return field(type.toByteArray(Charsets.US_ASCII)) + field(key)
	}

	@Test
	fun offersEd25519FirstThenEcdsaP256() {
		assertEquals(
			listOf("ssh-ed25519", "ecdsa-sha2-nistp256"),
			newPinnedPiSshClient().transport.config.keyAlgorithms.map { it.name },
		)
	}

	@Test
	fun terminalAndOnboardingShareOneList() {
		assertEquals(PI_SSH_KEY_ALGORITHMS, TERMINAL_KEY_ALGORITHMS)
	}

	@Test
	fun ecdsaHostKeyIsStillRefusedByThePin() {
		val ed = wire("ssh-ed25519", ByteArray(32) { it.toByte() })
		val ecdsa = wire("ecdsa-sha2-nistp256", ByteArray(65) { it.toByte() })
		val fp = ed25519FingerprintOrNull(ed)
		assertNotNull(fp)
		assertFalse(FingerprintPinVerifier(fp!!).accepts(ecdsa))
		assertNull(ed25519FingerprintOrNull(ecdsa))
	}
}
