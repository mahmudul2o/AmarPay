package bd.amarpay.companion

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent

class Notifier(private val context: Context) {
    fun uploadFailed(message: String) {
        val manager = context.getSystemService(NotificationManager::class.java) ?: return
        ensureChannel(
            manager = manager,
            id = CHANNEL_PROBLEMS,
            name = context.getString(R.string.notification_channel),
            importance = NotificationManager.IMPORTANCE_DEFAULT,
        )
        post(
            manager = manager,
            channelId = CHANNEL_PROBLEMS,
            notificationId = NOTIFICATION_PROBLEM_ID,
            icon = android.R.drawable.stat_notify_error,
            title = context.getString(R.string.notification_title),
            text = message,
        )
    }

    fun paymentApproved(invoiceNumber: String, amountPoisha: Long?, transactionId: String?) {
        val manager = context.getSystemService(NotificationManager::class.java) ?: return
        ensureChannel(
            manager = manager,
            id = CHANNEL_PAYMENTS,
            name = context.getString(R.string.notification_channel_payments),
            importance = NotificationManager.IMPORTANCE_HIGH,
        )
        val amountText = amountPoisha?.let { "৳ ${"%.2f".format(it / 100.0)}" }
        val detail = listOfNotNull(invoiceNumber, amountText, transactionId).joinToString(" · ")
        post(
            manager = manager,
            channelId = CHANNEL_PAYMENTS,
            notificationId = invoiceNumber.hashCode(),
            icon = android.R.drawable.stat_sys_download_done,
            title = context.getString(R.string.notification_payment_approved_title),
            text = detail,
        )
    }

    fun reviewNeeded(invoiceNumber: String, transactionId: String?) {
        val manager = context.getSystemService(NotificationManager::class.java) ?: return
        ensureChannel(
            manager = manager,
            id = CHANNEL_PAYMENTS,
            name = context.getString(R.string.notification_channel_payments),
            importance = NotificationManager.IMPORTANCE_HIGH,
        )
        val detail = listOfNotNull(invoiceNumber, transactionId).joinToString(" · ")
        post(
            manager = manager,
            channelId = CHANNEL_PAYMENTS,
            notificationId = invoiceNumber.hashCode(),
            icon = android.R.drawable.stat_notify_more,
            title = context.getString(R.string.notification_payment_review_title),
            text = detail,
        )
    }

    private fun post(
        manager: NotificationManager,
        channelId: String,
        notificationId: Int,
        icon: Int,
        title: String,
        text: String,
    ) {
        val openApp = PendingIntent.getActivity(
            context,
            notificationId,
            Intent(context, MainActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
            },
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val notification = Notification.Builder(context, channelId)
            .setSmallIcon(icon)
            .setContentTitle(title)
            .setContentText(text)
            .setContentIntent(openApp)
            .setAutoCancel(true)
            .build()
        try {
            manager.notify(notificationId, notification)
        } catch (_: SecurityException) {
            // Notification permission was not granted; the dashboard still shows the status.
        }
    }

    private fun ensureChannel(
        manager: NotificationManager,
        id: String,
        name: String,
        importance: Int,
    ) {
        if (manager.getNotificationChannel(id) != null) return
        manager.createNotificationChannel(NotificationChannel(id, name, importance))
    }

    private companion object {
        const val CHANNEL_PROBLEMS = "upload_problems"
        const val CHANNEL_PAYMENTS = "payment_updates"
        const val NOTIFICATION_PROBLEM_ID = 1001
    }
}
