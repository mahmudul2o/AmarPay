package bd.amarpay.companion

import android.content.Context
import android.content.SharedPreferences
import androidx.core.content.edit
import org.json.JSONObject
import java.io.IOException

data class CachedOverview(val savedAt: Long, val overview: Overview)
data class CachedDetail(val savedAt: Long, val detail: InvoiceDetail)

/**
 * Last successful overview/detail, encrypted at rest. The app shows cached
 * data with its timestamp when the network is unavailable.
 */
class OfflineCache(context: Context) {
    private val prefs: SharedPreferences =
        context.applicationContext.getSharedPreferences(FILE_NAME, Context.MODE_PRIVATE)

    fun saveOverview(serverUrl: String, status: String, search: String, rawJson: String) {
        write(KEY_OVERVIEW, serverUrl, status, search, rawJson)
    }

    fun loadOverview(serverUrl: String, status: String, search: String): CachedOverview? =
        readEnvelope(KEY_OVERVIEW, serverUrl, status, search)?.let { (savedAt, raw) ->
            runCatching {
                CachedOverview(savedAt, CompanionApi.parseOverview(JSONObject(raw)))
            }.getOrNull()
        }

    fun saveDetail(serverUrl: String, invoiceNumber: String, rawJson: String) {
        write(KEY_DETAIL, serverUrl, invoiceNumber, "", rawJson)
    }

    fun loadDetail(serverUrl: String, invoiceNumber: String): CachedDetail? =
        readEnvelope(KEY_DETAIL, serverUrl, invoiceNumber, "")?.let { (savedAt, raw) ->
            runCatching {
                CachedDetail(savedAt, CompanionApi.parseInvoiceDetail(JSONObject(raw)))
            }.getOrNull()
        }

    fun clear() {
        prefs.edit { clear() }
    }

    private fun write(key: String, serverUrl: String, scopeA: String, scopeB: String, raw: String) {
        val envelope = JSONObject()
            .put("server", serverUrl.trim().trimEnd('/'))
            .put("scope_a", scopeA)
            .put("scope_b", scopeB)
            .put("saved_at", System.currentTimeMillis())
            .put("data", raw)
            .toString()
        runCatching {
            prefs.edit { putString(key, CryptoBox.encrypt(envelope)) }
        }
    }

    private fun readEnvelope(
        key: String,
        serverUrl: String,
        scopeA: String,
        scopeB: String,
    ): Pair<Long, String>? {
        val stored = prefs.getString(key, null) ?: return null
        return runCatching {
            val plain = CryptoBox.decryptOrNull(stored) ?: throw IOException("cache unreadable")
            val json = JSONObject(plain)
            if (json.optString("server") != serverUrl.trim().trimEnd('/')) return null
            if (json.optString("scope_a") != scopeA || json.optString("scope_b") != scopeB) return null
            val savedAt = json.optLong("saved_at")
            val raw = json.optString("data")
            if (savedAt <= 0L || raw.isBlank()) null else savedAt to raw
        }.getOrNull()
    }

    private companion object {
        const val FILE_NAME = "amarpay_cache"
        const val KEY_OVERVIEW = "overview"
        const val KEY_DETAIL = "detail"
    }
}
