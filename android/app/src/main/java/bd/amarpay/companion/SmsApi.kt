package bd.amarpay.companion

import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.time.Instant

sealed interface UploadOutcome {
    data class Accepted(val summary: String) : UploadOutcome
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
            readBody(connection, code)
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
                val body = readBody(connection, code)
                when {
                    code in 200..299 -> UploadOutcome.Accepted(summarize(body))
                    code == 401 || code == 403 ->
                        UploadOutcome.Rejected("Device token rejected (HTTP $code)")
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

    private fun openConnection(path: String, method: String): HttpURLConnection {
        val url = URL(settings.normalizedServerUrl + path)
        return (url.openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = CONNECT_TIMEOUT_MS
            readTimeout = READ_TIMEOUT_MS
            setRequestProperty("Accept", "application/json")
            if (settings.deviceToken.isNotBlank()) {
                setRequestProperty("Authorization", "Bearer ${settings.deviceToken}")
            }
        }
    }

    private fun readBody(connection: HttpURLConnection, code: Int): String {
        val stream = if (code >= 400) connection.errorStream else connection.inputStream
        return stream?.bufferedReader()?.use { it.readText() }.orEmpty()
    }

    private fun summarize(body: String): String {
        val json = runCatching { JSONObject(body) }.getOrNull() ?: return "Uploaded"
        val parts = buildList {
            add(json.optString("status").ifBlank { "received" })
            val invoice = json.optString("invoice_number")
            if (invoice.isNotBlank()) add(invoice)
            val invoiceStatus = json.optString("invoice_status")
            if (invoiceStatus.isNotBlank()) add(invoiceStatus)
        }
        return parts.joinToString(" · ")
    }

    private fun detail(body: String): String {
        val json = runCatching { JSONObject(body) }.getOrNull() ?: return "no details"
        return json.optString("detail").ifBlank { "no details" }
    }

    private companion object {
        const val CONNECT_TIMEOUT_MS = 15_000
        const val READ_TIMEOUT_MS = 20_000
    }
}
