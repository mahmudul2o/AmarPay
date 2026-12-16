package bd.amarpay.companion

import java.math.BigDecimal
import java.text.DecimalFormat
import java.text.DecimalFormatSymbols
import java.util.Locale

private val MONEY_FORMAT = DecimalFormat("#,##0.00", DecimalFormatSymbols(Locale.US))

internal fun moneyFromPoisha(poisha: Long): String =
    "৳ " + MONEY_FORMAT.format(BigDecimal.valueOf(poisha, 2))

internal fun money(amount: String): String {
    val value = amount.toBigDecimalOrNull() ?: BigDecimal.ZERO
    return "৳ " + MONEY_FORMAT.format(value)
}
