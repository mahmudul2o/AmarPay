package bd.amarpay.companion

import android.content.Context
import android.provider.Telephony

/**
 * One-time backfill for payments that arrived before the app was installed.
 * Requires READ_SMS; results are deduplicated by the local queue and again by
 * the server's message hash.
 */
object InboxScanner {

    data class ScanResult(val matched: Int, val queued: Int)

    fun scan(context: Context, limit: Int = 300): ScanResult {
        val settings = SettingsStore(context).load()
        if (!settings.isConfigured) return ScanResult(0, 0)
        val patterns = settings.senderPatterns
        if (patterns.isEmpty()) return ScanResult(0, 0)

        val queue = SmsQueue(context)
        val projection = arrayOf(
            Telephony.Sms.ADDRESS,
            Telephony.Sms.BODY,
            Telephony.Sms.DATE,
        )

        var matched = 0
        var queued = 0

        context.contentResolver.query(
            Telephony.Sms.Inbox.CONTENT_URI,
            projection,
            null,
            null,
            "${Telephony.Sms.DATE} DESC",
        )?.use { cursor ->
            val addressIndex = cursor.getColumnIndexOrThrow(Telephony.Sms.ADDRESS)
            val bodyIndex = cursor.getColumnIndexOrThrow(Telephony.Sms.BODY)
            val dateIndex = cursor.getColumnIndexOrThrow(Telephony.Sms.DATE)

            while (cursor.moveToNext() && matched < limit) {
                val sender = cursor.getString(addressIndex) ?: continue
                if (!SmsFilter.isWalletSender(sender, patterns)) continue
                matched += 1

                val body = cursor.getString(bodyIndex) ?: continue
                if (body.isBlank()) continue

                val receivedAt = cursor.getLong(dateIndex)
                if (queue.add(sender, body, receivedAt, settings.normalizedServerUrl)) {
                    queued += 1
                }
            }
        }

        if (queued > 0 && settings.autoUpload && settings.isConfigured) {
            UploadScheduler.enqueue(context, allowMetered = settings.allowMetered)
        }
        return ScanResult(matched, queued)
    }
}
