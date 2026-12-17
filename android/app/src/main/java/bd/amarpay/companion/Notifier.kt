package bd.amarpay.companion

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent

class Notifier(private val context: Context) {
    private val localized: Context
        get() = AppLocale.wrap(context)

    fun uploadFailed(message: String) {
        val manager = context.getSystemService(NotificationManager::class.java) ?: return
        val strings = localized
        ensureChannel(
            manager = manager,
            id = CHANNEL_PROBLEMS,
            name = strings.getString(R.string.notification_channel),
            importance = NotificationManager.IMPORTANCE_DEFAULT,
        )
        post(
            manager = manager,
            channelId = CHANNEL_PROBLEMS,
            notificationId = NOTIFICATION_PROBLEM_ID,
            icon = android.R.drawable.stat_notify_error,
            title = strings.getString(R.string.notification_title),
            text = message,
        )
    }

    fun paymentApproved(invoiceNumber: String, amountPoisha: Long?, transactionId: String?) {
        val manager = context.getSystemService(NotificationManager::class.java) ?: return
        val strings = localized
        ensureChannel(
            manager = manager,
            id = CHANNEL_PAYMENTS,
            name = strings.getString(R.string.notification_channel_payments),
            importance = NotificationManager.IMPORTANCE_HIGH,
        )
        val amountText = amountPoisha?.let(::moneyFromPoisha)
        val detail = listOfNotNull(invoiceNumber, amountText, transactionId).joinToString(" · ")
        post(
            manager = manager,
            channelId = CHANNEL_PAYMENTS,
            notificationId = invoiceNumber.hashCode(),
            icon = android.R.drawable.stat_sys_download_done,
            title = strings.getString(R.string.notification_payment_approved_title),
            text = detail,
            invoiceNumber = invoiceNumber,
        )
    }

    fun reviewNeeded(invoiceNumber: String, transactionId: String?) {
        val manager = context.getSystemService(NotificationManager::class.java) ?: return
        val strings = localized
        ensureChannel(
            manager = manager,
            id = CHANNEL_PAYMENTS,
            name = strings.getString(R.string.notification_channel_payments),
            importance = NotificationManager.IMPORTANCE_HIGH,
        )
        val detail = listOfNotNull(invoiceNumber, transactionId).joinToString(" · ")
        post(
            manager = manager,
            channelId = CHANNEL_PAYMENTS,
            notificationId = invoiceNumber.hashCode(),
            icon = android.R.drawable.stat_notify_more,
            title = strings.getString(R.string.notification_payment_review_title),
            text = detail,
            invoiceNumber = invoiceNumber,
        )
    }

    fun clearAll() {
        context.getSystemService(NotificationManager::class.java)?.cancelAll()
    }

    fun escalationNotification(message: String): Notification {
        val manager = context.getSystemService(NotificationManager::class.java) ?: return buildFallback(message)
        val strings = localized
        ensureChannel(
            manager = manager,
            id = CHANNEL_ESCALATION,
            name = strings.getString(R.string.notification_channel_escalation),
            importance = NotificationManager.IMPORTANCE_HIGH,
        )
        return Notification.Builder(context, CHANNEL_ESCALATION)
            .setSmallIcon(android.R.drawable.stat_notify_error)
            .setContentTitle(strings.getString(R.string.notification_watchdog_title))
            .setContentText(message)
            .setContentIntent(
                PendingIntent.getActivity(
                    context,
                    ESCALATION_NOTIFICATION_ID,
                    Intent(context, MainActivity::class.java).apply {
                        flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
                    },
                    PendingIntent.FLAG_UPDATE_CURRENT or immutableFlag(),
                ),
            )
            .setAutoCancel(true)
            .setOngoing(true)
            .build()
    }

    private fun buildFallback(message: String): Notification {
        return Notification.Builder(context, CHANNEL_PROBLEMS)
            .setSmallIcon(android.R.drawable.stat_notify_error)
            .setContentTitle(localized.getString(R.string.notification_watchdog_title))
            .setContentText(message)
            .build()
    }

    private fun post(
        manager: NotificationManager,
        channelId: String,
        notificationId: Int,
        icon: Int,
        title: String,
        text: String,
        invoiceNumber: String? = null,
    ) {
        val intent = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
            if (!invoiceNumber.isNullOrBlank()) {
                putExtra(MainActivity.EXTRA_INVOICE_NUMBER, invoiceNumber)
            }
        }
        val openApp = PendingIntent.getActivity(
            context,
            notificationId,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or immutableFlag(),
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

    private fun immutableFlag(): Int =
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.S) {
            PendingIntent.FLAG_IMMUTABLE
        } else {
            0
        }

    private companion object {
        const val CHANNEL_PROBLEMS = "upload_problems"
        const val CHANNEL_PAYMENTS = "payment_updates"
        const val CHANNEL_ESCALATION = "watchdog_escalation"
        const val NOTIFICATION_PROBLEM_ID = 1001
        const val ESCALATION_NOTIFICATION_ID = 1002
    }
}
