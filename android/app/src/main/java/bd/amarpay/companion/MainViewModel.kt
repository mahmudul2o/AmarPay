package bd.amarpay.companion

import android.app.Application
import android.Manifest
import android.content.pm.PackageManager
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import androidx.core.content.ContextCompat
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

    init {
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
    }

    /**
     * Lightweight refresh used while the screen is visible so a background
     * upload is reflected without reopening the app.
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
