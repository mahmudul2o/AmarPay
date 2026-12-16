package bd.amarpay.companion

import android.app.Activity
import android.content.Intent
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.Composable
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource

@Composable
internal fun rememberQrPairingLauncher(viewModel: MainViewModel): () -> Unit {
    val context = LocalContext.current
    val invalidNotice = stringResource(R.string.notice_qr_invalid)

    val launcher = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult(),
    ) { result ->
        if (result.resultCode != Activity.RESULT_OK) return@rememberLauncherForActivityResult
        val contents = result.data?.getStringExtra(QrScanActivity.EXTRA_CONTENTS)
            ?: return@rememberLauncherForActivityResult
        val parsed = PairingLink.parse(contents)
        if (parsed == null) {
            viewModel.showNotice(invalidNotice)
        } else {
            viewModel.requestPairing(parsed)
        }
    }

    return { launcher.launch(Intent(context, QrScanActivity::class.java)) }
}
