# Keep the WorkManager worker reachable after shrinking.
-keep class bd.amarpay.companion.UploadWorker { *; }

# Keep the periodic watchdog worker reachable after shrinking.
-keep class bd.amarpay.companion.WatchdogWorker { *; }
