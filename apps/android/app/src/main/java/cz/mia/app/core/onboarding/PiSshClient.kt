package cz.mia.app.core.onboarding

import com.hierynomus.sshj.key.KeyAlgorithms
import java.security.Security
import net.schmizz.sshj.DefaultConfig
import net.schmizz.sshj.SSHClient
import org.bouncycastle.jce.provider.BouncyCastleProvider

/**
 * The key algorithms every SSH client to a Pi offers. sshj uses this one list both to negotiate the host key and to
 * sign the user's key, so it must hold ecdsa-sha2-nistp256 for the phone's EC P-256 key (#321). ssh-ed25519 comes
 * first, so a Pi with an ed25519 host key always presents that one.
 */
val PI_SSH_KEY_ALGORITHMS: List<String> = listOf("ssh-ed25519", "ecdsa-sha2-nistp256")

/**
 * The one place that builds an SSH client for a Pi whose host key is pinned (REQ-ONB-008): used by the host-key
 * reader, the enroll step, the install upload and the terminal. A Pi without an ed25519 host key may now present an
 * ECDSA one, but [FingerprintPinVerifier] and [ed25519FingerprintOrNull] refuse every key that is not ed25519.
 */
fun newPinnedPiSshClient(): SSHClient {
	// sshj needs the full BouncyCastle, not the cut-down copy Android ships under the same name.
	Security.removeProvider("BC")
	Security.insertProviderAt(BouncyCastleProvider(), 1)
	val config = DefaultConfig()
	config.keyAlgorithms = listOf(KeyAlgorithms.EdDSA25519(), KeyAlgorithms.ECDSASHANistp256())
	check(config.keyAlgorithms.map { it.name } == PI_SSH_KEY_ALGORITHMS)
	return SSHClient(config)
}
