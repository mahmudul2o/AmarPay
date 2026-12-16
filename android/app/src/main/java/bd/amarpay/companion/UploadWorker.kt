package bd.amarpay.companion

import android.content.Context
import androidx.work.Worker
import androidx.work.WorkerParameters

internal enum class UploadAction {
    REMOVE_AND_CONTINUE,
    STOP_FAIL_KEEP_ITEM,
    STOP_RETRY_KEEP_ITEM,
}

internal object UploadPolicy {
    fun shouldRun(isConfigured: Boolean, autoUpload: Boolean, force: Boolean): Boolean =
        isConfigured && (autoUpload || force)

    fun decide(outcome: UploadOutcome): UploadAction = when (outcome) {
        is UploadOutcome.Accepted -> UploadAction.REMOVE_AND_CONTINUE
        is UploadOutcome.Rejected -> UploadAction.REMOVE_AND_CONTINUE
        is UploadOutcome.Unauthorized -> UploadAction.STOP_FAIL_KEEP_ITEM
        is UploadOutcome.Retry -> UploadAction.STOP_RETRY_KEEP_ITEM
    }
}

/**
 * Uploads queued SMS one at a time.
 *
 * - 2xx: removes the item and notifies if an invoice became paid/pending_review.
 * - Non-auth 4xx: removes the bad item and notifies, so subsequent SMS are never blocked.
 * - 401/403: preserves the queue and stops until the owner fixes the device token.
 * - 5xx / network error: preserves the queue and retries with exponential backoff.
 */
class UploadWorker(
    appContext: Context,
    params: WorkerParameters,
) : Worker(appContext, params) {

    override fun doWork(): Result {
        val store = SettingsStore(applicationContext)
        val settings = store.load()
        val force = inputData.getBoolean(KEY_FORCE, false)
        if (!UploadPolicy.shouldRun(settings.isConfigured, settings.autoUpload, force)) {
            return Result.success()
        }

        val queue = SmsQueue(applicationContext)
        val api = SmsApi(settings)
        val notifier = Notifier(applicationContext)

        while (true) {
            val item = queue.peekForServer(settings.normalizedServerUrl) ?: break
            val outcome = api.post(item)
            when (outcome) {
                is UploadOutcome.Accepted -> {
                    queue.remove(item.id)
                    store.lastResult = outcome.summary
                    store.lastUploadAt = System.currentTimeMillis()
                    notifyPaymentUpdate(notifier, outcome)
                }

                is UploadOutcome.Rejected -> {
                    queue.remove(item.id)
                    store.lastResult = outcome.summary
                    notifier.uploadFailed(outcome.summary)
                }

                is UploadOutcome.Unauthorized -> {
                    store.lastResult = outcome.summary
                    notifier.uploadFailed(outcome.summary)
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

    private fun notifyPaymentUpdate(notifier: Notifier, outcome: UploadOutcome.Accepted) {
        val number = outcome.invoiceNumber ?: return
        when (outcome.invoiceStatus) {
            "paid" -> notifier.paymentApproved(number, outcome.amountPoisha, outcome.transactionId)
            "pending_review" -> notifier.reviewNeeded(number, outcome.transactionId)
        }
    }

    companion object {
        const val KEY_FORCE = "force"
    }
}
