package bd.amarpay.companion

import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.net.URLEncoder

data class InvoiceSummary(
    val number: String,
    val clientName: String,
    val description: String,
    val status: String,
    val amountBdt: String,
    val dueDate: String?,
    val updatedAt: String?,
    val payUrl: String,
    val paymentExpiresAt: String? = null,
    val redirectUrl: String? = null,
)

data class SmsEventItem(
    val eventId: Long,
    val providerLabel: String,
    val senderId: String,
    val transactionId: String?,
    val amountBdt: String?,
    val balanceBdt: String?,
    val balanceBeforeBdt: String?,
    val senderNumber: String?,
    val receivedAt: String?,
    val parseStatus: String,
    val matchStatus: String,
    val matchNote: String?,
)

data class ReviewEvidence(
    val smsFound: Boolean,
    val sms: SmsEventItem?,
    val smsCount: Int,
    val amountDifferenceBdt: String?,
    val senderMatches: Boolean?,
    val balanceMismatch: Boolean = false,
    val balanceReason: String? = null,
    val currentBalanceBdt: String? = null,
    val targetBalanceBdt: String? = null,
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
    val evidence: ReviewEvidence?,
)

data class OverviewSummary(
    val collectedTodayBdt: String,
    val awaitingCount: Int,
    val unmatchedCount: Int,
)

data class Overview(
    val counts: Map<String, Int>,
    val outstandingBdt: String,
    val summary: OverviewSummary,
    val reviews: List<ReviewItem>,
    val unmatched: List<SmsEventItem>,
    val invoices: List<InvoiceSummary>,
    val hasMore: Boolean,
    val nextBeforeId: Long?,
) {
    val awaitingCount: Int
        get() = counts["awaiting_payment"] ?: 0

    val submittedCount: Int
        get() = (counts["payment_submitted"] ?: 0) + (counts["pending_review"] ?: 0)

    val paidCount: Int
        get() = counts["paid"] ?: 0
}

data class SubmissionItem(
    val submissionId: Long,
    val status: String,
    val transactionId: String,
    val senderNumber: String,
    val amountBdt: String,
    val provider: String,
    val reviewNote: String?,
    val createdAt: String?,
    val reviewedAt: String?,
)

data class ManualPaymentItem(
    val entryId: Long,
    val amountPoisha: Long,
    val description: String,
    val createdAt: String?,
)

data class InvoiceDetail(
    val number: String,
    val clientName: String,
    val clientEmail: String?,
    val clientPhone: String?,
    val description: String,
    val status: String,
    val amountBdt: String,
    val dueDate: String?,
    val createdAt: String?,
    val updatedAt: String?,
    val payUrl: String,
    val submissions: List<SubmissionItem>,
    val manualPayments: List<ManualPaymentItem>,
    val smsEvents: List<SmsEventItem>,
    val notes: String? = null,
    val paymentExpiresAt: String? = null,
    val redirectUrl: String? = null,
)

sealed interface ApiResult<out T> {
    data class Ok<T>(val value: T) : ApiResult<T>
    data class Failure(
        val message: String,
        val unauthorized: Boolean = false,
    ) : ApiResult<Nothing>
}

/**
 * Companion API client: reads the owner's dashboard, invoice details, and SMS
 * evidence, and records manual review or offline payment decisions.
 */
class CompanionApi(private val settings: AppSettings) {

    fun overview(
        status: String? = null,
        limit: Int = 50,
        beforeId: Long? = null,
        search: String? = null,
    ): ApiResult<Overview> = rawOverview(status, limit, beforeId, search).mapBody { body ->
        parseOverview(JSONObject(body))
    }

    fun rawOverview(
        status: String? = null,
        limit: Int = 50,
        beforeId: Long? = null,
        search: String? = null,
    ): ApiResult<String> {
        val params = buildList {
            if (!status.isNullOrBlank() && status != "all") {
                add("status=${encodeParam(status)}")
            }
            if (!search.isNullOrBlank()) {
                add("q=${encodeParam(search.trim())}")
            }
            add("limit=$limit")
            if (beforeId != null) {
                add("before_id=$beforeId")
            }
        }.joinToString("&")
        return fetchRaw("/api/v1/app/overview?$params", "GET")
    }

    fun rawInvoiceDetail(invoiceNumber: String): ApiResult<String> =
        fetchRaw("/api/v1/app/invoices/${encodePathSegment(invoiceNumber)}", "GET")

    fun invoiceDetail(invoiceNumber: String): ApiResult<InvoiceDetail> =
        rawInvoiceDetail(invoiceNumber).mapBody { body ->
            parseInvoiceDetail(JSONObject(body))
        }

    fun createInvoice(
        clientName: String,
        description: String,
        amount: String,
        clientPhone: String?,
        clientEmail: String?,
        dueDate: String? = null,
        redirectUrl: String? = null,
        notes: String? = null,
    ): ApiResult<InvoiceSummary> {
        val payload = JSONObject().apply {
            put("client_name", clientName.trim())
            put("description", description.trim())
            put("amount", amount.trim())
            if (!clientPhone.isNullOrBlank()) {
                put("client_phone", clientPhone.trim())
            }
            if (!clientEmail.isNullOrBlank()) {
                put("client_email", clientEmail.trim())
            }
            if (!dueDate.isNullOrBlank()) {
                put("due_date", dueDate.trim())
            }
            if (!redirectUrl.isNullOrBlank()) {
                put("redirect_url", redirectUrl.trim())
            }
            if (!notes.isNullOrBlank()) {
                put("notes", notes.trim())
            }
        }
        return request("/api/v1/app/invoices", "POST", payload = payload) { body ->
            parseInvoice(JSONObject(body))
        }
    }

    fun cancelInvoice(invoiceNumber: String): ApiResult<Unit> =
        request(
            "/api/v1/app/invoices/${encodePathSegment(invoiceNumber)}/cancel",
            "POST",
        ) { }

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

    fun recordManualPayment(
        invoiceNumber: String,
        method: String,
        reference: String?,
        note: String?,
    ): ApiResult<Unit> {
        val payload = JSONObject().apply {
            put("method", method.trim().lowercase())
            if (!reference.isNullOrBlank()) {
                put("reference", reference.trim())
            }
            if (!note.isNullOrBlank()) {
                put("note", note.trim())
            }
        }
        return request(
            "/api/v1/app/invoices/${encodePathSegment(invoiceNumber)}/manual-payment",
            "POST",
            payload = payload,
        ) { }
    }

    private fun <T> request(
        path: String,
        method: String,
        payload: JSONObject? = null,
        parse: (String) -> T,
    ): ApiResult<T> = fetchRaw(path, method, payload).mapBody(parse)

    private fun fetchRaw(
        path: String,
        method: String,
        payload: JSONObject? = null,
    ): ApiResult<String> {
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
                code in 200..299 -> ApiResult.Ok(body)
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

    private fun <T> ApiResult<String>.mapBody(parse: (String) -> T): ApiResult<T> = when (this) {
        is ApiResult.Ok -> runCatching { ApiResult.Ok(parse(value)) }
            .getOrElse { ApiResult.Failure("Unexpected server response") }
        is ApiResult.Failure -> this
    }

    private fun detail(body: String): String {
        val json = runCatching { JSONObject(body) }.getOrNull() ?: return ""
        val detail = json.optString("detail")
        return if (detail == "null") "" else detail
    }

    companion object {
        internal fun parseOverview(json: JSONObject): Overview {
            val countsJson = json.optJSONObject("counts") ?: JSONObject()
            val counts = buildMap {
                for (key in countsJson.keys()) {
                    put(key, countsJson.optInt(key))
                }
            }
            val summaryJson = json.optJSONObject("summary") ?: JSONObject()
            val summary = OverviewSummary(
                collectedTodayBdt = summaryJson.text("collected_today_bdt") ?: "0.00",
                awaitingCount = summaryJson.optInt("awaiting_count", 0),
                unmatchedCount = summaryJson.optInt("unmatched_count", 0),
            )
            val nextId = if (json.isNull("next_before_id")) null else json.optLong("next_before_id")
            return Overview(
                counts = counts,
                outstandingBdt = json.text("outstanding_bdt").orEmpty(),
                summary = summary,
                reviews = json.optJSONArray("reviews").mapObjects(::parseReview),
                unmatched = json.optJSONArray("unmatched").mapObjects(::parseEvent),
                invoices = json.optJSONArray("invoices").mapObjects(::parseInvoice),
                hasMore = json.optBoolean("has_more", false),
                nextBeforeId = nextId?.takeIf { it > 0L },
            )
        }

        internal fun parseInvoiceDetail(json: JSONObject): InvoiceDetail {
            val inv = json.optJSONObject("invoice") ?: JSONObject()
            return InvoiceDetail(
                number = inv.text("invoice_number").orEmpty(),
                clientName = inv.text("client_name").orEmpty(),
                clientEmail = inv.text("client_email"),
                clientPhone = inv.text("client_phone"),
                description = inv.text("description").orEmpty(),
                status = inv.text("status").orEmpty(),
                amountBdt = inv.text("amount_bdt").orEmpty(),
                dueDate = inv.text("due_date"),
                createdAt = inv.text("created_at"),
                updatedAt = inv.text("updated_at"),
                payUrl = inv.text("pay_url").orEmpty(),
                submissions = inv.optJSONArray("submissions").mapObjects(::parseSubmission),
                manualPayments = inv.optJSONArray("manual_payments").mapObjects(::parseManualPayment),
                smsEvents = json.optJSONArray("sms_events").mapObjects(::parseEvent),
                notes = inv.text("notes"),
                paymentExpiresAt = inv.text("payment_expires_at"),
                redirectUrl = inv.text("redirect_url"),
            )
        }

        private fun parseReview(item: JSONObject): ReviewItem {
            val evJson = item.optJSONObject("evidence")
            val evidence = evJson?.let {
                val senderMatches = if (it.isNull("sender_matches")) {
                    null
                } else {
                    it.optBoolean("sender_matches")
                }
                ReviewEvidence(
                    smsFound = it.optBoolean("sms_found", false),
                    sms = it.optJSONObject("sms")?.let(::parseEvent),
                    smsCount = it.optInt("sms_count", 0),
                    amountDifferenceBdt = it.text("amount_difference_bdt"),
                    senderMatches = senderMatches,
                    balanceMismatch = it.optBoolean("balance_mismatch", false),
                    balanceReason = it.text("balance_reason"),
                    currentBalanceBdt = it.text("current_balance_bdt"),
                    targetBalanceBdt = it.text("target_balance_bdt"),
                )
            }
            return ReviewItem(
                submissionId = item.optLong("submission_id"),
                invoiceNumber = item.text("invoice_number").orEmpty(),
                clientName = item.text("client_name").orEmpty(),
                amountBdt = item.text("amount_bdt").orEmpty(),
                providerLabel = item.text("provider_label").orEmpty(),
                senderNumber = item.text("sender_number").orEmpty(),
                transactionId = item.text("transaction_id").orEmpty(),
                note = item.text("review_note"),
                submittedAt = item.text("submitted_at"),
                evidence = evidence,
            )
        }

        private fun parseEvent(item: JSONObject) = SmsEventItem(
            eventId = item.optLong("event_id"),
            providerLabel = item.text("provider_label").orEmpty(),
            senderId = item.text("sender_id").orEmpty(),
            transactionId = item.text("transaction_id"),
            amountBdt = item.text("amount_bdt"),
            balanceBdt = item.text("balance_bdt"),
            balanceBeforeBdt = item.text("balance_before_bdt"),
            senderNumber = item.text("sender_number"),
            receivedAt = item.text("received_at"),
            parseStatus = item.text("parse_status").orEmpty(),
            matchStatus = item.text("match_status").orEmpty(),
            matchNote = item.text("match_note"),
        )

        private fun parseSubmission(item: JSONObject) = SubmissionItem(
            submissionId = item.optLong("submission_id"),
            status = item.text("status").orEmpty(),
            transactionId = item.text("transaction_id").orEmpty(),
            senderNumber = item.text("sender_number").orEmpty(),
            amountBdt = item.text("amount_bdt").orEmpty(),
            provider = item.text("provider").orEmpty(),
            reviewNote = item.text("review_note"),
            createdAt = item.text("created_at"),
            reviewedAt = item.text("reviewed_at"),
        )

        private fun parseManualPayment(item: JSONObject) = ManualPaymentItem(
            entryId = item.optLong("entry_id"),
            amountPoisha = item.optLong("amount_poisha"),
            description = item.text("description").orEmpty(),
            createdAt = item.text("created_at"),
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
            paymentExpiresAt = item.text("payment_expires_at"),
            redirectUrl = item.text("redirect_url"),
        )

        private fun encodeParam(value: String): String =
            URLEncoder.encode(value, "UTF-8")

        private fun encodePathSegment(value: String): String =
            URLEncoder.encode(value, "UTF-8").replace("+", "%20")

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
    }
}
