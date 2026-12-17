package bd.amarpay.companion

import android.content.Context
import androidx.core.content.edit
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.util.UUID
import java.util.zip.GZIPOutputStream
import org.json.JSONArray
import org.json.JSONObject

data class QueuedSms(
    val id: String,
    val sender: String,
    val message: String,
    val receivedAtMillis: Long,
    val serverUrl: String = "",
)

data class QueueStats(
    val count: Int,
    val oldestReceivedAtMillis: Long?,
    val lastError: String?,
    val evictionWarning: String?,
)

/**
 * Pure queue operations (deduplication and bounded FIFO buffer) kept separate
 * from Android storage so they can be verified in fast local unit tests.
 */
internal object QueueBuffer {
    // Large enough that a long offline period cannot normally evict a payment SMS.
    const val DEFAULT_MAX_ITEMS = 1000

    fun enqueue(
        existing: List<QueuedSms>,
        sender: String,
        message: String,
        receivedAtMillis: Long,
        id: String,
        serverUrl: String = "",
        maxItems: Int = DEFAULT_MAX_ITEMS,
    ): List<QueuedSms>? {
        if (existing.any { it.sender == sender && it.message == message }) {
            return null
        }
        val next = existing.toMutableList()
        next += QueuedSms(
            id = id,
            sender = sender,
            message = message,
            receivedAtMillis = receivedAtMillis,
            serverUrl = serverUrl.trim().trimEnd('/'),
        )
        while (next.size > maxItems) {
            next.removeAt(0)
        }
        return next
    }

    fun removeById(existing: List<QueuedSms>, id: String): List<QueuedSms> =
        existing.filterNot { it.id == id }

    fun forServer(existing: List<QueuedSms>, serverUrl: String): List<QueuedSms> {
        val normalized = serverUrl.trim().trimEnd('/')
        return existing.filter {
            it.serverUrl.isBlank() || it.serverUrl.trim().trimEnd('/') == normalized
        }
    }
}

/**
 * Durable encrypted queue so an SMS is never lost when the phone is offline.
 * Writes are atomic with a backup copy; read failures never overwrite the
 * existing queue. Each item is bound to the server it was received for so a
 * re-pairing cannot upload old SMS to a different server.
 */
class SmsQueue(context: Context) {
    private val appContext = context.applicationContext
    private val file = File(appContext.filesDir, FILE_NAME)
    private val backup = File(appContext.filesDir, "$FILE_NAME.bak")
    private val temp = File(appContext.filesDir, "$FILE_NAME.tmp")
    private val meta = appContext.getSharedPreferences(META_FILE, Context.MODE_PRIVATE)

    fun add(
        sender: String,
        message: String,
        receivedAtMillis: Long,
        serverUrl: String = "",
    ): Boolean = synchronized(LOCK) {
        val items = try {
            load()
        } catch (error: Exception) {
            recordError(error.message ?: "Queue storage could not be read")
            return@synchronized false
        }
        val willEvict = items.size >= QueueBuffer.DEFAULT_MAX_ITEMS
        val evicted = items.firstOrNull()
        val updated = QueueBuffer.enqueue(
            existing = items,
            sender = sender,
            message = message,
            receivedAtMillis = receivedAtMillis,
            id = UUID.randomUUID().toString(),
            serverUrl = serverUrl.trim().trimEnd('/'),
        ) ?: return@synchronized false
        if (!write(updated)) {
            recordError("Queue storage could not be written")
            return@synchronized false
        }
        clearError()
        if (willEvict && evicted != null) {
            meta.edit {
                putString(
                    KEY_WARNING,
                    "Oldest queued SMS from ${evicted.sender} was evicted because the queue reached ${QueueBuffer.DEFAULT_MAX_ITEMS} items.",
                )
            }
        }
        true
    }

    fun peek(): QueuedSms? = synchronized(LOCK) {
        readOrNull()?.firstOrNull()
    }

    fun peekForServer(serverUrl: String): QueuedSms? = synchronized(LOCK) {
        val normalized = serverUrl.trim().trimEnd('/')
        readOrNull()?.firstOrNull { it.serverUrl.isBlank() || it.serverUrl == normalized }
    }

    fun remove(id: String) {
        synchronized(LOCK) {
            val items = try {
                load()
            } catch (error: Exception) {
                recordError(error.message ?: "Queue storage could not be read")
                return
            }
            if (!write(QueueBuffer.removeById(items, id))) {
                recordError("Queue storage could not be written")
            }
        }
    }

    fun clear() {
        synchronized(LOCK) {
            val previous = File(file.parentFile, "$FILE_NAME.previous")
            listOf(file, backup, temp, previous).forEach { runCatching { it.delete() } }
            meta.edit { clear() }
        }
    }

    fun size(): Int = synchronized(LOCK) { readOrNull()?.size ?: 0 }

    fun stats(): QueueStats = synchronized(LOCK) {
        val items = readOrNull()
        QueueStats(
            count = items?.size ?: 0,
            oldestReceivedAtMillis = items?.minOfOrNull { it.receivedAtMillis },
            lastError = meta.getString(KEY_ERROR, null),
            evictionWarning = meta.getString(KEY_WARNING, null),
        )
    }

    private fun readOrNull(): List<QueuedSms>? = try {
        load()
    } catch (error: Exception) {
        recordError(error.message ?: "Queue storage could not be read")
        null
    }

    private fun load(): List<QueuedSms> {
        val primaryResult = runCatching { readFile(file) }
        if (primaryResult.isSuccess) {
            val primary = primaryResult.getOrNull()
            if (primary != null) {
                if (!CryptoBox.isEncrypted(file.readText()) && primary.isNotEmpty()) {
                    write(primary)
                }
                return primary
            }
        }
        val backupResult = runCatching { readFile(backup) }
        if (backupResult.isSuccess) {
            val restored = backupResult.getOrNull()
            if (restored != null) {
                runCatching {
                    temp.writeBytes(backup.readBytes())
                    replacePrimary(temp)
                }
                return restored
            }
        }
        if (file.exists() || backup.exists()) {
            throw IOException("Queued SMS file is corrupt; kept on disk for recovery")
        }
        return emptyList()
    }

    private fun readFile(source: File): List<QueuedSms>? {
        if (!source.exists()) return null
        val raw = source.readText()
        if (raw.isBlank()) return emptyList()
        val plaintext = CryptoBox.decryptOrNull(raw)
            ?: throw IOException("Queued SMS file could not be decrypted")
        val json = try {
            // New format: base64(GZIP(JSON)). Try to decompress.
            val compressed = android.util.Base64.decode(plaintext, android.util.Base64.DEFAULT)
            val decompressed = java.util.zip.GZIPInputStream(java.io.ByteArrayInputStream(compressed)).bufferedReader().use { it.readText() }
            decompressed
        } catch (_: Exception) {
            // Legacy format: plaintext is the raw JSON.
            plaintext
        }
        val array = JSONArray(json)
        return buildList {
            for (index in 0 until array.length()) {
                val item = array.optJSONObject(index) ?: continue
                val id = item.optString("id")
                val sender = item.optString("sender")
                val message = item.optString("message")
                if (id.isBlank() || sender.isBlank() || message.isBlank()) continue
                add(
                    QueuedSms(
                        id = id,
                        sender = sender,
                        message = message,
                        receivedAtMillis = item.optLong("received_at"),
                        serverUrl = item.optString("server_url"),
                    ),
                )
            }
        }
    }

    private fun write(items: List<QueuedSms>): Boolean = try {
        val array = JSONArray()
        items.forEach { item ->
            array.put(
                JSONObject()
                    .put("id", item.id)
                    .put("sender", item.sender)
                    .put("message", item.message)
                    .put("received_at", item.receivedAtMillis)
                    .put("server_url", item.serverUrl),
            )
        }
        val json = array.toString()
        // GZIP-compress before encryption to reduce storage for long queues.
        val compressed = ByteArrayOutputStream()
        GZIPOutputStream(compressed).use { gz -> gz.write(json.toByteArray(Charsets.UTF_8)) }
        val payload = CryptoBox.encrypt(compressed.toByteArray().toBase64String())
        FileOutputStream(temp).use { stream ->
            stream.write(payload.toByteArray(Charsets.UTF_8))
            stream.fd.sync()
        }
        replacePrimary(temp)
        true
    } catch (_: Exception) {
        temp.delete()
        false
    }

    @Throws(IOException::class)
    private fun replacePrimary(source: File) {
        val previous = File(file.parentFile, "$FILE_NAME.previous")
        if (previous.exists()) previous.delete()
        if (file.exists()) {
            runCatching { file.copyTo(previous, overwrite = true) }
                .getOrElse { throw IOException("Could not back up queued SMS") }
        }
        if (file.exists() && !file.delete()) {
            previous.delete()
            throw IOException("Could not replace queued SMS")
        }
        if (!source.renameTo(file)) {
            previous.copyTo(file, overwrite = true)
            source.delete()
            previous.delete()
            throw IOException("Could not save queued SMS")
        }
        if (previous.exists()) {
            previous.renameTo(backup)
            previous.delete()
        }
    }

    private fun recordError(message: String) {
        meta.edit { putString(KEY_ERROR, message) }
    }

    private fun clearError() {
        meta.edit { remove(KEY_ERROR) }
    }

    fun lastProcessedId(): String? = synchronized(LOCK) {
        meta.getString(KEY_LAST_PROCESSED_ID, null)
    }

    fun setLastProcessedId(id: String) {
        synchronized(LOCK) {
            meta.edit { putString(KEY_LAST_PROCESSED_ID, id) }
        }
    }

    fun failureCount(id: String): Int = synchronized(LOCK) {
        meta.getInt(KEY_FAILURE_PREFIX + id, 0)
    }

    fun incrementFailure(id: String) {
        synchronized(LOCK) {
            val current = meta.getInt(KEY_FAILURE_PREFIX + id, 0)
            meta.edit { putInt(KEY_FAILURE_PREFIX + id, current + 1) }
        }
    }

    fun clearFailure(id: String) {
        synchronized(LOCK) {
            meta.edit { remove(KEY_FAILURE_PREFIX + id) }
        }
    }

    fun moveToDeadLetter(item: QueuedSms) = synchronized(LOCK) {
        val items = try {
            readDeadLetter()
        } catch (error: Exception) {
            emptyList()
        }
        val updated = items + item
        writeDeadLetter(updated)
        remove(item.id)
        clearFailure(item.id)
        recordError("Item ${item.id} moved to dead-letter queue after repeated failures")
    }

    fun deadLetterSize(): Int = synchronized(LOCK) {
        readDeadLetter().size
    }

    fun readDeadLetter(): List<QueuedSms> = synchronized(LOCK) {
        val file = File(appContext.filesDir, DEAD_LETTER_FILE)
        if (!file.exists()) emptyList()
        else {
            val raw = file.readText()
            if (raw.isBlank()) emptyList()
            else {
                val plaintext = CryptoBox.decryptOrNull(raw) ?: throw IOException("Dead letter file could not be decrypted")
                val json = try {
                    val compressed = android.util.Base64.decode(plaintext, android.util.Base64.DEFAULT)
                    java.util.zip.GZIPInputStream(java.io.ByteArrayInputStream(compressed)).bufferedReader().use { it.readText() }
                } catch (_: Exception) {
                    plaintext
                }
                val array = JSONArray(json)
                buildList {
                    for (index in 0 until array.length()) {
                        val item = array.optJSONObject(index) ?: continue
                        val id = item.optString("id")
                        val sender = item.optString("sender")
                        val message = item.optString("message")
                        if (id.isBlank() || sender.isBlank() || message.isBlank()) continue
                        add@buildList(
                            QueuedSms(
                                id = id,
                                sender = sender,
                                message = message,
                                receivedAtMillis = item.optLong("received_at"),
                                serverUrl = item.optString("server_url"),
                            ),
                        )
                    }
                }
            }
        }
    }

    fun removeFromDeadLetter(id: String) = synchronized(LOCK) {
        val items = readDeadLetter().filterNot { it.id == id }
        writeDeadLetter(items)
    }

    fun clearDeadLetter() = synchronized(LOCK) {
        File(appContext.filesDir, DEAD_LETTER_FILE).delete()
    }

    private fun writeDeadLetter(items: List<QueuedSms>) {
        val file = File(appContext.filesDir, DEAD_LETTER_FILE)
        val array = JSONArray()
        items.forEach { item ->
            array.put(
                JSONObject()
                    .put("id", item.id)
                    .put("sender", item.sender)
                    .put("message", item.message)
                    .put("received_at", item.receivedAtMillis)
                    .put("server_url", item.serverUrl),
            )
        }
        val json = array.toString()
        val compressed = ByteArrayOutputStream()
        GZIPOutputStream(compressed).use { gz -> gz.write(json.toByteArray(Charsets.UTF_8)) }
        val payload = CryptoBox.encrypt(compressed.toByteArray().toBase64String())
        file.outputStream().use { stream ->
            stream.write(payload.toByteArray(Charsets.UTF_8))
            stream.fd.sync()
        }
    }

    private companion object {
        val LOCK = Any()
        const val FILE_NAME = "pending_sms.json"
        const val DEAD_LETTER_FILE = "dead_letter_sms.json"
        const val META_FILE = "amarpay_queue_meta"
        const val KEY_ERROR = "last_error"
        const val KEY_WARNING = "eviction_warning"
        const val KEY_LAST_PROCESSED_ID = "last_processed_id"
        const val KEY_FAILURE_PREFIX = "failure_"
        const val MAX_FAILURES_BEFORE_DEAD_LETTER = 5
    }
}

private fun ByteArray.toBase64String(): String =
    android.util.Base64.encodeToString(this, android.util.Base64.NO_WRAP)
