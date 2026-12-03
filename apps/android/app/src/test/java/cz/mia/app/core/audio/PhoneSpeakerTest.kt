package cz.mia.app.core.audio

// @req REQ-AND-031

import cz.mia.app.core.voice.SpeechPriority
import cz.mia.app.core.voice.console.ConsoleEvent
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PhoneSpeakerTest {
    private fun spoken(text: String, priority: Int = 0) =
        ConsoleEvent.Spoken("raw", emptyMap(), priority, 7L, text)

    @Test
    fun `the phone says the Pi's words only when it is the speaker`() {
        assertEquals("Okay, lights on.", PhoneSpeaker.utterance(spoken("Okay, lights on."), true)?.text)
        assertNull(PhoneSpeaker.utterance(spoken("Okay, lights on."), false))
    }

    @Test
    fun `a warning interrupts and an empty or other event says nothing`() {
        assertEquals(SpeechPriority.CRITICAL, PhoneSpeaker.utterance(spoken("Coolant at 110 degrees.", 1), true)?.priority)
        assertEquals(SpeechPriority.NORMAL, PhoneSpeaker.utterance(spoken("Hello"), true)?.priority)
        assertNull(PhoneSpeaker.utterance(spoken("  "), true))
        assertNull(PhoneSpeaker.utterance(ConsoleEvent.Transcript("pair speaker", 3L), true))
    }

    @Test
    fun `the stored choice decides`() {
        val report = AudioSettingsReport(
            micTransport = MicTransport.WIFI,
            replyOutput = ReplyOutput.PHONE_SPEAKER,
            effectiveMic = MicTransport.WIFI,
            effectiveReply = ReplyOutput.PI_SPEAKER,
            micAvailable = emptyMap(),
            replyAvailable = emptyMap(),
            btAudioAvailable = false,
        )
        assertTrue(PhoneSpeaker.phoneSpeaks(report))
        assertFalse(PhoneSpeaker.phoneSpeaks(report.copy(replyOutput = ReplyOutput.PI_SPEAKER)))
        assertFalse(PhoneSpeaker.phoneSpeaks(null))
    }
}
