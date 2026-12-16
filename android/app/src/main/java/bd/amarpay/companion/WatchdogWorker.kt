package bd.amarpay.companion

import android.content.Context
import androidx.work.Worker
import androidx.work.WorkerParameters

/**
 * Periodic safety net: if Android/OEM killed a one-off upload or the queue has
 * been stuck too long, it schedules another upload and raises a notification
 * when the server cannot be reached.
 */
class WatchdogWorker(
    appContext: Context,
    params: WorkerParameters,
) : Worker(appContext, params) {

    override fun doWork(): Result {
        val store = SettingsStore(applicationContext)
        val settings = store.load()
        if (!settings.isConfigured) return Result.success()

        val queue = SmsQueue(applicationContext)
        val stats = queue.stats()
        val notifier = Notifier(applicationContext)
        val localized = AppLocale.wrap(applicationContext)

        if (settings.autoUpload && stats.count > 0) {
            val oldest = stats.oldestReceivedAtMillis
            val ageMinutes = oldest?.let { (System.currentTimeMillis() - it) / 60_000 } ?: 0
            if (ageMinutes >= STUCK_MINUTES) {
                notifier.uploadFailed(
                    localized.getString(R.string.watchdog_queue_stuck, stats.count, ageMinutes),
                )
            }
            UploadScheduler.enqueue(applicationContext)
        }

        val health = SmsApi(settings).checkHealth()
        if (health.isFailure) {
            notifier.uploadFailed(
                localized.getString(R.string.watchdog_server_unreachable),
            )
        }
        return Result.success()
    }

    companion object {
        const val STUCK_MINUTES = 10L
    }
}
