package cz.mia.app.core.onboarding

import android.Manifest
import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.net.wifi.WifiNetworkSpecifier
import android.os.Build
import androidx.core.content.ContextCompat
import cz.mia.app.core.update.PiPairingData
import kotlin.coroutines.resume
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withTimeoutOrNull

/** The Android system dialogs for pairing with the Pi's grant-authorized Bluetooth and MIA-Car Wi-Fi. */
class AndroidSystemPairing(
	private val context: Context,
	private val requestConnectPermission: suspend () -> Boolean,
	private val requestWifiPermission: suspend () -> Boolean = { false },
	private val piBluetoothAddress: () -> String? = { null },
) : SystemPairing {
	@Volatile private var pairingData: PiPairingData? = null
	@Volatile private var activeWifiCallback: ConnectivityManager.NetworkCallback? = null

	override fun configure(data: PiPairingData?) {
		pairingData = data
	}

	@SuppressLint("MissingPermission") // checked in hasConnectPermission() before any Bluetooth call
	override suspend fun bondBluetooth(): StepOutcome {
		val address = pairingData?.bluetoothAddress ?: piBluetoothAddress()
			?: return StepOutcome.Unavailable("The Pi did not provide its Bluetooth address")
		if (!hasConnectPermission() && !requestConnectPermission()) return StepOutcome.Cancelled("permission")
		if (!hasConnectPermission()) return StepOutcome.Cancelled("permission")
		val adapter: BluetoothAdapter = ContextCompat.getSystemService(context, BluetoothManager::class.java)?.adapter
			?: return StepOutcome.Unavailable("This phone has no Bluetooth")
		if (!adapter.isEnabled) return StepOutcome.Failed("Bluetooth is turned off")
		val device = try {
			adapter.getRemoteDevice(address)
		} catch (e: IllegalArgumentException) {
			return StepOutcome.Failed("The Pi's Bluetooth address is not valid")
		}
		if (device.bondState == BluetoothDevice.BOND_BONDED) return StepOutcome.Done
		return withTimeoutOrNull(BOND_TIMEOUT_MS) { awaitBond(device) } ?: StepOutcome.Failed("Pairing timed out")
	}

	override suspend fun suggestWifi(): StepOutcome {
		if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) {
			return StepOutcome.Unavailable("Android 10 or later is required for the approved Wi-Fi connection flow")
		}
		val data = pairingData ?: return StepOutcome.Unavailable("The Pi did not provide its hotspot credentials")
		if (!hasWifiPermission() && !requestWifiPermission()) return StepOutcome.Cancelled("permission")
		if (!hasWifiPermission()) return StepOutcome.Cancelled("permission")
		val manager = ContextCompat.getSystemService(context, ConnectivityManager::class.java)
			?: return StepOutcome.Unavailable("Android's Wi-Fi connection service is unavailable")
		return withTimeoutOrNull(WIFI_TIMEOUT_MS) { requestWifi(manager, data) }
			?: StepOutcome.Failed("The Wi-Fi connection was not completed before it timed out")
	}

	@SuppressLint("MissingPermission") // required Wi-Fi permission is checked before requestNetwork()
	private suspend fun requestWifi(manager: ConnectivityManager, data: PiPairingData): StepOutcome =
		suspendCancellableCoroutine { cont ->
			val specifier = try {
				WifiNetworkSpecifier.Builder()
					.setSsid(data.wifiSsid)
					.setWpa2Passphrase(data.wifiPassword)
					.build()
			} catch (_: IllegalArgumentException) {
				cont.resume(StepOutcome.Failed("The Pi's Wi-Fi credentials are invalid"))
				return@suspendCancellableCoroutine
			}
			val request = NetworkRequest.Builder()
				.addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
				.removeCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
				.setNetworkSpecifier(specifier)
				.build()
			lateinit var callback: ConnectivityManager.NetworkCallback
			callback = object : ConnectivityManager.NetworkCallback() {
				override fun onAvailable(network: Network) {
					if (!cont.isActive) return
					if (!manager.bindProcessToNetwork(network)) {
						if (cont.isActive) cont.resume(StepOutcome.Failed("Android could not route MIA traffic over the Pi Wi-Fi"))
						runCatching { manager.unregisterNetworkCallback(this) }
						return
					}
					activeWifiCallback = this
					cont.resume(StepOutcome.Done)
				}

				override fun onUnavailable() {
					if (cont.isActive) cont.resume(StepOutcome.Cancelled("the Wi-Fi connection was declined"))
					runCatching { manager.unregisterNetworkCallback(this) }
				}

				override fun onLost(network: Network) {
					if (activeWifiCallback === this) {
						manager.bindProcessToNetwork(null)
						activeWifiCallback = null
					}
				}
			}
			cont.invokeOnCancellation {
				if (activeWifiCallback !== callback) runCatching { manager.unregisterNetworkCallback(callback) }
			}
			try {
				manager.requestNetwork(request, callback, WIFI_TIMEOUT_MS.toInt())
			} catch (_: SecurityException) {
				if (cont.isActive) cont.resume(StepOutcome.Cancelled("permission"))
				runCatching { manager.unregisterNetworkCallback(callback) }
			} catch (_: RuntimeException) {
				if (cont.isActive) cont.resume(StepOutcome.Failed("Android could not request the Pi Wi-Fi network"))
				runCatching { manager.unregisterNetworkCallback(callback) }
			}
		}

	override fun releaseWifi() {
		val manager = ContextCompat.getSystemService(context, ConnectivityManager::class.java) ?: return
		manager.bindProcessToNetwork(null)
		activeWifiCallback?.let { runCatching { manager.unregisterNetworkCallback(it) } }
		activeWifiCallback = null
	}

	private fun hasConnectPermission(): Boolean =
		Build.VERSION.SDK_INT < Build.VERSION_CODES.S ||
			ContextCompat.checkSelfPermission(context, Manifest.permission.BLUETOOTH_CONNECT) == PackageManager.PERMISSION_GRANTED

	private fun hasWifiPermission(): Boolean = when {
		Build.VERSION.SDK_INT >= 33 -> ContextCompat.checkSelfPermission(context, Manifest.permission.NEARBY_WIFI_DEVICES) == PackageManager.PERMISSION_GRANTED
		else -> ContextCompat.checkSelfPermission(context, Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED
	}

	@SuppressLint("MissingPermission")
	private suspend fun awaitBond(device: BluetoothDevice): StepOutcome = suspendCancellableCoroutine { cont ->
		var sawBonding = false
		val receiver = object : BroadcastReceiver() {
			override fun onReceive(c: Context?, intent: Intent?) {
				if (intent == null || intent.action != BluetoothDevice.ACTION_BOND_STATE_CHANGED) return
				@Suppress("DEPRECATION")
				val changed = intent.getParcelableExtra<BluetoothDevice>(BluetoothDevice.EXTRA_DEVICE)
				if (changed?.address != device.address) return
				val now = intent.getIntExtra(BluetoothDevice.EXTRA_BOND_STATE, BluetoothDevice.ERROR)
				val outcome = when {
					now == BluetoothDevice.BOND_BONDED -> StepOutcome.Done
					now == BluetoothDevice.BOND_BONDING -> { sawBonding = true; null }
					now == BluetoothDevice.BOND_NONE && sawBonding -> StepOutcome.Cancelled("the pairing was not confirmed")
					else -> null
				}
				if (outcome != null && cont.isActive) {
					runCatching { context.unregisterReceiver(this) }
					cont.resume(outcome)
				}
			}
		}
		ContextCompat.registerReceiver(
			context,
			receiver,
			IntentFilter(BluetoothDevice.ACTION_BOND_STATE_CHANGED),
			ContextCompat.RECEIVER_EXPORTED,
		)
		cont.invokeOnCancellation { runCatching { context.unregisterReceiver(receiver) } }
		if (!device.createBond() && cont.isActive) {
			runCatching { context.unregisterReceiver(receiver) }
			cont.resume(StepOutcome.Failed("Android could not start pairing"))
		}
	}

	private companion object {
		const val BOND_TIMEOUT_MS = 90_000L
		const val WIFI_TIMEOUT_MS = 120_000L
	}
}
