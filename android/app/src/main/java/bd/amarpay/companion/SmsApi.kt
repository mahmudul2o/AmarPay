package bd.amarpay.companion

import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.time.Instant

sealed interface UploadOutcome {
    data class Accepted(
        val summary: String,
        val invoiceNumber: String? = null,
        val invoiceStatus: String? = null,
        val amountPoisha: Long? = null,
        val transactionId: String? = null,
    ) : UploadOutcome

    data class Unauthorized(val summary: String) : UploadOutcome
    data class Rejected(val summary: String) : UploadOutcome
    data class Retry(val reason: String) : UploadOutcome
}

/**
 * Minimal HTTP client for the owner's server. No third-party networking
 * library is used, so the only network destination is the configured URL.
 */
class SmsApi(private val settings: AppSettings) {

    fun checkHealth(): Result<String> = runCatching {
        val connection = openConnection("/api/v1/health", "GET")
        try {
            val code = connection.responseCode
            if (code !in 200..299) {
                throw IOException("Server returned HTTP $code")
            }
            connection.readBodyText()
        } finally {
            connection.disconnect()
        }
    }

    fun post(item: QueuedSms): UploadOutcome {
        val payload = JSONObject()
            .put("sender_id", item.sender)
            .put("message", item.message)
            .put("received_at", Instant.ofEpochMilli(item.receivedAtMillis).toString())

        return try {
            val connection = openConnection("/api/v1/sms/events", "POST")
            connection.doOutput = true
            try {
                connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                connection.outputStream.use { stream ->
                    stream.write(payload.toString().toByteArray(Charsets.UTF_8))
                }
                val code = connection.responseCode
                val body = connection.readBodyText()
                when {
                    code in 200..299 -> parseAccepted(body)
                    code == 401 || code == 403 ->
                        UploadOutcome.Unauthorized("Device token rejected (HTTP $code)")
                    code in 400..499 ->
                        UploadOutcome.Rejected("Server rejected SMS (HTTP $code): ${detail(body)}")
                    else -> UploadOutcome.Retry("Server error HTTP $code")
                }
            } finally {
                connection.disconnect()
            }
        } catch (error: IOException) {
            UploadOutcome.Retry(error.message ?: "Network error")
        }
    }

    private fun openConnection(path: String, method: String): HttpURLConnection =
        openRequest(settings, path, method)

    private fun parseAccepted(body: String): UploadOutcome.Accepted {
        val json = runCatching { JSONObject(body) }.getOrNull()
            ?: return UploadOutcome.Accepted("Uploaded")
        val invoice = json.optString("invoice_number").takeIf { it.isNotBlank() && it != "null" }
        val invoiceStatus = json.optString("invoice_status").takeIf { it.isNotBlank() && it != "null" }
        val trx = json.optString("transaction_id").takeIf { it.isNotBlank() && it != "null" }
        val amountPoisha = if (json.has("amount_poisha") && !json.isNull("amount_poisha")) {
            json.optLong("amount_poisha")
        } else {
            null
        }
        val parts = buildList {
            add(json.optString("status").ifBlank { "received" })
            if (invoice != null) add(invoice)
            if (invoiceStatus != null) add(invoiceStatus)
        }
        return UploadOutcome.Accepted(
            summary = parts.joinToString(" · "),
            invoiceNumber = invoice,
            invoiceStatus = invoiceStatus,
            amountPoisha = amountPoisha,
            transactionId = trx,
        )
    }

    private fun detail(body: String): String {
        val json = runCatching { JSONObject(body) }.getOrNull() ?: return "no details"
        return json.optString("detail").ifBlank { "no details" }
    }
}
