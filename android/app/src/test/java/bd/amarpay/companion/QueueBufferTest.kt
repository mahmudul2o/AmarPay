package bd.amarpay.companion

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test

class QueueBufferTest {

    @Test
    fun deduplicatesIdenticalSenderAndMessage() {
        val first = QueueBuffer.enqueue(emptyList(), "bKash", "Tk 500 received", 100L, "id-1")
        assertNotNull(first)
        val duplicate = QueueBuffer.enqueue(first!!, "bKash", "Tk 500 received", 200L, "id-2")
        assertNull(duplicate)
    }

    @Test
    fun bindsItemsToTheirServerAndFilters() {
        val first = QueueBuffer.enqueue(
            emptyList(),
            "bKash",
            "msg 1",
            1L,
            "1",
            serverUrl = "https://a.example.com/",
        )!!
        val items = QueueBuffer.enqueue(
            first,
            "bKash",
            "msg 2",
            2L,
            "2",
            serverUrl = "https://b.example.com",
        )!!
        val legacy = QueueBuffer.enqueue(
            items,
            "bKash",
            "msg 3",
            3L,
            "3",
            serverUrl = "",
        )!!
        assertEquals(listOf("1", "3"), QueueBuffer.forServer(legacy, "https://a.example.com").map { it.id })
        assertEquals(listOf("2", "3"), QueueBuffer.forServer(legacy, "https://b.example.com").map { it.id })
        assertEquals(listOf("3"), QueueBuffer.forServer(legacy, "https://c.example.com").map { it.id })
    }

    @Test
    fun evictsOldestItemPastCap() {
        var items = emptyList<QueuedSms>()
        items = QueueBuffer.enqueue(items, "bKash", "msg 1", 1L, "1", maxItems = 2)!!
        items = QueueBuffer.enqueue(items, "bKash", "msg 2", 2L, "2", maxItems = 2)!!
        items = QueueBuffer.enqueue(items, "bKash", "msg 3", 3L, "3", maxItems = 2)!!

        assertEquals(listOf("2", "3"), items.map { it.id })
        assertEquals(listOf("3"), QueueBuffer.removeById(items, "2").map { it.id })
    }
}
