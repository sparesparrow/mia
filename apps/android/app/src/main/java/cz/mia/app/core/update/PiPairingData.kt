package cz.mia.app.core.update

/** Short-lived radio handoff returned over host-key-pinned SSH after a valid grant. The Wi-Fi password is secret. */
data class PiPairingData(
	val bluetoothAddress: String,
	val wifiSsid: String,
	val wifiPassword: String,
	val wifiHost: String,
) {
	override fun toString(): String =
		"PiPairingData(bluetoothAddress=$bluetoothAddress, wifiSsid=$wifiSsid, wifiPassword=<redacted>, wifiHost=$wifiHost)"

	companion object {
		fun parse(json: com.google.gson.JsonObject?): PiPairingData? {
			if (json == null) return null
			return try {
				val address = json.get("bluetooth_address").asString
				val ssid = json.get("wifi_ssid").asString
				val password = json.get("wifi_password").asString
				val host = json.get("wifi_host").asString
				if (!MAC.matches(address) || ssid.isBlank() || ssid.length > 32 || password.length !in 8..63 ||
					!HOST.matches(host)) return null
				PiPairingData(address, ssid, password, host)
			} catch (_: RuntimeException) {
				null
			}
		}

		private val MAC = Regex("^(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")
		private val HOST = Regex("^[A-Za-z0-9.-]{1,253}$")
	}
}
