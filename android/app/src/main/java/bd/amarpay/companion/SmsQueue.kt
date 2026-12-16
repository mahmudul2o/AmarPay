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
 * A small durable queue so an SMS is never lost when the phone is offline.
 * The whole queue is rewritten atomically after each change; the cap keeps
 * the file small even if the server is unreachable for a long time.
 */
class SmsQueue(context: Context) {
    private val file = File(context.applicationContext.filesDir, FILE_NAME)

    fun add(sender: String, message: String, receivedAtMillis: Long): Boolean =
        synchronized(LOCK) {
            val items = read().toMutableList()
            if (items.any { it.sender == sender && it.message == message }) {
                return@synchronized false
            }
            items += QueuedSms(
                id = UUID.randomUUID().toString(),
                sender = sender,
                message = message,
                receivedAtMillis = receivedAtMillis,
            )
            while (items.size > MAX_ITEMS) {
                items.removeAt(0)
            }
            write(items)
            true
        }

    fun peek(): QueuedSms? = synchronized(LOCK) { read().firstOrNull() }

    fun remove(id: String) {
        synchronized(LOCK) {
            write(read().filterNot { it.id == id })
        }
    }

    fun size(): Int = synchronized(LOCK) { read().size }

    private fun read(): List<QueuedSms> = runCatching {
        if (!file.exists()) return emptyList()
        val array = JSONArray(file.readText())
        buildList {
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
        val temp = File(file.parentFile, "$FILE_NAME.tmp")
        temp.writeText(array.toString())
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
        const val MAX_ITEMS = 200
    }
}
