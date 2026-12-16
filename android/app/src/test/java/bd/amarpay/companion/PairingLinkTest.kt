package bd.amarpay.companion

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PairingLinkTest {

    @Test
    fun parsesValidPairingLink() {
        val parsed = PairingLink.parse(
            "amarpay://pair?server=https%3A%2F%2Fpay.example.com%2F&token=tok_abc123",
        )
        assertEquals(PairingConfig("https://pay.example.com", "tok_abc123"), parsed)
    }

    @Test
    fun rejectsMissingTokenOrInvalidScheme() {
        assertNull(PairingLink.parse("https://pay.example.com/pair?token=abc"))
        assertNull(PairingLink.parse("amarpay://pair?server=https://pay.example.com"))
        assertNull(PairingLink.parse("amarpay://other?server=https://pay.example.com&token=abc"))
        assertNull(PairingLink.parse(""))
    }

    @Test
    fun enforcesHttpsOutsideDebugBuilds() {
        assertTrue(AppSettings.isServerUrlAllowed("https://pay.example.com", allowCleartext = false))
        assertFalse(AppSettings.isServerUrlAllowed("http://127.0.0.1:8000", allowCleartext = false))
        assertTrue(AppSettings.isServerUrlAllowed("http://127.0.0.1:8000", allowCleartext = true))
    }
}
