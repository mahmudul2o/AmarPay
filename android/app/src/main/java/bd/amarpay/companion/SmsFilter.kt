package bd.amarpay.companion

/**
 * Matches a sender ID such as "bKash", "NAGAD" or a short code against the
 * owner's allowlist. Matching is case-insensitive and ignores punctuation so
 * "bKash Ltd." still matches "bkash".
 */
object SmsFilter {
    fun normalizeSender(sender: String): String =
        sender.lowercase().filter { it.isLetterOrDigit() }

    fun isWalletSender(sender: String, patterns: List<String>): Boolean {
        val normalized = normalizeSender(sender)
        if (normalized.isEmpty()) return false
        return patterns.any { pattern ->
            val candidate = normalizeSender(pattern)
            candidate.isNotEmpty() &&
                (normalized == candidate || normalized.contains(candidate))
        }
    }
}
