package cz.mia.app.core.audio

import cz.mia.app.core.voice.SpeechPriority
import cz.mia.app.core.voice.SpeechRequest
import cz.mia.app.core.voice.console.ConsoleEvent

/**
 * The phone speaks MIA's replies when the driver chose the phone speaker (ADR-0030, REQ-AND-030).
 *
 * The Pi stays silent for exactly as long as the speech lasts while this console is connected, so the phone says
 * every [ConsoleEvent.Spoken] that carries words. A warning (priority above 0) interrupts whatever is playing.
 * The words come from the Pi already rendered in the persona and language in use; nothing is translated here.
 */
object PhoneSpeaker {
    /** What to say for [event], or null when the phone is not the speaker or there are no words. */
    fun utterance(event: ConsoleEvent, phoneSpeaks: Boolean): SpeechRequest? {
        if (!phoneSpeaks || event !is ConsoleEvent.Spoken) return null
        val text = event.text.trim()
        if (text.isEmpty()) return null
        val priority = if (event.priority > 0) SpeechPriority.CRITICAL else SpeechPriority.NORMAL
        return SpeechRequest(text, priority)
    }

    /** The phone speaks while the stored choice is the phone speaker; the Pi decides the rest. */
    fun phoneSpeaks(report: AudioSettingsReport?): Boolean = report?.replyOutput == ReplyOutput.PHONE_SPEAKER
}
