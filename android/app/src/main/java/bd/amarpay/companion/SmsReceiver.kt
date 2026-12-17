package bd.amarpay.companion

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.provider.Telephony

/**
 * Receives SMS from the system, keeps only messages from allowlisted wallet
 * senders, and stores them for upload. The phone never decides whether an
 * invoice is paid; the server does that.
 */
class SmsReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Telephony.Sms.Intents.SMS_RECEIVED_ACTION) return

        val messages = Telephony.Sms.Intents.getMessagesFromIntent(intent) ?: return
        if (messages.isEmpty()) return

        val settings = SettingsStore(context).load()
        if (!settings.isConfigured) return
        val patterns = settings.senderPatterns
        if (patterns.isEmpty()) return

        val queue = SmsQueue(context)
        var queued = false

        messages
            .filter { it.originatingAddress != null }
            .groupBy { it.originatingAddress.orEmpty() }
            .forEach { (sender, parts) ->
                if (!SmsFilter.isWalletSender(sender, patterns)) return@forEach
                val body = parts.joinToString(separator = "") { it.messageBody.orEmpty() }
                if (body.isBlank()) return@forEach
                val receivedAt = parts.first().timestampMillis
                if (queue.add(sender, body, receivedAt, settings.normalizedServerUrl)) {
                    queued = true
                }
            }

        if (queued && settings.autoUpload && settings.isConfigured) {
            UploadScheduler.enqueue(context, allowMetered = settings.allowMetered)
        }
    }
}
