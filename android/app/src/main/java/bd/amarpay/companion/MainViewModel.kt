package bd.amarpay.companion

import android.Manifest
import android.app.Application
import android.content.pm.PackageManager
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.content.ContextCompat
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

data class ManualPaymentPrefill(
    val method: String = "wallet",
    val reference: String = "",
    val note: String = "",
)

internal object InvoiceFilter {
    private val OPEN_STATUSES = setOf(
        "draft",
        "sent",
        "awaiting_payment",
        "payment_submitted",
        "pending_review",
        "overdue",
    )

    fun matches(invoice: InvoiceSummary, query: String): Boolean {
        val cleaned = query.trim().lowercase()
        if (cleaned.isEmpty()) return true
        return invoice.number.lowercase().contains(cleaned) ||
            invoice.clientName.lowercase().contains(cleaned) ||
            invoice.description.lowercase().contains(cleaned)
    }

    fun openInvoices(invoices: List<InvoiceSummary>): List<InvoiceSummary> =
        invoices.filter { it.status in OPEN_STATUSES }
}

class MainViewModel(application: Application) : AndroidViewModel(application) {
    private val store = SettingsStore(application)
    private var fieldsLoaded = false

    var serverUrl by mutableStateOf("")
        private set
    var deviceToken by mutableStateOf("")
        private set
    var allowlist by mutableStateOf(AppSettings.DEFAULT_ALLOWLIST)
        private set
    var autoUpload by mutableStateOf(true)
        private set

    var isConfigured by mutableStateOf(false)
        private set
    var pendingCount by mutableIntStateOf(0)
        private set
    var lastResult by mutableStateOf<String?>(null)
        private set
    var lastUploadAt by mutableLongStateOf(0L)
        private set
    var busy by mutableStateOf(false)
        private set
    var notice by mutableStateOf<String?>(null)
        private set

    var invoiceFilter by mutableStateOf("all")
        private set
    var searchQuery by mutableStateOf("")
        private set
    var overview by mutableStateOf<Overview?>(null)
        private set
    var overviewError by mutableStateOf<String?>(null)
        private set
    var unauthorized by mutableStateOf(false)
        private set
    var loadingOverview by mutableStateOf(false)
        private set
    var loadingMore by mutableStateOf(false)
        private set
    var decidingId by mutableStateOf<Long?>(null)
        private set
    var creatingInvoice by mutableStateOf(false)
        private set
    var lastLoadedAt by mutableLongStateOf(0L)
        private set

    var selectedInvoiceNumber by mutableStateOf<String?>(null)
        private set
    var invoiceDetail by mutableStateOf<InvoiceDetail?>(null)
        private set
    var loadingDetail by mutableStateOf(false)
        private set
    var detailError by mutableStateOf<String?>(null)
        private set
    var recordingManualPayment by mutableStateOf(false)
        private set
    var manualPrefill by mutableStateOf<ManualPaymentPrefill?>(null)
        private set

    init {
        isConfigured = store.load().isConfigured
        refresh()
    }

    fun refresh() {
        val app = getApplication<Application>()
        viewModelScope.launch {
            val settings = store.load()
            val pending = withContext(Dispatchers.IO) { SmsQueue(app).size() }
            if (!fieldsLoaded) {
                serverUrl = settings.serverUrl
                deviceToken = settings.deviceToken
                allowlist = settings.allowlist
                autoUpload = settings.autoUpload
                fieldsLoaded = true
            }
            isConfigured = settings.isConfigured
            pendingCount = pending
            lastResult = store.lastResult
            lastUploadAt = store.lastUploadAt
        }
        loadOverview(showSpinner = overview == null)
    }

    /**
     * Lightweight refresh used while the settings screen is visible so a
     * background upload is reflected without reopening the app.
     */
    fun refreshStatus() {
        if (busy) return
        val app = getApplication<Application>()
        viewModelScope.launch {
            pendingCount = withContext(Dispatchers.IO) { SmsQueue(app).size() }
            lastResult = store.lastResult
            lastUploadAt = store.lastUploadAt
        }
    }

    fun setFilter(status: String) {
        if (invoiceFilter == status) return
        invoiceFilter = status
        loadOverview(showSpinner = true)
    }

    fun updateSearchQuery(query: String) {
        searchQuery = query
    }

    fun loadOverview(showSpinner: Boolean = false) {
        val settings = store.load()
        isConfigured = settings.isConfigured
        if (!settings.isConfigured) {
            overview = null
            overviewError = null
            return
        }
        if (loadingOverview) return

        val requestedFilter = invoiceFilter
        viewModelScope.launch {
            loadingOverview = showSpinner || overview == null
            val result = withContext(Dispatchers.IO) {
                CompanionApi(settings).overview(status = requestedFilter)
            }
            loadingOverview = false
            when (result) {
                is ApiResult.Ok -> {
                    overview = result.value
                    overviewError = null
                    unauthorized = false
                    lastLoadedAt = System.currentTimeMillis()
                }
                is ApiResult.Failure -> {
                    overviewError = result.message
                    unauthorized = result.unauthorized
                }
            }
        }
    }

    fun loadMoreInvoices() {
        val current = overview ?: return
        val nextId = current.nextBeforeId ?: return
        if (!current.hasMore || loadingMore) return

        val settings = store.load()
        if (!settings.isConfigured) return

        val requestedFilter = invoiceFilter
        viewModelScope.launch {
            loadingMore = true
            val result = withContext(Dispatchers.IO) {
                CompanionApi(settings).overview(status = requestedFilter, beforeId = nextId)
            }
            loadingMore = false
            when (result) {
                is ApiResult.Ok -> {
                    val existing = current.invoices.map { it.number }.toSet()
                    val combined = current.invoices + result.value.invoices.filterNot {
                        it.number in existing
                    }
                    overview = result.value.copy(invoices = combined)
                    overviewError = null
                    unauthorized = false
                }
                is ApiResult.Failure -> {
                    notice = result.message
                    unauthorized = result.unauthorized
                }
            }
        }
    }

    fun openInvoice(invoiceNumber: String, prefill: ManualPaymentPrefill? = null) {
        val settings = store.load()
        if (!settings.isConfigured) return

        if (selectedInvoiceNumber != invoiceNumber) {
            invoiceDetail = null
        }
        selectedInvoiceNumber = invoiceNumber
        manualPrefill = prefill
        detailError = null
        loadingDetail = true

        viewModelScope.launch {
            val result = withContext(Dispatchers.IO) {
                CompanionApi(settings).invoiceDetail(invoiceNumber)
            }
            loadingDetail = false
            when (result) {
                is ApiResult.Ok -> {
                    invoiceDetail = result.value
                    detailError = null
                    unauthorized = false
                }
                is ApiResult.Failure -> {
                    detailError = result.message
                    unauthorized = result.unauthorized
                }
            }
        }
    }

    fun consumeManualPrefill() {
        manualPrefill = null
    }

    fun closeInvoice() {
        selectedInvoiceNumber = null
        invoiceDetail = null
        detailError = null
        manualPrefill = null
    }

    fun createInvoice(
        clientName: String,
        description: String,
        amount: String,
        clientPhone: String?,
        clientEmail: String?,
        onCreated: (InvoiceSummary) -> Unit = {},
    ) {
        if (creatingInvoice) return
        val settings = store.load()
        if (!settings.isConfigured) {
            notice = invalidServerMessage()
            return
        }
        val app = getApplication<Application>()
        if (clientName.isBlank() || description.isBlank() || amount.isBlank()) {
            notice = app.getString(R.string.notice_invoice_fields_required)
            return
        }

        viewModelScope.launch {
            creatingInvoice = true
            val result = withContext(Dispatchers.IO) {
                CompanionApi(settings).createInvoice(
                    clientName = clientName,
                    description = description,
                    amount = amount,
                    clientPhone = clientPhone,
                    clientEmail = clientEmail,
                )
            }
            creatingInvoice = false
            when (result) {
                is ApiResult.Ok -> {
                    notice = app.getString(R.string.notice_invoice_created, result.value.number)
                    loadOverview()
                    onCreated(result.value)
                }
                is ApiResult.Failure -> {
                    notice = result.message
                    unauthorized = result.unauthorized
                }
            }
        }
    }

    fun recordManualPayment(
        invoiceNumber: String,
        method: String,
        reference: String?,
        note: String?,
    ) {
        if (recordingManualPayment) return
        val settings = store.load()
        if (!settings.isConfigured) {
            notice = invalidServerMessage()
            return
        }

        viewModelScope.launch {
            recordingManualPayment = true
            val result = withContext(Dispatchers.IO) {
                CompanionApi(settings).recordManualPayment(invoiceNumber, method, reference, note)
            }
            recordingManualPayment = false
            val context = getApplication<Application>()
            when (result) {
                is ApiResult.Ok -> {
                    notice = context.getString(R.string.notice_manual_recorded, invoiceNumber)
                    openInvoice(invoiceNumber)
                    loadOverview()
                }
                is ApiResult.Failure -> {
                    notice = result.message
                    unauthorized = result.unauthorized
                }
            }
        }
    }

    fun decide(item: ReviewItem, approve: Boolean, note: String? = null) {
        if (decidingId != null) return
        val settings = store.load()
        if (!settings.isConfigured) {
            notice = invalidServerMessage()
            return
        }

        viewModelScope.launch {
            decidingId = item.submissionId
            val result = withContext(Dispatchers.IO) {
                CompanionApi(settings).decide(item.submissionId, approve, note)
            }
            decidingId = null
            val context = getApplication<Application>()
            when (result) {
                is ApiResult.Ok -> {
                    notice = context.getString(
                        if (approve) R.string.notice_approved else R.string.notice_rejected,
                        item.invoiceNumber,
                    )
                    loadOverview()
                }
                is ApiResult.Failure -> {
                    notice = result.message
                    unauthorized = result.unauthorized
                }
            }
        }
    }

    fun applyPairing(config: PairingConfig) {
        serverUrl = config.serverUrl
        deviceToken = config.deviceToken
        fieldsLoaded = true
        val settings = currentSettings()
        store.save(settings)
        isConfigured = settings.isConfigured
        unauthorized = false
        notice = if (settings.isConfigured) {
            getApplication<Application>().getString(R.string.notice_pairing_applied)
        } else {
            invalidServerMessage()
        }
        if (settings.isConfigured && settings.autoUpload) {
            UploadScheduler.enqueue(getApplication())
        }
        loadOverview(showSpinner = true)
    }

    fun applyPairingText(raw: String?): Boolean {
        val parsed = PairingLink.parse(raw)
        if (parsed == null) {
            notice = getApplication<Application>().getString(R.string.notice_pairing_invalid)
            return false
        }
        applyPairing(parsed)
        return true
    }

    fun showNotice(message: String) {
        notice = message
    }

    fun updateServerUrl(value: String) {
        serverUrl = value
    }

    fun updateDeviceToken(value: String) {
        deviceToken = value
    }

    fun updateAllowlist(value: String) {
        allowlist = value
    }

    fun updateAutoUpload(value: Boolean) {
        autoUpload = value
        save(showNotice = false)
    }

    fun save(showNotice: Boolean = true) {
        val settings = currentSettings()
        store.save(settings)
        isConfigured = settings.isConfigured
        if (showNotice) {
            notice = if (settings.isConfigured) {
                getApplication<Application>().getString(R.string.notice_saved)
            } else {
                invalidServerMessage()
            }
        }
        if (settings.isConfigured && settings.autoUpload) {
            UploadScheduler.enqueue(getApplication())
        }
        loadOverview(showSpinner = true)
    }

    fun testConnection() {
        val settings = currentSettings()
        if (!settings.isConfigured) {
            notice = invalidServerMessage()
            return
        }
        viewModelScope.launch {
            busy = true
            val result = withContext(Dispatchers.IO) { SmsApi(settings).checkHealth() }
            busy = false
            val context = getApplication<Application>()
            notice = result.fold(
                onSuccess = { context.getString(R.string.notice_server_ok) },
                onFailure = { context.getString(R.string.notice_server_unreachable) },
            )
        }
    }

    fun uploadNow() {
        val settings = currentSettings()
        if (!settings.isConfigured) {
            notice = invalidServerMessage()
            return
        }
        store.save(settings)
        isConfigured = true
        UploadScheduler.enqueue(getApplication(), force = true)
        notice = getApplication<Application>().getString(R.string.notice_upload_started)
    }

    fun scanInbox() {
        val app = getApplication<Application>()
        val readGranted = ContextCompat.checkSelfPermission(
            app,
            Manifest.permission.READ_SMS,
        ) == PackageManager.PERMISSION_GRANTED
        if (!readGranted) {
            notice = app.getString(R.string.notice_read_sms_needed)
            return
        }
        viewModelScope.launch {
            busy = true
            val result = withContext(Dispatchers.IO) { InboxScanner.scan(app) }
            pendingCount = withContext(Dispatchers.IO) { SmsQueue(app).size() }
            busy = false
            notice = app.resources.getQuantityString(
                R.plurals.notice_scan_done,
                result.queued,
                result.queued,
            )
        }
    }

    fun consumeNotice() {
        notice = null
    }

    private fun invalidServerMessage(): String = getApplication<Application>().getString(
        if (BuildConfig.DEBUG) R.string.notice_invalid_server else R.string.notice_invalid_server_https,
    )

    private fun currentSettings() = AppSettings(
        serverUrl = serverUrl,
        deviceToken = deviceToken,
        allowlist = allowlist,
        autoUpload = autoUpload,
    )
}
