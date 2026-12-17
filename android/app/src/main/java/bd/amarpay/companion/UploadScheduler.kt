package bd.amarpay.companion

import android.content.Context
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.workDataOf
import java.util.concurrent.TimeUnit

object UploadScheduler {
    private const val WORK_NAME = "amarpay-sms-upload"
    private const val WATCHDOG_NAME = "amarpay-watchdog"
    const val WATCHDOG_INTERVAL_MINUTES = 15L

    private const val KEY_ALLOW_METERED = "allow_metered"

    fun enqueue(
        context: Context,
        force: Boolean = false,
        allowMetered: Boolean = false,
    ) {
        val networkType = if (allowMetered) NetworkType.CONNECTED else NetworkType.NOT_ROAMING
        val request = OneTimeWorkRequestBuilder<UploadWorker>()
            .setConstraints(
                Constraints.Builder()
                    .setRequiredNetworkType(networkType)
                    .build(),
            )
            .setInputData(workDataOf(UploadWorker.KEY_FORCE to force))
            .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS)
            .build()

        val policy = if (force) {
            ExistingWorkPolicy.REPLACE
        } else {
            ExistingWorkPolicy.APPEND_OR_REPLACE
        }
        WorkManager.getInstance(context.applicationContext)
            .enqueueUniqueWork(WORK_NAME, policy, request)
        ensureWatchdog(context)
    }

    fun ensureWatchdog(context: Context) {
        val request = PeriodicWorkRequestBuilder<WatchdogWorker>(
            WATCHDOG_INTERVAL_MINUTES,
            TimeUnit.MINUTES,
        )
            .setConstraints(
                Constraints.Builder()
                    .setRequiredNetworkType(NetworkType.NOT_ROAMING)
                    .build(),
            )
            .build()
        WorkManager.getInstance(context.applicationContext)
            .enqueueUniquePeriodicWork(
                WATCHDOG_NAME,
                ExistingPeriodicWorkPolicy.KEEP,
                request,
            )
    }

    fun cancelAll(context: Context) {
        WorkManager.getInstance(context.applicationContext).cancelUniqueWork(WORK_NAME)
        WorkManager.getInstance(context.applicationContext).cancelUniqueWork(WATCHDOG_NAME)
    }
}
