package bd.amarpay.companion

import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.os.PowerManager
import android.provider.Settings
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect

@Composable
fun SettingsScreen(
    viewModel: MainViewModel,
    canReceiveSms: Boolean,
    canReadSms: Boolean,
    onRequestPermissions: () -> Unit,
) {
    val context = LocalContext.current
    var ignoringBatteryOpt by remember {
        mutableStateOf(isBatteryOptimizationDisabled(context))
    }

    LifecycleEventEffect(Lifecycle.Event.ON_RESUME) {
        ignoringBatteryOpt = isBatteryOptimizationDisabled(context)
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 16.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        StatusCard(viewModel)

        if (viewModel.unauthorized) {
            UnauthorizedCard()
        }

        ConnectionCard(viewModel)

        SmsAccessCard(
            viewModel = viewModel,
            canReceiveSms = canReceiveSms,
            canReadSms = canReadSms,
            onRequestPermissions = onRequestPermissions,
        )

        BackgroundDeliveryCard(
            ignoringBatteryOpt = ignoringBatteryOpt,
            onOpenBatterySettings = { openBatterySettings(context) },
        )

        QueueCard(viewModel)

        HelpCard()

        Spacer(Modifier.height(8.dp))
    }
}

@Composable
private fun StatusCard(viewModel: MainViewModel) {
    val container = if (viewModel.isConfigured) {
        MaterialTheme.colorScheme.primaryContainer
    } else {
        MaterialTheme.colorScheme.surfaceVariant
    }
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = container),
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Icon(
                    imageVector = if (viewModel.isConfigured) {
                        Icons.Filled.Check
                    } else {
                        Icons.Filled.Warning
                    },
                    contentDescription = null,
                )
                Text(
                    text = if (viewModel.isConfigured) {
                        stringResource(R.string.status_configured, viewModel.serverUrl.trim())
                    } else {
                        stringResource(R.string.status_not_configured)
                    },
                    style = MaterialTheme.typography.titleMedium,
                )
            }

            Text(
                text = viewModel.lastResult?.let {
                    stringResource(R.string.status_last_result, it)
                } ?: stringResource(R.string.status_never_uploaded),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )

            if (viewModel.lastUploadAt > 0) {
                Text(
                    text = stringResource(
                        R.string.status_last_upload,
                        relativeTimeText(viewModel.lastUploadAt),
                    ),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
    }
}

@Composable
private fun UnauthorizedCard() {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.errorContainer,
        ),
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Icon(
                    Icons.Filled.Warning,
                    contentDescription = null,
                    tint = MaterialTheme.colorScheme.onErrorContainer,
                )
                Text(
                    text = stringResource(R.string.unauthorized_title),
                    style = MaterialTheme.typography.titleSmall,
                    color = MaterialTheme.colorScheme.onErrorContainer,
                )
            }
            Text(
                text = stringResource(R.string.unauthorized_body),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onErrorContainer,
            )
        }
    }
}

@Composable
private fun ConnectionCard(viewModel: MainViewModel) {
    val context = LocalContext.current
    val launchQrScanner = rememberQrPairingLauncher(viewModel)
    var showManual by remember { mutableStateOf(false) }

    Card(modifier = Modifier.fillMaxWidth()) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            SectionTitle(stringResource(R.string.settings_section_connection))
            Text(
                text = stringResource(R.string.settings_intro),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )

            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Button(
                    onClick = launchQrScanner,
                    modifier = Modifier.weight(1f),
                ) {
                    Text(stringResource(R.string.action_scan_qr))
                }
                if (viewModel.isConfigured) {
                    OutlinedButton(
                        onClick = viewModel::testConnection,
                        enabled = !viewModel.busy,
                        modifier = Modifier.weight(1f),
                    ) {
                        if (viewModel.busy) {
                            CircularProgressIndicator(
                                modifier = Modifier.size(18.dp),
                                strokeWidth = 2.dp,
                            )
                        } else {
                            Text(stringResource(R.string.action_test))
                        }
                    }
                }
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                TextButton(onClick = { showManual = !showManual }) {
                    Text(
                        stringResource(
                            if (showManual) R.string.action_hide_manual else R.string.action_manual_setup,
                        ),
                    )
                }
                if (showManual) {
                    TextButton(
                        onClick = {
                            viewModel.applyPairingText(readClipboardText(context))
                        },
                    ) {
                        Text(stringResource(R.string.action_paste_pairing))
                    }
                }
            }

            if (showManual) {
                OutlinedTextField(
                    value = viewModel.serverUrl,
                    onValueChange = viewModel::updateServerUrl,
                    label = { Text(stringResource(R.string.field_server)) },
                    placeholder = { Text(stringResource(R.string.field_server_hint)) },
                    supportingText = if (!BuildConfig.DEBUG) {
                        { Text(stringResource(R.string.field_server_https_required)) }
                    } else {
                        null
                    },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(
                        keyboardType = KeyboardType.Uri,
                        imeAction = ImeAction.Next,
                    ),
                    modifier = Modifier.fillMaxWidth(),
                )

                OutlinedTextField(
                    value = viewModel.deviceToken,
                    onValueChange = viewModel::updateDeviceToken,
                    label = { Text(stringResource(R.string.field_token)) },
                    placeholder = { Text(stringResource(R.string.field_token_hint)) },
                    singleLine = true,
                    visualTransformation = PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
                    modifier = Modifier.fillMaxWidth(),
                )

                Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Button(
                        onClick = { viewModel.save() },
                        modifier = Modifier.weight(1f),
                    ) {
                        Text(stringResource(R.string.action_save))
                    }
                    OutlinedButton(
                        onClick = viewModel::testConnection,
                        enabled = !viewModel.busy,
                        modifier = Modifier.weight(1f),
                    ) {
                        Text(stringResource(R.string.action_test))
                    }
                }
            }
        }
    }
}

@Composable
private fun SmsAccessCard(
    viewModel: MainViewModel,
    canReceiveSms: Boolean,
    canReadSms: Boolean,
    onRequestPermissions: () -> Unit,
) {
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            SectionTitle(stringResource(R.string.settings_section_permissions))

            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Icon(
                    imageVector = if (canReceiveSms) Icons.Filled.Check else Icons.Filled.Warning,
                    contentDescription = null,
                    tint = if (canReceiveSms) {
                        MaterialTheme.colorScheme.primary
                    } else {
                        MaterialTheme.colorScheme.error
                    },
                )
                Text(
                    text = if (canReceiveSms) {
                        stringResource(R.string.status_permission_granted)
                    } else {
                        stringResource(R.string.status_permission_missing)
                    },
                    style = MaterialTheme.typography.bodyMedium,
                )
            }

            Text(
                text = stringResource(R.string.sms_access_help),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )

            OutlinedTextField(
                value = viewModel.allowlist,
                onValueChange = viewModel::updateAllowlist,
                label = { Text(stringResource(R.string.field_allowlist)) },
                placeholder = { Text(stringResource(R.string.field_allowlist_hint)) },
                singleLine = true,
                supportingText = { Text(stringResource(R.string.allowlist_hint_short)) },
                modifier = Modifier.fillMaxWidth(),
            )

            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                if (!canReceiveSms || !canReadSms) {
                    Button(
                        onClick = onRequestPermissions,
                        modifier = Modifier.weight(1f),
                    ) {
                        Text(stringResource(R.string.action_grant))
                    }
                }
                OutlinedButton(
                    onClick = viewModel::scanInbox,
                    enabled = !viewModel.busy,
                    modifier = Modifier.weight(1f),
                ) {
                    Text(stringResource(R.string.action_scan))
                }
            }

            if (!canReadSms) {
                Text(
                    text = stringResource(R.string.scan_help),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
    }
}

@Composable
private fun BackgroundDeliveryCard(
    ignoringBatteryOpt: Boolean,
    onOpenBatterySettings: () -> Unit,
) {
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            SectionTitle(stringResource(R.string.settings_section_background))
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Icon(
                    imageVector = if (ignoringBatteryOpt) Icons.Filled.Check else Icons.Filled.Warning,
                    contentDescription = null,
                    tint = if (ignoringBatteryOpt) {
                        MaterialTheme.colorScheme.primary
                    } else {
                        MaterialTheme.colorScheme.error
                    },
                )
                Text(
                    text = stringResource(
                        if (ignoringBatteryOpt) {
                            R.string.battery_unrestricted
                        } else {
                            R.string.battery_restricted
                        },
                    ),
                    style = MaterialTheme.typography.bodySmall,
                    modifier = Modifier.weight(1f),
                )
            }
            if (!ignoringBatteryOpt) {
                OutlinedButton(
                    onClick = onOpenBatterySettings,
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Text(stringResource(R.string.action_battery_settings))
                }
            }
        }
    }
}

@Composable
private fun QueueCard(viewModel: MainViewModel) {
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            SectionTitle(stringResource(R.string.settings_section_queue))

            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Text(
                    text = if (viewModel.pendingCount == 0) {
                        stringResource(R.string.status_queue_empty)
                    } else {
                        pluralStringResource(
                            R.plurals.status_queue_count,
                            viewModel.pendingCount,
                            viewModel.pendingCount,
                        )
                    },
                    style = MaterialTheme.typography.bodyLarge,
                    modifier = Modifier.weight(1f),
                )
                Button(
                    onClick = viewModel::uploadNow,
                    enabled = !viewModel.busy,
                ) {
                    Text(stringResource(R.string.action_upload))
                }
            }

            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = stringResource(R.string.auto_upload),
                        style = MaterialTheme.typography.bodyMedium,
                    )
                    Text(
                        text = stringResource(R.string.auto_upload_help),
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                Switch(
                    checked = viewModel.autoUpload,
                    onCheckedChange = viewModel::updateAutoUpload,
                )
            }
        }
    }
}

@Composable
private fun HelpCard() {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.surfaceVariant,
        ),
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            SectionTitle(stringResource(R.string.settings_section_help))
            Text(
                text = stringResource(R.string.help_text),
                style = MaterialTheme.typography.bodySmall,
            )
        }
    }
}

@Composable
private fun SectionTitle(text: String) {
    Text(
        text = text,
        style = MaterialTheme.typography.titleSmall,
        color = MaterialTheme.colorScheme.primary,
    )
}

@Composable
private fun relativeTimeText(epochMillis: Long): String =
    relativeTime(java.time.Instant.ofEpochMilli(epochMillis)).orEmpty()

private fun isBatteryOptimizationDisabled(context: Context): Boolean {
    val manager = context.getSystemService(PowerManager::class.java) ?: return true
    return manager.isIgnoringBatteryOptimizations(context.packageName)
}

private fun openBatterySettings(context: Context) {
    val intent = Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS).apply {
        addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    }
    runCatching { context.startActivity(intent) }
}

private fun readClipboardText(context: Context): String? {
    val manager = context.getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
        ?: return null
    val clip = manager.primaryClip ?: return null
    if (clip.itemCount == 0) return null
    return clip.getItemAt(0).coerceToText(context)?.toString()
}
