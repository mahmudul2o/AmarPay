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

    var overview by mutableStateOf<Overview?>(null)
        private set
    var overviewError by mutableStateOf<String?>(null)
        private set
    var unauthorized by mutableStateOf(false)
        private set
    var loadingOverview by mutableStateOf(false)
        private set
    var decidingId by mutableStateOf<Long?>(null)
        private set
    var lastLoadedAt by mutableLongStateOf(0L)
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

    fun loadOverview(showSpinner: Boolean = false) {
        val settings = store.load()
        isConfigured = settings.isConfigured
        if (!settings.isConfigured) {
            overview = null
            overviewError = null
            return
        }
        if (loadingOverview) return

        viewModelScope.launch {
            loadingOverview = showSpinner || overview == null
            val result = withContext(Dispatchers.IO) { CompanionApi(settings).overview() }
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

    fun decide(item: ReviewItem, approve: Boolean) {
        if (decidingId != null) return
        val settings = store.load()
        if (!settings.isConfigured) {
            notice = getApplication<Application>().getString(R.string.notice_invalid_server)
            return
        }

        viewModelScope.launch {
            decidingId = item.submissionId
            val result = withContext(Dispatchers.IO) {
                CompanionApi(settings).decide(item.submissionId, approve, null)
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
            notice = getApplication<Application>().getString(R.string.notice_saved)
        }
        if (settings.isConfigured && settings.autoUpload) {
            UploadScheduler.enqueue(getApplication())
        }
        loadOverview(showSpinner = true)
    }

    fun testConnection() {
        val settings = currentSettings()
        if (!settings.isConfigured) {
            notice = getApplication<Application>().getString(R.string.notice_invalid_server)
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
            notice = getApplication<Application>().getString(R.string.notice_invalid_server)
            return
        }
        store.save(settings)
        isConfigured = true
        UploadScheduler.enqueue(getApplication())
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

    private fun currentSettings() = AppSettings(
        serverUrl = serverUrl,
        deviceToken = deviceToken,
        allowlist = allowlist,
        autoUpload = autoUpload,
    )
}
