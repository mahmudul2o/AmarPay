package bd.amarpay.companion

import java.net.HttpURLConnection
import java.net.URL

/**
 * One place that builds requests to the owner's own server. Keeping the host
 * and the bearer token here means no other class can accidentally talk to a
 * different destination.
 */
internal fun openRequest(
    settings: AppSettings,
    path: String,
    method: String,
): HttpURLConnection =
    (URL(settings.normalizedServerUrl + path).openConnection() as HttpURLConnection).apply {
        requestMethod = method
        connectTimeout = CONNECT_TIMEOUT_MS
        readTimeout = READ_TIMEOUT_MS
        setRequestProperty("Accept", "application/json")
        if (settings.deviceToken.isNotBlank()) {
            setRequestProperty("Authorization", "Bearer ${settings.deviceToken}")
        }
    }

internal fun HttpURLConnection.readBodyText(): String {
    val code = responseCode
    val stream = if (code >= 400) errorStream else inputStream
    return stream?.bufferedReader()?.use { it.readText() }.orEmpty()
}

internal const val CONNECT_TIMEOUT_MS = 15_000
internal const val READ_TIMEOUT_MS = 20_000
