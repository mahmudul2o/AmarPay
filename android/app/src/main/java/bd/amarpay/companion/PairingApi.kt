package bd.amarpay.companion

import android.content.Context
import android.provider.Settings
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection

/** Exchanges a one-time QR pairing code for the long-lived device token. */
object PairingApi {
    fun exchange(
        context: Context,
        serverUrl: String,
        code: String,
    ): ApiResult<String> {
        val settings = AppSettings(serverUrl = serverUrl, deviceToken = "")
        val androidId =
            Settings.Secure.getString(context.contentResolver, Settings.Secure.ANDROID_ID)
                .takeIf { it.isNotBlank() }
                .orEmpty()
        val payload = JSONObject().apply {
            put("code", code.trim())
            if (androidId.isNotBlank()) {
                put("device_binding", androidId)
            }
        }
        var connection: HttpURLConnection? = null
        return try {
            connection = openRequest(settings, "/api/v1/pair", "POST")
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
            connection.outputStream.use { stream ->
                stream.write(payload.toString().toByteArray(Charsets.UTF_8))
            }
            val status = connection.responseCode
            val body = connection.readBodyText()
            if (status in 200..299) {
                val token = JSONObject(body).optString("token").trim()
                if (token.isBlank()) {
                    ApiResult.Failure("Server did not return a device token.")
                } else {
                    ApiResult.Ok(token)
                }
            } else {
                val detail = runCatching { JSONObject(body).optString("detail") }.getOrNull()
                ApiResult.Failure(
                    detail?.takeIf { it.isNotBlank() && it != "null" }
                        ?: "Could not pair (HTTP $status).",
                )
            }
        } catch (error: IOException) {
            ApiResult.Failure(error.message ?: "Network error")
        } catch (error: Exception) {
            ApiResult.Failure("Unexpected server response")
        } finally {
            connection?.disconnect()
        }
    }
}
