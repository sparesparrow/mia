package cz.mia.app.core.terminal

import cz.mia.app.core.onboarding.PI_SSH_KEY_ALGORITHMS
import cz.mia.app.core.onboarding.newPinnedPiSshClient
import net.schmizz.sshj.SSHClient

/**
 * The key algorithms the terminal's client offers (REQ-AND-029): the same list as every Pi client, ed25519 host keys
 * first and the phone's ECDSA P-256 key for sign-in. [TerminalHostKeys] refuses any host key type but ed25519.
 */
val TERMINAL_KEY_ALGORITHMS: List<String> = PI_SSH_KEY_ALGORITHMS

/** An SSH client for the terminal: ed25519 host keys first, and the phone's ECDSA P-256 key for sign-in. */
fun newTerminalSshClient(): SSHClient = newPinnedPiSshClient()
