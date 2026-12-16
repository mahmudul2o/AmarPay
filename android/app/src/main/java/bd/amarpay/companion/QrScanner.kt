package bd.amarpay.companion

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions

@Composable
internal fun rememberQrPairingLauncher(viewModel: MainViewModel): () -> Unit {
    val prompt = stringResource(R.string.qr_scan_prompt)
    val invalidNotice = stringResource(R.string.notice_qr_invalid)

    val launcher = rememberLauncherForActivityResult(ScanContract()) { result ->
        val contents = result.contents ?: return@rememberLauncherForActivityResult
        val parsed = PairingLink.parse(contents)
        if (parsed == null) {
            viewModel.showNotice(invalidNotice)
        } else {
            viewModel.applyPairing(parsed)
        }
    }

    return {
        val options = ScanOptions().apply {
            setDesiredBarcodeFormats(ScanOptions.QR_CODE)
            setPrompt(prompt)
            setBeepEnabled(false)
            setOrientationLocked(false)
        }
        launcher.launch(options)
    }
}
