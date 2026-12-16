package bd.amarpay.companion

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class InvoiceFilterTest {

    private fun sample(number: String, client: String, desc: String, status: String) = InvoiceSummary(
        number = number,
        clientName = client,
        description = desc,
        status = status,
        amountBdt = "500.00",
        dueDate = null,
        updatedAt = null,
        payUrl = "https://pay.example.com/i/abc",
    )

    @Test
    fun filtersByClientNumberOrDescription() {
        val inv = sample("INV-20261216-AA11BB", "Rahim Traders", "Website redesign", "awaiting_payment")
        assertTrue(InvoiceFilter.matches(inv, ""))
        assertTrue(InvoiceFilter.matches(inv, "rahim"))
        assertTrue(InvoiceFilter.matches(inv, "aa11bb"))
        assertTrue(InvoiceFilter.matches(inv, "REDESIGN"))
        assertFalse(InvoiceFilter.matches(inv, "Karim"))
    }

    @Test
    fun selectsOnlyOpenInvoices() {
        val open = sample("INV-1", "A", "Open", "awaiting_payment")
        val paid = sample("INV-2", "B", "Paid", "paid")
        val cancelled = sample("INV-3", "C", "Cancelled", "cancelled")

        assertEquals(listOf("INV-1"), InvoiceFilter.openInvoices(listOf(open, paid, cancelled)).map { it.number })
    }
}
