package bd.amarpay.companion

import org.junit.Assert.assertEquals
import org.junit.Test

class FormatTest {

    @Test
    fun formatsPoishaAndDecimalAmountsWithGrouping() {
        assertEquals("৳ 1,500.00", moneyFromPoisha(150000))
        assertEquals("৳ 0.50", moneyFromPoisha(50))
        assertEquals("৳ 2,500.50", money("2500.5"))
        assertEquals("৳ 0.00", money("not a number"))
    }
}
