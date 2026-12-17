package bd.amarpay.companion

import android.Manifest
import android.app.Application
import android.content.Context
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
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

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
    private val cache = OfflineCache(application)
    private var fieldsLoaded = false
    private var searchJob: Job? = null
    private var overviewRequest = 0
    private var detailRequest = 0

    var serverUrl by mutableStateOf("")
        private set
    var deviceToken by mutableStateOf("")
        private set
    var allowlist by mutableStateOf(AppSettings.DEFAULT_ALLOWLIST)
        private set
    var autoUpload by mutableStateOf(true)
        private set
    var requireConfirmation by mutableStateOf(true)
        private set
    var allowMetered by mutableStateOf(false)
        private set

    var isConfigured by mutableStateOf(false)
        private set
    var pendingCount by mutableIntStateOf(0)
        private set
    var queueOldestAt by mutableLongStateOf(0L)
        private set
    var queueError by mutableStateOf<String?>(null)
        private set
    var queueWarning by mutableStateOf<String?>(null)
        private set
    var lastResult by mutableStateOf<String?>(null)
        private set
    var lastUploadAt by mutableLongStateOf(0L)
        private set
    var busy by mutableStateOf(false)
        private set
    var notice by mutableStateOf<String?>(null)
        private set

    var pendingPairing by mutableStateOf<PairingConfig?>(null)
        private set
    var confirmingPairing by mutableStateOf(false)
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
    var showingCachedOverview by mutableStateOf(false)
        private set

    var selectedInvoiceNumber by mutableStateOf<String?>(null)
        private set
    var invoiceDetail by mutableStateOf<InvoiceDetail?>(null)
        private set
    var loadingDetail by mutableStateOf(false)
        private set
    var detailError by mutableStateOf<String?>(null)
        private set
    var detailLoadedAt by mutableLongStateOf(0L)
        private set
    var showingCachedDetail by mutableStateOf(false)
        private set
    var recordingManualPayment by mutableStateOf(false)
        private set
    var cancelingInvoice by mutableStateOf(false)
        private set
    var manualPrefill by mutableStateOf<ManualPaymentPrefill?>(null)
        private set

    init {
        isConfigured = store.load().isConfigured
        refresh()
    }

    private fun localizedApp(): Context = AppLocale.wrap(getApplication())

    private fun queueStats(app: Application): QueueStats = SmsQueue(app).stats()

    fun refresh() {
        val app = getApplication<Application>()
        viewModelScope.launch {
            val settings = store.load()
            val stats = withContext(Dispatchers.IO) { queueStats(app) }
            if (!fieldsLoaded) {
                serverUrl = settings.serverUrl
                deviceToken = settings.deviceToken
                allowlist = settings.allowlist
                autoUpload = settings.autoUpload
                requireConfirmation = settings.requireConfirmation
                allowMetered = settings.allowMetered
                fieldsLoaded = true
            }
            isConfigured = settings.isConfigured
            applyQueueStats(stats)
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
            applyQueueStats(withContext(Dispatchers.IO) { queueStats(app) })
            lastResult = store.lastResult
            lastUploadAt = store.lastUploadAt
        }
        if (isConfigured && selectedInvoiceNumber != null) {
            refreshDetailSilently()
        }
    }

    private fun applyQueueStats(stats: QueueStats) {
        pendingCount = stats.count
        queueOldestAt = stats.oldestReceivedAtMillis ?: 0L
        queueError = stats.lastError
        queueWarning = stats.evictionWarning
    }

    fun setFilter(status: String) {
        if (invoiceFilter == status) return
        invoiceFilter = status
        loadOverview(showSpinner = true)
    }

    fun updateSearchQuery(query: String) {
        searchQuery = query
        searchJob?.cancel()
        searchJob = viewModelScope.launch {
            delay(350)
            loadOverview(showSpinner = overview != null)
        }
    }

    fun loadOverview(showSpinner: Boolean = false) {
        val settings = store.load()
        isConfigured = settings.isConfigured
        if (!settings.isConfigured) {
            overview = null
            overviewError = null
            return
        }
        val requestedFilter = invoiceFilter
        val requestedSearch = searchQuery.trim()
        val requestId = ++overviewRequest
        viewModelScope.launch {
            loadingOverview = showSpinner || overview == null
            val result = withContext(Dispatchers.IO) {
                CompanionApi(settings).rawOverview(
                    status = requestedFilter,
                    search = requestedSearch.ifBlank { null },
                )
            }
            if (requestId != overviewRequest) return@launch
            loadingOverview = false
            when (result) {
                is ApiResult.Ok -> {
                    val parsed = runCatching {
                        CompanionApi.parseOverview(JSONObject(result.value))
                    }.getOrNull()
                    if (parsed == null) {
                        overviewError = localizedApp().getString(R.string.notice_unexpected_response)
                        return@launch
                    }
                    overview = parsed
                    overviewError = null
                    unauthorized = false
                    showingCachedOverview = false
                    lastLoadedAt = System.currentTimeMillis()
                    cache.saveOverview(
                        settings.normalizedServerUrl,
                        requestedFilter,
                        requestedSearch,
                        result.value,
                    )
                }
                is ApiResult.Failure -> {
                    unauthorized = result.unauthorized
                    val cached = cache.loadOverview(
                        settings.normalizedServerUrl,
                        requestedFilter,
                        requestedSearch,
                    )
                    if (cached != null) {
                        overview = cached.overview
                        lastLoadedAt = cached.savedAt
                        showingCachedOverview = true
                    }
                    overviewError = result.message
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
        val requestedSearch = searchQuery.trim()
        viewModelScope.launch {
            loadingMore = true
            val result = withContext(Dispatchers.IO) {
                CompanionApi(settings).overview(
                    status = requestedFilter,
                    beforeId = nextId,
                    search = requestedSearch.ifBlank { null },
                )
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
        loadingDetail = invoiceDetail == null
        val requestId = ++detailRequest

        viewModelScope.launch {
            val result = withContext(Dispatchers.IO) {
                CompanionApi(settings).rawInvoiceDetail(invoiceNumber)
            }
            if (requestId != detailRequest) return@launch
            loadingDetail = false
            when (result) {
                is ApiResult.Ok -> {
                    val parsed = runCatching {
                        CompanionApi.parseInvoiceDetail(JSONObject(result.value))
                    }.getOrNull()
                    if (parsed == null) {
                        detailError = localizedApp().getString(R.string.notice_unexpected_response)
                        return@launch
                    }
                    invoiceDetail = parsed
                    detailError = null
                    unauthorized = false
                    showingCachedDetail = false
                    detailLoadedAt = System.currentTimeMillis()
                    cache.saveDetail(settings.normalizedServerUrl, invoiceNumber, result.value)
                }
                is ApiResult.Failure -> {
                    unauthorized = result.unauthorized
                    val cached = cache.loadDetail(settings.normalizedServerUrl, invoiceNumber)
                    if (cached != null) {
                        invoiceDetail = cached.detail
                        detailLoadedAt = cached.savedAt
                        showingCachedDetail = true
                    }
                    detailError = result.message
                }
            }
        }
    }

    private fun refreshDetailSilently() {
        val invoiceNumber = selectedInvoiceNumber ?: return
        val settings = store.load()
        if (!settings.isConfigured) return
        viewModelScope.launch {
            val result = withContext(Dispatchers.IO) {
                CompanionApi(settings).rawInvoiceDetail(invoiceNumber)
            }
            if (result is ApiResult.Ok) {
                val parsed = runCatching {
                    CompanionApi.parseInvoiceDetail(JSONObject(result.value))
                }.getOrNull() ?: return@launch
                if (selectedInvoiceNumber == invoiceNumber) {
                    invoiceDetail = parsed
                    detailError = null
                    unauthorized = false
                    showingCachedDetail = false
                    detailLoadedAt = System.currentTimeMillis()
                    cache.saveDetail(settings.normalizedServerUrl, invoiceNumber, result.value)
                }
            }
        }
    }

    fun consumeManualPrefill() {
        manualPrefill = null
    }

    fun closeInvoice() {
        detailRequest++
        selectedInvoiceNumber = null
        invoiceDetail = null
        detailError = null
        showingCachedDetail = false
        manualPrefill = null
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
        onCreated: (InvoiceSummary) -> Unit = {},
    ) {
        if (creatingInvoice) return
        val settings = store.load()
        val context = localizedApp()
        if (!settings.isConfigured) {
            notice = invalidServerMessage()
            return
        }
        if (clientName.isBlank() || description.isBlank() || amount.isBlank()) {
            notice = context.getString(R.string.notice_invoice_fields_required)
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
                    dueDate = dueDate,
                    redirectUrl = redirectUrl,
                    notes = notes,
                )
            }
            creatingInvoice = false
            when (result) {
                is ApiResult.Ok -> {
                    notice = context.getString(R.string.notice_invoice_created, result.value.number)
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

    fun cancelInvoice(invoiceNumber: String) {
        if (cancelingInvoice) return
        val settings = store.load()
        if (!settings.isConfigured) {
            notice = invalidServerMessage()
            return
        }
        viewModelScope.launch {
            cancelingInvoice = true
            val result = withContext(Dispatchers.IO) {
                CompanionApi(settings).cancelInvoice(invoiceNumber)
            }
            cancelingInvoice = false
            when (result) {
                is ApiResult.Ok -> {
                    notice = localizedApp().getString(R.string.notice_invoice_cancelled, invoiceNumber)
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
            val context = localizedApp()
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
            val context = localizedApp()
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

    fun requestPairing(config: PairingConfig) {
        if (!AppSettings.isValidServerUrl(
                config.serverUrl,
                allowCleartext = BuildConfig.DEBUG,
                allowedHost = BuildConfig.ALLOWED_SERVER_HOST,
            )
        ) {
            notice = invalidServerMessage()
            return
        }
        pendingPairing = config.copy(serverUrl = config.serverUrl.trim().trimEnd('/'))
    }

    fun cancelPendingPairing() {
        if (!confirmingPairing) pendingPairing = null
    }

    fun confirmPendingPairing() {
        val config = pendingPairing ?: return
        if (confirmingPairing) return
        val context = localizedApp()
        if (!AppSettings.isValidServerUrl(
                config.serverUrl,
                allowCleartext = BuildConfig.DEBUG,
                allowedHost = BuildConfig.ALLOWED_SERVER_HOST,
            )
        ) {
            pendingPairing = null
            notice = invalidServerMessage()
            return
        }
        val code = config.pairingCode
        if (code.isNullOrBlank()) {
            pendingPairing = null
            applyPairing(config.serverUrl, config.deviceToken)
            return
        }
        viewModelScope.launch {
            confirmingPairing = true
            val result = withContext(Dispatchers.IO) {
                PairingApi.exchange(getApplication(), config.serverUrl, code)
            }
            confirmingPairing = false
            when (result) {
                is ApiResult.Ok -> {
                    pendingPairing = null
                    applyPairing(config.serverUrl, result.value)
                }
                is ApiResult.Failure -> {
                    pendingPairing = null
                    notice = result.message.ifBlank { context.getString(R.string.notice_pairing_failed) }
                }
            }
        }
    }

    private fun applyPairing(server: String, token: String) {
        val previous = store.load()
        val normalizedServer = server.trim().trimEnd('/')
        val serverChanged = previous.normalizedServerUrl.isNotEmpty() &&
            previous.normalizedServerUrl != normalizedServer
        val app = getApplication<Application>()
        if (serverChanged) {
            SmsQueue(app).clear()
            cache.clear()
            UploadScheduler.cancelAll(app)
        }
        serverUrl = normalizedServer
        deviceToken = token.trim()
        fieldsLoaded = true
        val settings = currentSettings()
        store.save(settings)
        isConfigured = settings.isConfigured
        unauthorized = false
        val context = localizedApp()
        notice = when {
            !settings.isConfigured -> invalidServerMessage()
            serverChanged && previous.deviceToken.isNotBlank() ->
                context.getString(R.string.notice_pairing_applied_queue_cleared)
            else -> context.getString(R.string.notice_pairing_applied)
        }
        if (settings.isConfigured) {
            UploadScheduler.ensureWatchdog(app)
            if (settings.autoUpload) {
                UploadScheduler.enqueue(app, allowMetered = settings.allowMetered)
            }
        }
        refreshStatus()
        loadOverview(showSpinner = true)
    }

    fun applyPairingText(raw: String?): Boolean {
        val parsed = PairingLink.parse(raw)
        if (parsed == null) {
            notice = localizedApp().getString(R.string.notice_pairing_invalid)
            return false
        }
        requestPairing(parsed)
        return true
    }

    fun disconnect() {
        val app = getApplication<Application>()
        viewModelScope.launch {
            withContext(Dispatchers.IO) {
                UploadScheduler.cancelAll(app)
                SmsQueue(app).clear()
                Notifier(app).clearAll()
                cache.clear()
            }
            store.clearConnection()
            serverUrl = ""
            deviceToken = ""
            fieldsLoaded = true
            isConfigured = false
            overview = null
            overviewError = null
            invoiceDetail = null
            selectedInvoiceNumber = null
            detailError = null
            pendingPairing = null
            unauthorized = false
            showingCachedOverview = false
            showingCachedDetail = false
            applyQueueStats(QueueStats(0, null, null, null))
            lastUploadAt = 0
            lastResult = null
            notice = localizedApp().getString(R.string.notice_disconnected)
        }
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

    fun updateRequireConfirmation(value: Boolean) {
        requireConfirmation = value
        save(showNotice = false)
    }

    fun save(showNotice: Boolean = true) {
        val previous = store.load()
        val settings = currentSettings()
        val app = getApplication<Application>()
        val serverChanged = previous.normalizedServerUrl.isNotEmpty() &&
            previous.normalizedServerUrl != settings.normalizedServerUrl
        if (serverChanged) {
            SmsQueue(app).clear()
            cache.clear()
            UploadScheduler.cancelAll(app)
        }
        store.save(settings)
        isConfigured = settings.isConfigured
        if (showNotice) {
            val context = localizedApp()
            notice = when {
                !settings.isConfigured -> invalidServerMessage()
                serverChanged -> context.getString(R.string.notice_saved_queue_cleared)
                else -> context.getString(R.string.notice_saved)
            }
        }
        if (settings.isConfigured) {
            UploadScheduler.ensureWatchdog(app)
            if (settings.autoUpload) {
                UploadScheduler.enqueue(app, allowMetered = settings.allowMetered)
            }
        }
        refreshStatus()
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
            val context = localizedApp()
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
        UploadScheduler.enqueue(getApplication(), force = true, allowMetered = settings.allowMetered)
        notice = localizedApp().getString(R.string.notice_upload_started)
    }

    fun scanInbox() {
        val app = getApplication<Application>()
        val context = localizedApp()
        val readGranted = ContextCompat.checkSelfPermission(
            app,
            Manifest.permission.READ_SMS,
        ) == PackageManager.PERMISSION_GRANTED
        if (!readGranted) {
            notice = context.getString(R.string.notice_read_sms_needed)
            return
        }
        viewModelScope.launch {
            busy = true
            val result = withContext(Dispatchers.IO) { InboxScanner.scan(app) }
            applyQueueStats(withContext(Dispatchers.IO) { queueStats(app) })
            busy = false
            notice = context.resources.getQuantityString(
                R.plurals.notice_scan_done,
                result.queued,
                result.queued,
            )
        }
    }

    fun consumeNotice() {
        notice = null
    }

    private fun invalidServerMessage(): String = localizedApp().getString(
        if (BuildConfig.DEBUG) R.string.notice_invalid_server else R.string.notice_invalid_server_https,
    )

    private fun currentSettings() = AppSettings(
        serverUrl = serverUrl,
        deviceToken = deviceToken,
        allowlist = allowlist,
        autoUpload = autoUpload,
        requireConfirmation = requireConfirmation,
        allowMetered = allowMetered,
    )
}
