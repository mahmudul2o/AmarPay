package bd.amarpay.companion

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.UUID

data class QueuedSms(
    val id: String,
    val sender: String,
    val message: String,
    val receivedAtMillis: Long,
)

/**
 * Pure queue operations (deduplication and bounded FIFO buffer) kept separate
 * from Android storage so they can be verified in fast local unit tests.
 */
internal object QueueBuffer {
    const val DEFAULT_MAX_ITEMS = 200

    fun enqueue(
        existing: List<QueuedSms>,
        sender: String,
        message: String,
        receivedAtMillis: Long,
        id: String,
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
        )
        while (next.size > maxItems) {
            next.removeAt(0)
        }
        return next
    }

    fun removeById(existing: List<QueuedSms>, id: String): List<QueuedSms> =
        existing.filterNot { it.id == id }
}

/**
 * Durable encrypted queue so an SMS is never lost when the phone is offline.
 * The whole queue is encrypted via Android Keystore and rewritten atomically.
 */
class SmsQueue(context: Context) {
    private val file = File(context.applicationContext.filesDir, FILE_NAME)

    fun add(sender: String, message: String, receivedAtMillis: Long): Boolean =
        synchronized(LOCK) {
            val items = read()
            val updated = QueueBuffer.enqueue(
                existing = items,
                sender = sender,
                message = message,
                receivedAtMillis = receivedAtMillis,
                id = UUID.randomUUID().toString(),
            ) ?: return@synchronized false
            write(updated)
            true
        }

    fun peek(): QueuedSms? = synchronized(LOCK) { read().firstOrNull() }

    fun remove(id: String) {
        synchronized(LOCK) {
            write(QueueBuffer.removeById(read(), id))
        }
    }

    fun size(): Int = synchronized(LOCK) { read().size }

    private fun read(): List<QueuedSms> = runCatching {
        if (!file.exists()) return emptyList()
        val raw = file.readText()
        val plaintext = CryptoBox.decryptOrNull(raw) ?: return emptyList()
        val array = JSONArray(plaintext)
        val parsed = buildList {
            for (index in 0 until array.length()) {
                val item = array.optJSONObject(index) ?: continue
                add(
                    QueuedSms(
                        id = item.optString("id"),
                        sender = item.optString("sender"),
                        message = item.optString("message"),
                        receivedAtMillis = item.optLong("received_at"),
                    ),
                )
            }
        }
        if (!CryptoBox.isEncrypted(raw) && parsed.isNotEmpty()) {
            write(parsed)
        }
        parsed
    }.getOrDefault(emptyList())

    private fun write(items: List<QueuedSms>) {
        val array = JSONArray()
        items.forEach { item ->
            array.put(
                JSONObject()
                    .put("id", item.id)
                    .put("sender", item.sender)
                    .put("message", item.message)
                    .put("received_at", item.receivedAtMillis),
            )
        }
        val payload = if (items.isEmpty()) "" else CryptoBox.encrypt(array.toString())
        val temp = File(file.parentFile, "$FILE_NAME.tmp")
        temp.writeText(payload)
        if (file.exists() && !file.delete()) {
            temp.delete()
            return
        }
        if (!temp.renameTo(file)) {
            temp.copyTo(file, overwrite = true)
            temp.delete()
        }
    }

    private companion object {
        val LOCK = Any()
        const val FILE_NAME = "pending_sms.json"
    }
}
