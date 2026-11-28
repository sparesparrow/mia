package cz.mia.app.features.voice

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import cz.mia.app.core.audio.AudioSettingsRepository
import cz.mia.app.core.audio.AudioSettingsResult
import cz.mia.app.core.audio.PhoneSpeaker
import cz.mia.app.core.networking.PiConnection
import cz.mia.app.core.audio.AudioSettingsRepository
import cz.mia.app.core.audio.AudioSettingsResult
import cz.mia.app.core.audio.PhoneSpeaker
import cz.mia.app.core.networking.PiConnectionProvider
import cz.mia.app.core.voice.SpeechPriority
import cz.mia.app.core.voice.VoiceManager
import cz.mia.app.core.voice.console.ConsoleCommand
import cz.mia.app.core.voice.console.ConsoleEvent
import cz.mia.app.core.voice.console.OkHttpVoiceSocketFactory
import cz.mia.app.core.voice.console.VoiceConsoleClient
import cz.mia.app.core.voice.console.VoiceConsoleState
import cz.mia.app.core.voice.mic.MicStreamController
import cz.mia.app.core.voice.mic.PushToTalk
import dagger.hilt.android.lifecycle.HiltViewModel
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import okhttp3.OkHttpClient
import javax.inject.Inject

@HiltViewModel
class VoiceConsoleViewModel @Inject constructor(
    private val piConnection: PiConnectionProvider,
    private val okHttpClient: OkHttpClient,
    private val voice: VoiceManager,
    private val audioSettings: AudioSettingsRepository,
) : ViewModel() {
    private var client: VoiceConsoleClient? = null
    private var clientTarget: PiConnection? = null
    private var stateJob: Job? = null
    private var settingsJob: Job? = null

    /** The driver chose the phone speaker on the Pi (ADR-0030): this phone says MIA's replies. */
    @Volatile
    private var phoneSpeaks = false

    private val _state = MutableStateFlow(VoiceConsoleState())
    val state: StateFlow<VoiceConsoleState> = _state.asStateFlow()

    /** Called when the screen appears. Connects to the Pi in Settings, which may have changed since last time. */
    fun start() {
        val target = piConnection.current()
        if (client == null || clientTarget != target) {
            client?.disconnect()
            stateJob?.cancel()
            val fresh = VoiceConsoleClient(
                url = consoleUrl(target.wsBaseUrl),
                headers = authHeaders(target.apiKey),
                factory = OkHttpVoiceSocketFactory(okHttpClient),
                scope = viewModelScope,
                onEvent = ::onEvent,
            )
            client = fresh
            clientTarget = target
            stateJob = viewModelScope.launch { fresh.state.collect { onState(it) } }
        }
        client?.connect()
        watchAudioSettings()
    }

    /** Reads the Pi's audio choice now and every [SETTINGS_REFRESH_MS], so a change made elsewhere is followed. */
    private fun watchAudioSettings() {
        if (settingsJob?.isActive == true) return
        settingsJob = viewModelScope.launch {
            while (isActive) {
                val result = audioSettings.load()
                if (result is AudioSettingsResult.Ok) phoneSpeaks = PhoneSpeaker.phoneSpeaks(result.report)
                delay(SETTINGS_REFRESH_MS)
            }
        }
    }

    private fun onEvent(event: ConsoleEvent) {
        val request = PhoneSpeaker.utterance(event, phoneSpeaks) ?: return
        viewModelScope.launch {
            if (request.priority == SpeechPriority.CRITICAL) voice.speakNow(request.text, request.priority)
            else voice.speak(request)
        }
    }

    /** Called when the screen goes away, so a hidden console does not hold the session open. */
    fun stop() {
        client?.disconnect()
        settingsJob?.cancel()
        MicStreamController.setTalking(false)
    }

    /** Push-to-talk (ADR-0021): the phone's microphone streams only while the Pi's machine is `listening`. */
    private fun onState(state: VoiceConsoleState) {
        _state.value = state
        MicStreamController.setTalking(PushToTalk.streaming(state.machineState, state.connection))
    }

    fun press(command: ConsoleCommand): Boolean = client?.send(command) ?: false

    override fun onCleared() {
        client?.disconnect()
        MicStreamController.setTalking(false)
    }

    companion object {
        const val SETTINGS_REFRESH_MS = 15_000L

        fun consoleUrl(wsBaseUrl: String): String = wsBaseUrl.trimEnd('/') + "/ws/voice"

        /** The Pi wants the key in a header, never in the URL (REQ-SEC-001). No key, no header. */
        fun authHeaders(apiKey: String): Map<String, String> = PiConnection.headersFor(apiKey)
    }
}
