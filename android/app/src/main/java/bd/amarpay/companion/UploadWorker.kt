package bd.amarpay.companion

import android.content.Context
import androidx.work.Worker
import androidx.work.WorkerParameters

/**
 * Uploads queued SMS one at a time. A 4xx response is treated as final (the
 * message is kept in the queue and the owner is notified); network problems
 * and 5xx responses are retried with backoff.
 */
class UploadWorker(
    appContext: Context,
    params: WorkerParameters,
) : Worker(appContext, params) {

    override fun doWork(): Result {
        val store = SettingsStore(applicationContext)
        val settings = store.load()
        if (!settings.isConfigured || !settings.autoUpload) {
            return Result.success()
        }

        val queue = SmsQueue(applicationContext)
        val api = SmsApi(settings)

        while (true) {
            val item = queue.peek() ?: break
            when (val outcome = api.post(item)) {
                is UploadOutcome.Accepted -> {
                    queue.remove(item.id)
                    store.lastResult = outcome.summary
                    store.lastUploadAt = System.currentTimeMillis()
                }

                is UploadOutcome.Rejected -> {
                    store.lastResult = outcome.summary
                    Notifier(applicationContext).uploadFailed(outcome.summary)
                    return Result.failure()
                }

                is UploadOutcome.Retry -> {
                    store.lastResult = "Waiting to retry: ${outcome.reason}"
                    return Result.retry()
                }
            }
        }
        return Result.success()
    }
}
