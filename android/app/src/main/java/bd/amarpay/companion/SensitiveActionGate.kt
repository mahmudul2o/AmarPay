package bd.amarpay.companion

import android.app.Activity
import android.app.KeyguardManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource

/**
 * Asks for the device PIN/pattern/password/biometric before a money-changing
 * action when the phone has a secure lock screen.
 */
@Suppress("DEPRECATION")
@Composable
internal fun rememberSensitiveActionGate(
    enabled: Boolean,
): (onConfirmed: () -> Unit) -> Unit {
    val context = LocalContext.current
    val title = stringResource(R.string.confirm_action_title)
    val body = stringResource(R.string.confirm_action_body)
    var pending by remember { mutableStateOf<(() -> Unit)?>(null) }
    val launcher = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult(),
    ) { result ->
        val action = pending
        pending = null
        if (result.resultCode == Activity.RESULT_OK) action?.invoke()
    }

    return { action ->
        val keyguard = context.getSystemService(KeyguardManager::class.java)
        if (!enabled || keyguard == null || !keyguard.isDeviceSecure) {
            action()
        } else {
            val intent = keyguard.createConfirmDeviceCredentialIntent(
                title,
                body,
            )
            if (intent == null) {
                action()
            } else {
                pending = action
                launcher.launch(intent)
            }
        }
    }
}
