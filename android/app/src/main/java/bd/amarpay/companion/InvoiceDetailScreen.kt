package bd.amarpay.companion

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp

private val MANUAL_METHODS = listOf(
    "cash" to R.string.manual_method_cash,
    "bank" to R.string.manual_method_bank,
    "wallet" to R.string.manual_method_wallet,
    "other" to R.string.manual_method_other,
)

@Composable
fun InvoiceDetailScreen(
    viewModel: MainViewModel,
    invoiceNumber: String,
    onOpenSettings: () -> Unit,
) {
    val context = LocalContext.current
    val copiedNotice = stringResource(R.string.notice_link_copied)
    val detail = viewModel.invoiceDetail
    var showManualDialog by remember { mutableStateOf(false) }
    var dialogPrefill by remember { mutableStateOf(ManualPaymentPrefill()) }

    val incomingPrefill = viewModel.manualPrefill
    LaunchedEffect(detail, incomingPrefill) {
        if (detail != null && incomingPrefill != null) {
            dialogPrefill = incomingPrefill
            showManualDialog = true
            viewModel.consumeManualPrefill()
        }
    }

    if (detail == null && viewModel.loadingDetail) {
        LoadingState(message = stringResource(R.string.detail_loading))
        return
    }

    if (detail == null) {
        ErrorState(
            message = viewModel.detailError.orEmpty(),
            unauthorized = viewModel.unauthorized,
            onRetry = { viewModel.openInvoice(invoiceNumber) },
            onOpenSettings = onOpenSettings,
        )
        return
    }

    val shareSubject = stringResource(R.string.share_link_subject, detail.number)
    val shareText = stringResource(
        R.string.share_link_text,
        detail.number,
        money(detail.amountBdt),
        detail.payUrl,
    )

    if (showManualDialog) {
        ManualPaymentDialog(
            initial = dialogPrefill,
            busy = viewModel.recordingManualPayment,
            onDismiss = { showManualDialog = false },
            onConfirm = { method, reference, note ->
                showManualDialog = false
                viewModel.recordManualPayment(
                    invoiceNumber = detail.number,
                    method = method,
                    reference = reference,
                    note = note,
                )
            },
        )
    }

    Column(modifier = Modifier.fillMaxSize()) {
        if (viewModel.loadingDetail) {
            LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
        }

        LazyColumn(
            modifier = Modifier.fillMaxSize(),
            contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 12.dp, bottom = 28.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            item(key = "header") {
                InvoiceHeaderCard(
                    detail = detail,
                    recordingManualPayment = viewModel.recordingManualPayment,
                    onCopyLink = {
                        copyText(context, detail.payUrl)
                        viewModel.showNotice(copiedNotice)
                    },
                    onShareLink = {
                        sharePaymentLink(context, shareSubject, shareText)
                    },
                    onRecordManual = {
                        dialogPrefill = ManualPaymentPrefill(method = "cash")
                        showManualDialog = true
                    },
                )
            }

            item(key = "submissions-header") {
                SectionHeader(
                    title = stringResource(R.string.detail_submissions),
                    count = detail.submissions.size,
                )
            }
            if (detail.submissions.isEmpty()) {
                item(key = "submissions-empty") {
                    HintRow(stringResource(R.string.detail_no_submissions))
                }
            } else {
                items(detail.submissions, key = { "sub-${it.submissionId}" }) { sub ->
                    SubmissionCard(sub)
                }
            }

            if (detail.manualPayments.isNotEmpty()) {
                item(key = "manual-header") {
                    SectionHeader(
                        title = stringResource(R.string.detail_manual_payments),
                        count = detail.manualPayments.size,
                    )
                }
                items(detail.manualPayments, key = { "manual-${it.entryId}" }) { item ->
                    ManualPaymentCard(item)
                }
            }

            item(key = "sms-header") {
                SectionHeader(
                    title = stringResource(R.string.detail_sms_events),
                    count = detail.smsEvents.size,
                )
            }
            if (detail.smsEvents.isEmpty()) {
                item(key = "sms-empty") {
                    HintRow(stringResource(R.string.detail_no_sms))
                }
            } else {
                items(detail.smsEvents, key = { "sms-${it.eventId}" }) { event ->
                    SmsEventCard(event)
                }
            }
        }
    }
}

@Composable
private fun InvoiceHeaderCard(
    detail: InvoiceDetail,
    recordingManualPayment: Boolean,
    onCopyLink: () -> Unit,
    onShareLink: () -> Unit,
    onRecordManual: () -> Unit,
) {
    val canSettle = detail.status != "paid" && detail.status != "cancelled"
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = money(detail.amountBdt),
                    style = MaterialTheme.typography.headlineMedium,
                    fontWeight = FontWeight.SemiBold,
                )
                Pill(text = statusLabel(detail.status), color = statusColor(detail.status))
            }

            Text(
                text = detail.clientName,
                style = MaterialTheme.typography.titleMedium,
            )

            val contact = listOfNotNull(detail.clientPhone, detail.clientEmail).joinToString(" · ")
            if (contact.isNotBlank()) {
                Text(
                    text = contact,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }

            if (detail.description.isNotBlank()) {
                Text(
                    text = detail.description,
                    style = MaterialTheme.typography.bodyMedium,
                )
            }

            Text(
                text = detail.dueDate?.let {
                    stringResource(R.string.invoice_due, formatDate(it))
                } ?: stringResource(R.string.invoice_no_due),
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )

            Spacer(Modifier.height(4.dp))
            if (detail.payUrl.isNotBlank()) {
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    OutlinedButton(
                        onClick = onCopyLink,
                        modifier = Modifier.weight(1f),
                    ) {
                        Text(stringResource(R.string.action_copy_pay_link))
                    }
                    OutlinedButton(
                        onClick = onShareLink,
                        modifier = Modifier.weight(1f),
                    ) {
                        Text(stringResource(R.string.action_share_pay_link))
                    }
                }
            }
            if (canSettle) {
                Button(
                    onClick = onRecordManual,
                    enabled = !recordingManualPayment,
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    if (recordingManualPayment) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(18.dp),
                            strokeWidth = 2.dp,
                            color = MaterialTheme.colorScheme.onPrimary,
                        )
                    } else {
                        Text(stringResource(R.string.action_record_manual))
                    }
                }
            }
        }
    }
}

@Composable
private fun SubmissionCard(sub: SubmissionItem) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.surfaceContainerLow,
        ),
    ) {
        Column(
            modifier = Modifier.padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = "${money(sub.amountBdt)} · ${sub.provider}",
                    style = MaterialTheme.typography.titleSmall,
                )
                Pill(text = statusLabel(sub.status), color = statusColor(sub.status))
            }
            Text(
                text = "${stringResource(R.string.review_sender, sub.senderNumber)} · ${stringResource(R.string.review_trx, sub.transactionId)}",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            relativeTime(sub.createdAt)?.let { ago ->
                Text(
                    text = ago,
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            sub.reviewNote?.let { note ->
                Text(
                    text = note,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
    }
}

@Composable
private fun ManualPaymentCard(item: ManualPaymentItem) {
    val bdt = "%.2f".format(item.amountPoisha / 100.0)
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.surfaceContainerLow,
        ),
    ) {
        Column(
            modifier = Modifier.padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text(text = money(bdt), style = MaterialTheme.typography.titleSmall)
                relativeTime(item.createdAt)?.let { ago ->
                    Text(
                        text = ago,
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
            Text(
                text = item.description,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}

@Composable
private fun ManualPaymentDialog(
    initial: ManualPaymentPrefill,
    busy: Boolean,
    onDismiss: () -> Unit,
    onConfirm: (method: String, reference: String?, note: String?) -> Unit,
) {
    var method by remember(initial) { mutableStateOf(initial.method) }
    var reference by remember(initial) { mutableStateOf(initial.reference) }
    var note by remember(initial) { mutableStateOf(initial.note) }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(stringResource(R.string.manual_dialog_title)) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text(
                    text = stringResource(R.string.manual_dialog_method),
                    style = MaterialTheme.typography.labelMedium,
                )
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    MANUAL_METHODS.forEach { (key, labelRes) ->
                        FilterChip(
                            selected = method == key,
                            onClick = { method = key },
                            label = { Text(stringResource(labelRes)) },
                        )
                    }
                }
                OutlinedTextField(
                    value = reference,
                    onValueChange = { reference = it },
                    label = { Text(stringResource(R.string.manual_field_reference)) },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = note,
                    onValueChange = { note = it },
                    label = { Text(stringResource(R.string.manual_field_note)) },
                    maxLines = 3,
                    modifier = Modifier.fillMaxWidth(),
                )
            }
        },
        confirmButton = {
            TextButton(
                enabled = !busy,
                onClick = {
                    onConfirm(
                        method,
                        reference.trim().ifBlank { null },
                        note.trim().ifBlank { null },
                    )
                },
            ) {
                Text(stringResource(R.string.action_approve))
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text(stringResource(R.string.action_cancel))
            }
        },
    )
}

private fun copyText(context: Context, text: String) {
    val manager = context.getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager ?: return
    manager.setPrimaryClip(ClipData.newPlainText("Payment link", text))
}

private fun sharePaymentLink(context: Context, subject: String, text: String) {
    val intent = Intent(Intent.ACTION_SEND).apply {
        type = "text/plain"
        putExtra(Intent.EXTRA_SUBJECT, subject)
        putExtra(Intent.EXTRA_TEXT, text)
    }
    context.startActivity(Intent.createChooser(intent, subject))
}
