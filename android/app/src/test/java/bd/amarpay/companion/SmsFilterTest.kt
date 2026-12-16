package bd.amarpay.companion

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SmsFilterTest {

    private val defaults = listOf("bkash", "nagad", "rocket", "upay")

    @Test
    fun matchesWalletNamesIgnoringCaseAndPunctuation() {
        assertTrue(SmsFilter.isWalletSender("bKash", defaults))
        assertTrue(SmsFilter.isWalletSender("bKash Ltd.", defaults))
        assertTrue(SmsFilter.isWalletSender("NAGAD", defaults))
        assertTrue(SmsFilter.isWalletSender("Rocket", defaults))
        assertTrue(SmsFilter.isWalletSender("upay", defaults))
    }

    @Test
    fun matchesConfiguredShortCode() {
        assertTrue(SmsFilter.isWalletSender("16247", listOf("16247")))
    }

    @Test
    fun rejectsUnknownSenders() {
        assertFalse(SmsFilter.isWalletSender("GP", defaults))
        assertFalse(SmsFilter.isWalletSender("Unknown", defaults))
        assertFalse(SmsFilter.isWalletSender("", defaults))
    }

    @Test
    fun emptyAllowlistRejectsEverything() {
        assertFalse(SmsFilter.isWalletSender("bKash", emptyList()))
    }
}
