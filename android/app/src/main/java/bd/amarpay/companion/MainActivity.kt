package bd.amarpay.companion

import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels

class MainActivity : ComponentActivity() {
    private val viewModel: MainViewModel by viewModels()

    override fun attachBaseContext(newBase: Context) {
        super.attachBaseContext(AppLocale.wrap(newBase))
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.auto(Color.TRANSPARENT, Color.TRANSPARENT),
            navigationBarStyle = SystemBarStyle.auto(Color.TRANSPARENT, Color.TRANSPARENT),
        )
        if (SettingsStore(this).load().isConfigured) {
            UploadScheduler.ensureWatchdog(applicationContext)
        }
        handleIntent(intent)
        setContent {
            AmarPayTheme {
                CompanionScreen(viewModel)
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleIntent(intent)
    }

    override fun onResume() {
        super.onResume()
        viewModel.refresh()
    }

    private fun handleIntent(intent: Intent?) {
        val data = intent?.dataString
        if (data != null) {
            val config = PairingLink.parse(data)
            if (config != null) {
                viewModel.requestPairing(config)
                return
            }
        }
        val invoiceNumber = intent?.getStringExtra(EXTRA_INVOICE_NUMBER)?.trim().orEmpty()
        if (invoiceNumber.isNotEmpty()) {
            viewModel.openInvoice(invoiceNumber)
            intent?.removeExtra(EXTRA_INVOICE_NUMBER)
        }
    }

    companion object {
        const val EXTRA_INVOICE_NUMBER = "bd.amarpay.companion.extra.INVOICE_NUMBER"
    }
}
