package bd.amarpay.companion

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/**
 * WorkManager survives reboots, but a pending queue with no scheduled work
 * would otherwise sit idle until the next SMS arrives.
 */
class BootReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED) return
        val settings = SettingsStore(context).load()
        if (settings.isConfigured) {
            UploadScheduler.ensureWatchdog(context)
            if (settings.autoUpload) {
                UploadScheduler.enqueue(context)
            }
        }
    }
}
