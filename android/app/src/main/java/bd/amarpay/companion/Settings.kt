package bd.amarpay.companion

import android.content.Context
import android.content.SharedPreferences
import androidx.core.content.edit

/**
 * Everything the app needs to talk to the owner's own server.
 *
 * The token is created on the server with `python -m app.cli create-device`
 * and pasted here once. It is never shown again by the server.
 */
data class AppSettings(
    val serverUrl: String = "",
    val deviceToken: String = "",
    val allowlist: String = DEFAULT_ALLOWLIST,
    val autoUpload: Boolean = true,
) {
    val normalizedServerUrl: String
        get() = serverUrl.trim().trimEnd('/')

    private val hasServer: Boolean
        get() = normalizedServerUrl.startsWith("https://") ||
            normalizedServerUrl.startsWith("http://")

    val isConfigured: Boolean
        get() = hasServer && deviceToken.isNotBlank()

    val senderPatterns: List<String>
        get() = allowlist.split(',')
            .map { it.trim() }
            .filter { it.isNotEmpty() }

    companion object {
        const val DEFAULT_ALLOWLIST = "bkash, nagad, rocket, upay"
    }
}

class SettingsStore(context: Context) {
    private val prefs: SharedPreferences =
        context.applicationContext.getSharedPreferences(FILE_NAME, Context.MODE_PRIVATE)

    fun load(): AppSettings = AppSettings(
        serverUrl = prefs.getString(KEY_SERVER, "").orEmpty(),
        deviceToken = prefs.getString(KEY_TOKEN, "").orEmpty(),
        allowlist = prefs.getString(KEY_ALLOWLIST, AppSettings.DEFAULT_ALLOWLIST).orEmpty(),
        autoUpload = prefs.getBoolean(KEY_AUTO_UPLOAD, true),
    )

    fun save(settings: AppSettings) {
        prefs.edit {
            putString(KEY_SERVER, settings.serverUrl.trim())
            putString(KEY_TOKEN, settings.deviceToken.trim())
            putString(KEY_ALLOWLIST, settings.allowlist.trim())
            putBoolean(KEY_AUTO_UPLOAD, settings.autoUpload)
        }
    }

    var lastResult: String?
        get() = prefs.getString(KEY_LAST_RESULT, null)
        set(value) {
            prefs.edit { putString(KEY_LAST_RESULT, value) }
        }

    var lastUploadAt: Long
        get() = prefs.getLong(KEY_LAST_UPLOAD, 0L)
        set(value) {
            prefs.edit { putLong(KEY_LAST_UPLOAD, value) }
        }

    private companion object {
        const val FILE_NAME = "amarpay_settings"
        const val KEY_SERVER = "server_url"
        const val KEY_TOKEN = "device_token"
        const val KEY_ALLOWLIST = "sender_allowlist"
        const val KEY_AUTO_UPLOAD = "auto_upload"
        const val KEY_LAST_RESULT = "last_result"
        const val KEY_LAST_UPLOAD = "last_upload_at"
    }
}
