package bd.amarpay.companion

import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection

data class InvoiceSummary(
    val number: String,
    val clientName: String,
    val description: String,
    val status: String,
    val amountBdt: String,
    val dueDate: String?,
    val updatedAt: String?,
    val payUrl: String,
)

data class ReviewItem(
    val submissionId: Long,
    val invoiceNumber: String,
    val clientName: String,
    val amountBdt: String,
    val providerLabel: String,
    val senderNumber: String,
    val transactionId: String,
    val note: String?,
    val submittedAt: String?,
)

data class Overview(
    val counts: Map<String, Int>,
    val outstandingBdt: String,
    val reviews: List<ReviewItem>,
    val invoices: List<InvoiceSummary>,
) {
    val awaitingCount: Int
        get() = counts["awaiting_payment"] ?: 0

    val submittedCount: Int
        get() = (counts["payment_submitted"] ?: 0) + (counts["pending_review"] ?: 0)

    val paidCount: Int
        get() = counts["paid"] ?: 0
}

sealed interface ApiResult<out T> {
    data class Ok<T>(val value: T) : ApiResult<T>
    data class Failure(
        val message: String,
        val unauthorized: Boolean = false,
    ) : ApiResult<Nothing>
}

/**
 * Read side of the companion app: the owner's invoices and the payments that
 * are waiting for a decision. The device token authorises every call, so a
 * revoked phone loses access on its next request.
 */
class CompanionApi(private val settings: AppSettings) {

    fun overview(): ApiResult<Overview> = request("/api/v1/app/overview", "GET") { body ->
        parseOverview(JSONObject(body))
    }

    fun decide(submissionId: Long, approve: Boolean, note: String?): ApiResult<Unit> {
        val action = if (approve) "approve" else "reject"
        val payload = JSONObject()
        if (!note.isNullOrBlank()) {
            payload.put("note", note.trim())
        }
        return request(
            "/api/v1/app/reviews/$submissionId/$action",
            "POST",
            payload = payload,
        ) { }
    }

    private fun <T> request(
        path: String,
        method: String,
        payload: JSONObject? = null,
        parse: (String) -> T,
    ): ApiResult<T> {
        val connection = openRequest(settings, path, method)
        return try {
            if (payload != null) {
                connection.doOutput = true
                connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                connection.outputStream.use { stream ->
                    stream.write(payload.toString().toByteArray(Charsets.UTF_8))
                }
            }
            val code = connection.responseCode
            val body = connection.readBodyText()
            when {
                code in 200..299 -> ApiResult.Ok(parse(body))
                code == 401 || code == 403 -> ApiResult.Failure(
                    detail(body).ifBlank { "This phone is not authorised any more." },
                    unauthorized = true,
                )
                else -> ApiResult.Failure(detail(body).ifBlank { "Server returned HTTP $code" })
            }
        } catch (error: IOException) {
            ApiResult.Failure(error.message ?: "Network error")
        } catch (error: Exception) {
            ApiResult.Failure("Unexpected server response")
        } finally {
            connection.disconnect()
        }
    }

    private fun parseOverview(json: JSONObject): Overview {
        val countsJson = json.optJSONObject("counts") ?: JSONObject()
        val counts = buildMap {
            for (key in countsJson.keys()) {
                put(key, countsJson.optInt(key))
            }
        }
        return Overview(
            counts = counts,
            outstandingBdt = json.text("outstanding_bdt").orEmpty(),
            reviews = json.optJSONArray("reviews").mapObjects(::parseReview),
            invoices = json.optJSONArray("invoices").mapObjects(::parseInvoice),
        )
    }

    private fun parseReview(item: JSONObject) = ReviewItem(
        submissionId = item.optLong("submission_id"),
        invoiceNumber = item.text("invoice_number").orEmpty(),
        clientName = item.text("client_name").orEmpty(),
        amountBdt = item.text("amount_bdt").orEmpty(),
        providerLabel = item.text("provider_label").orEmpty(),
        senderNumber = item.text("sender_number").orEmpty(),
        transactionId = item.text("transaction_id").orEmpty(),
        note = item.text("review_note"),
        submittedAt = item.text("submitted_at"),
    )

    private fun parseInvoice(item: JSONObject) = InvoiceSummary(
        number = item.text("invoice_number").orEmpty(),
        clientName = item.text("client_name").orEmpty(),
        description = item.text("description").orEmpty(),
        status = item.text("status").orEmpty(),
        amountBdt = item.text("amount_bdt").orEmpty(),
        dueDate = item.text("due_date"),
        updatedAt = item.text("updated_at"),
        payUrl = item.text("pay_url").orEmpty(),
    )

    private fun JSONObject.text(key: String): String? {
        if (isNull(key)) return null
        val value = optString(key)
        return value.ifBlank { null }
    }

    private fun <T> JSONArray?.mapObjects(transform: (JSONObject) -> T): List<T> {
        if (this == null) return emptyList()
        return buildList {
            for (index in 0 until length()) {
                optJSONObject(index)?.let { add(transform(it)) }
            }
        }
    }

    private fun detail(body: String): String {
        val json = runCatching { JSONObject(body) }.getOrNull() ?: return ""
        val detail = json.optString("detail")
        return if (detail == "null") "" else detail
    }
}
