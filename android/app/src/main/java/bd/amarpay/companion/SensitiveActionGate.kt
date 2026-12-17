package bd.amarpay.companion

import android.app.Activity
import android.app.KeyguardManager
import android.content.Context
import android.os.CancellationSignal
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.biometric.BiometricPrompt
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity
import java.util.concurrent.Executor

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

    val biometricExecutor = remember { ContextCompat.getMainExecutor(context) }
    var biometricPrompt by remember { mutableStateOf<BiometricPrompt?>(null) }
    if (biometricPrompt == null && context is FragmentActivity) {
        biometricPrompt = BiometricPrompt(
            context,
            biometricExecutor,
            object : BiometricPrompt.AuthenticationCallback() {
                override fun onAuthenticationSucceeded(
                    result: BiometricPrompt.AuthenticationResult,
                ) {
                    val action = pending
                    pending = null
                    action?.invoke()
                }

                override fun onAuthenticationError(
                    errorCode: Int,
                    errString: CharSequence,
                ) {
                    super.onAuthenticationError(errorCode, errString)
                }

                override fun onAuthenticationFailed() {
                    super.onAuthenticationFailed()
                }
            },
        )
    }

    return { action ->
        val keyguard =
            context.getSystemService(Context.KEYGUARD_SERVICE) as? KeyguardManager
        if (!enabled || keyguard == null || !keyguard.isDeviceSecure) {
            action()
            return@return
        }

        val hasBiometric = keyguard.isDeviceSecure &&
            ContextCompat.checkSelfPermission(
                context,
                "android.permission.USE_BIOMETRIC",
            ) == android.content.pm.PackageManager.PERMISSION_GRANTED

        if (hasBiometric && biometricPrompt != null) {
            val promptInfo = BiometricPrompt.PromptInfo.Builder()
                .setTitle(title)
                .setSubtitle(body)
                .setNegativeButton("Cancel") { _, _ ->
                    // Do nothing; action stays pending
                }
                .build()
            pending = action
            biometricPrompt!!.authenticate(promptInfo)
        } else {
            val intent = keyguard.createConfirmDeviceCredentialIntent(title, body)
            if (intent == null) {
                action()
            } else {
                pending = action
                launcher.launch(intent)
            }
        }
    }
}
