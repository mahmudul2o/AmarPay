package bd.amarpay.companion

import android.content.Context
import android.content.SharedPreferences
import androidx.core.content.edit
import java.net.URI
import java.net.URLDecoder

data class PairingConfig(
    val serverUrl: String,
    val deviceToken: String = "",
    val pairingCode: String? = null,
) {
    val usesOneTimeCode: Boolean
        get() = !pairingCode.isNullOrBlank()
}

/**
 * Parses deep-link or clipboard pairing URIs of the form:
 * `amarpay://pair?server=https%3A%2F%2Fpay.example.com&code=...`
 * Legacy links with `token=...` remain supported for manual troubleshooting.
 */
object PairingLink {
    fun parse(raw: String?): PairingConfig? {
        val trimmed = raw?.trim().orEmpty()
        if (trimmed.isEmpty()) return null
        val uri = runCatching { URI(trimmed) }.getOrNull() ?: return null
        if (!uri.scheme.equals("amarpay", ignoreCase = true)) return null
        val hostOrPath = (uri.host.orEmpty() + uri.path.orEmpty()).trim('/')
        if (!hostOrPath.equals("pair", ignoreCase = true)) return null

        val params = parseQuery(uri.rawQuery)
        val server = (params["server"] ?: params["url"]).orEmpty().trim().trimEnd('/')
        val token = params["token"].orEmpty().trim()
        val code = params["code"].orEmpty().trim()
        if (server.isEmpty() || (token.isEmpty() && code.isEmpty())) return null
        return PairingConfig(
            serverUrl = server,
            deviceToken = token,
            pairingCode = code.ifBlank { null },
        )
    }

    private fun parseQuery(rawQuery: String?): Map<String, String> {
        if (rawQuery.isNullOrBlank()) return emptyMap()
        return buildMap {
            for (pair in rawQuery.split('&')) {
                val eq = pair.indexOf('=')
                if (eq <= 0) continue
                val key = decode(pair.substring(0, eq))
                val value = decode(pair.substring(eq + 1))
                put(key, value)
            }
        }
    }

    private fun decode(value: String): String =
        runCatching { URLDecoder.decode(value, "UTF-8") }.getOrDefault(value)
}

/**
 * Everything the app needs to talk to the owner's own server.
 */
data class AppSettings(
    val serverUrl: String = "",
    val deviceToken: String = "",
    val allowlist: String = DEFAULT_ALLOWLIST,
    val autoUpload: Boolean = true,
    val requireConfirmation: Boolean = true,
    val allowMetered: Boolean = false,
) {
    val normalizedServerUrl: String
        get() = serverUrl.trim().trimEnd('/')

    private val hasServer: Boolean
        get() = isValidServerUrl(
            normalizedServerUrl,
            allowCleartext = BuildConfig.DEBUG,
            allowedHost = BuildConfig.ALLOWED_SERVER_HOST,
        )

    val isConfigured: Boolean
        get() = hasServer && deviceToken.isNotBlank()

    val senderPatterns: List<String>
        get() = allowlist.split(',')
            .map { it.trim() }
            .filter { it.isNotEmpty() }

    companion object {
        const val DEFAULT_ALLOWLIST = "bkash, nagad, rocket, upay"

        fun isValidServerUrl(
            url: String,
            allowCleartext: Boolean,
            allowedHost: String = "",
        ): Boolean {
            val cleaned = url.trim().trimEnd('/')
            if (cleaned.isEmpty()) return false
            val uri = runCatching { URI(cleaned) }.getOrNull() ?: return false
            val scheme = uri.scheme?.lowercase().orEmpty()
            val host = uri.host?.lowercase().orEmpty()
            if (host.isEmpty()) return false
            if (scheme != "https" && !(allowCleartext && scheme == "http")) return false
            if (uri.userInfo != null || uri.query != null || uri.fragment != null) return false
            val requiredHost = allowedHost.trim().lowercase()
            if (requiredHost.isNotEmpty() && host != requiredHost) return false
            return true
        }

        fun isServerUrlAllowed(url: String, allowCleartext: Boolean): Boolean =
            isValidServerUrl(url, allowCleartext)
    }
}

class SettingsStore(context: Context) {
    private val prefs: SharedPreferences =
        context.applicationContext.getSharedPreferences(FILE_NAME, Context.MODE_PRIVATE)

    fun load(): AppSettings {
        val token = loadDecryptedToken()
        return AppSettings(
            serverUrl = prefs.getString(KEY_SERVER, "").orEmpty(),
            deviceToken = token,
            allowlist = prefs.getString(KEY_ALLOWLIST, AppSettings.DEFAULT_ALLOWLIST).orEmpty(),
            autoUpload = prefs.getBoolean(KEY_AUTO_UPLOAD, true),
            requireConfirmation = prefs.getBoolean(KEY_REQUIRE_CONFIRMATION, true),
            allowMetered = prefs.getBoolean(KEY_ALLOW_METERED, false),
        )
    }

    fun save(settings: AppSettings) {
        val token = settings.deviceToken.trim()
        val encryptedToken = if (token.isEmpty()) "" else CryptoBox.encrypt(token)
        prefs.edit {
            putString(KEY_SERVER, settings.serverUrl.trim())
            putString(KEY_TOKEN_ENC, encryptedToken)
            remove(KEY_TOKEN)
            putString(KEY_ALLOWLIST, settings.allowlist.trim())
            putBoolean(KEY_AUTO_UPLOAD, settings.autoUpload)
            putBoolean(KEY_REQUIRE_CONFIRMATION, settings.requireConfirmation)
            putBoolean(KEY_ALLOW_METERED, settings.allowMetered)
        }
    }

    fun clearConnection() {
        prefs.edit {
            putString(KEY_SERVER, "")
            putString(KEY_TOKEN_ENC, "")
            remove(KEY_TOKEN)
            remove(KEY_LAST_RESULT)
            remove(KEY_LAST_UPLOAD)
        }
    }

    private fun loadDecryptedToken(): String {
        val enc = prefs.getString(KEY_TOKEN_ENC, null)
        if (!enc.isNullOrEmpty()) {
            return CryptoBox.decryptOrNull(enc).orEmpty()
        }
        val legacy = prefs.getString(KEY_TOKEN, null).orEmpty()
        if (legacy.isNotEmpty()) {
            // Migrate legacy plaintext token into encrypted storage once.
            prefs.edit {
                putString(KEY_TOKEN_ENC, CryptoBox.encrypt(legacy))
                remove(KEY_TOKEN)
            }
        }
        return legacy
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
        const val KEY_TOKEN_ENC = "device_token_enc"
        const val KEY_ALLOWLIST = "sender_allowlist"
        const val KEY_AUTO_UPLOAD = "auto_upload"
        const val KEY_REQUIRE_CONFIRMATION = "require_confirmation"
        const val KEY_ALLOW_METERED = "allow_metered"
        const val KEY_LAST_RESULT = "last_result"
        const val KEY_LAST_UPLOAD = "last_upload_at"
    }
}
