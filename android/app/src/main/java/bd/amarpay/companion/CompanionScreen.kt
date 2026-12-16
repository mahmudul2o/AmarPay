package bd.amarpay.companion

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.isSystemInDarkTheme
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
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import kotlinx.coroutines.delay
import java.math.BigDecimal
import java.text.DecimalFormat
import java.text.DecimalFormatSymbols
import java.text.SimpleDateFormat
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter
import java.util.Date
import java.util.Locale

private enum class AppSection { Invoices, Settings }

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun CompanionScreen(viewModel: MainViewModel) {
    val context = LocalContext.current
    var sectionIndex by rememberSaveable { mutableIntStateOf(0) }
    val section = AppSection.entries[sectionIndex]

    var canReceiveSms by remember {
        mutableStateOf(hasPermission(context, Manifest.permission.RECEIVE_SMS))
    }
    var canReadSms by remember {
        mutableStateOf(hasPermission(context, Manifest.permission.READ_SMS))
    }

    val permissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions(),
    ) {
        canReceiveSms = hasPermission(context, Manifest.permission.RECEIVE_SMS)
        canReadSms = hasPermission(context, Manifest.permission.READ_SMS)
    }

    LifecycleEventEffect(Lifecycle.Event.ON_RESUME) {
        canReceiveSms = hasPermission(context, Manifest.permission.RECEIVE_SMS)
        canReadSms = hasPermission(context, Manifest.permission.READ_SMS)
        viewModel.refresh()
    }

    val lifecycleOwner = LocalLifecycleOwner.current
    LaunchedEffect(section, lifecycleOwner) {
        lifecycleOwner.repeatOnLifecycle(Lifecycle.State.RESUMED) {
            while (true) {
                if (section == AppSection.Invoices) {
                    viewModel.loadOverview()
                    delay(15_000)
                } else {
                    viewModel.refreshStatus()
                    delay(3_000)
                }
            }
        }
    }

    val snackbarHostState = remember { SnackbarHostState() }
    LaunchedEffect(viewModel.notice) {
        val message = viewModel.notice ?: return@LaunchedEffect
        snackbarHostState.showSnackbar(message)
        viewModel.consumeNotice()
    }

    BackHandler(enabled = section == AppSection.Settings) {
        sectionIndex = AppSection.Invoices.ordinal
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = {
                    Text(
                        if (section == AppSection.Invoices) {
                            stringResource(R.string.app_name)
                        } else {
                            stringResource(R.string.action_settings)
                        },
                    )
                },
                navigationIcon = {
                    if (section == AppSection.Settings) {
                        IconButton(onClick = { sectionIndex = AppSection.Invoices.ordinal }) {
                            Icon(
                                Icons.AutoMirrored.Filled.ArrowBack,
                                contentDescription = stringResource(R.string.action_back),
                            )
                        }
                    }
                },
                actions = {
                    if (section == AppSection.Invoices) {
                        IconButton(onClick = { viewModel.loadOverview(showSpinner = true) }) {
                            Icon(
                                Icons.Filled.Refresh,
                                contentDescription = stringResource(R.string.action_refresh),
                            )
                        }
                        IconButton(onClick = { sectionIndex = AppSection.Settings.ordinal }) {
                            Icon(
                                Icons.Filled.Settings,
                                contentDescription = stringResource(R.string.action_settings),
                            )
                        }
                    }
                },
            )
        },
        snackbarHost = { SnackbarHost(snackbarHostState) },
    ) { padding ->
        Column(modifier = Modifier.fillMaxSize().padding(padding)) {
            if (section == AppSection.Invoices && viewModel.loadingOverview &&
                viewModel.overview != null
            ) {
                LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
            }

            key(section) {
                when (section) {
                    AppSection.Invoices -> InvoicesScreen(
                        viewModel = viewModel,
                        onOpenSettings = { sectionIndex = AppSection.Settings.ordinal },
                    )

                    AppSection.Settings -> SettingsScreen(
                        viewModel = viewModel,
                        canReceiveSms = canReceiveSms,
                        canReadSms = canReadSms,
                        onRequestPermissions = {
                            val permissions = buildList {
                                add(Manifest.permission.RECEIVE_SMS)
                                add(Manifest.permission.READ_SMS)
                                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                                    add(Manifest.permission.POST_NOTIFICATIONS)
                                }
                            }
                            permissionLauncher.launch(permissions.toTypedArray())
                        },
                    )
                }
            }
        }
    }
}

@Composable
private fun InvoicesScreen(viewModel: MainViewModel, onOpenSettings: () -> Unit) {
    if (!viewModel.isConfigured) {
        EmptyState(
            title = stringResource(R.string.setup_title),
            body = stringResource(R.string.setup_body),
            action = stringResource(R.string.setup_action),
            onAction = onOpenSettings,
        )
        return
    }

    if (viewModel.overview == null && viewModel.overviewError == null) {
        LoadingState()
        return
    }

    val overview = viewModel.overview
    if (overview == null) {
        ErrorState(
            message = viewModel.overviewError.orEmpty(),
            unauthorized = viewModel.unauthorized,
            onRetry = { viewModel.loadOverview(showSpinner = true) },
            onOpenSettings = onOpenSettings,
        )
        return
    }

    val reviews = overview.reviews
    val invoices = overview.invoices
    var pendingApproval by remember { mutableStateOf<ReviewItem?>(null) }

    pendingApproval?.let { item ->
        AlertDialog(
            onDismissRequest = { pendingApproval = null },
            title = { Text(stringResource(R.string.dialog_approve_title)) },
            text = {
                Text(
                    stringResource(
                        R.string.dialog_approve_body,
                        item.invoiceNumber,
                        money(item.amountBdt),
                        item.senderNumber.ifBlank { item.providerLabel },
                    ),
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        pendingApproval = null
                        viewModel.decide(item, approve = true)
                    },
                ) {
                    Text(stringResource(R.string.action_approve))
                }
            },
            dismissButton = {
                TextButton(onClick = { pendingApproval = null }) {
                    Text(stringResource(R.string.action_cancel))
                }
            },
        )
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 12.dp, bottom = 24.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item(key = "summary") {
            SummaryCard(overview = overview, lastLoadedAt = viewModel.lastLoadedAt)
        }

        if (viewModel.overviewError != null) {
            item(key = "error") {
                ErrorCard(
                    message = viewModel.overviewError.orEmpty(),
                    unauthorized = viewModel.unauthorized,
                    onRetry = { viewModel.loadOverview(showSpinner = true) },
                    onOpenSettings = onOpenSettings,
                )
            }
        }

        item(key = "reviews-header") {
            SectionHeader(
                title = stringResource(R.string.section_reviews),
                count = reviews.size,
            )
        }

        if (reviews.isEmpty()) {
            item(key = "reviews-empty") {
                HintRow(stringResource(R.string.reviews_empty))
            }
        } else {
            items(reviews, key = { "review-${it.submissionId}" }) { review ->
                ReviewCard(
                    review = review,
                    deciding = viewModel.decidingId == review.submissionId,
                    enabled = viewModel.decidingId == null,
                    onApprove = { pendingApproval = review },
                    onReject = { viewModel.decide(review, approve = false) },
                )
            }
        }

        item(key = "invoices-header") {
            SectionHeader(
                title = stringResource(R.string.section_invoices),
                count = invoices.size,
            )
        }

        if (invoices.isEmpty()) {
            item(key = "invoices-empty") {
                HintRow(stringResource(R.string.invoices_empty))
            }
        } else {
            items(invoices, key = { "invoice-${it.number}" }) { invoice ->
                InvoiceCard(invoice)
            }
        }
    }
}

@Composable
private fun SummaryCard(overview: Overview, lastLoadedAt: Long) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.primaryContainer,
        ),
    ) {
        Column(
            modifier = Modifier.padding(horizontal = 20.dp, vertical = 18.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Text(
                text = stringResource(R.string.dashboard_outstanding),
                style = MaterialTheme.typography.labelLarge,
                color = MaterialTheme.colorScheme.onPrimaryContainer,
            )
            Text(
                text = money(overview.outstandingBdt),
                style = MaterialTheme.typography.displaySmall,
                fontWeight = FontWeight.SemiBold,
                color = MaterialTheme.colorScheme.onPrimaryContainer,
            )

            Spacer(Modifier.height(4.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(18.dp)) {
                Stat(
                    value = overview.awaitingCount.toString(),
                    label = stringResource(R.string.dashboard_awaiting),
                )
                Stat(
                    value = overview.submittedCount.toString(),
                    label = stringResource(R.string.dashboard_to_verify),
                )
                Stat(
                    value = overview.paidCount.toString(),
                    label = stringResource(R.string.dashboard_paid),
                )
            }

            Text(
                text = if (lastLoadedAt == 0L) {
                    stringResource(R.string.dashboard_never_loaded)
                } else {
                    stringResource(
                        R.string.dashboard_updated,
                        relativeTime(Instant.ofEpochMilli(lastLoadedAt)).orEmpty(),
                    )
                },
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onPrimaryContainer.copy(alpha = 0.75f),
            )
        }
    }
}

@Composable
private fun Stat(value: String, label: String) {
    Column {
        Text(
            text = value,
            style = MaterialTheme.typography.titleMedium,
            fontWeight = FontWeight.SemiBold,
            color = MaterialTheme.colorScheme.onPrimaryContainer,
        )
        Text(
            text = label,
            style = MaterialTheme.typography.labelSmall,
            color = MaterialTheme.colorScheme.onPrimaryContainer.copy(alpha = 0.8f),
        )
    }
}

@Composable
private fun ReviewCard(
    review: ReviewItem,
    deciding: Boolean,
    enabled: Boolean,
    onApprove: () -> Unit,
    onReject: () -> Unit,
) {
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.Top,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = money(review.amountBdt),
                        style = MaterialTheme.typography.headlineSmall,
                        fontWeight = FontWeight.SemiBold,
                    )
                    Text(
                        text = listOfNotNull(
                            review.clientName.ifBlank { null },
                            review.invoiceNumber.ifBlank { null },
                        ).joinToString(" · "),
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                Pill(text = review.providerLabel, color = MaterialTheme.colorScheme.primary)
            }

            Text(
                text = stringResource(R.string.review_sender, review.senderNumber),
                style = MaterialTheme.typography.bodyMedium,
            )
            Text(
                text = stringResource(R.string.review_trx, review.transactionId),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )

            relativeTime(review.submittedAt)?.let { ago ->
                Text(
                    text = ago,
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }

            review.note?.let { note ->
                Text(
                    text = stringResource(R.string.review_note, note),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.error,
                )
            }

            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Button(
                    onClick = onApprove,
                    enabled = enabled,
                    modifier = Modifier.weight(1f),
                ) {
                    if (deciding) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(18.dp),
                            strokeWidth = 2.dp,
                            color = MaterialTheme.colorScheme.onPrimary,
                        )
                    } else {
                        Icon(
                            Icons.Filled.Check,
                            contentDescription = null,
                            modifier = Modifier.size(18.dp),
                        )
                        Spacer(Modifier.size(8.dp))
                        Text(stringResource(R.string.action_approve))
                    }
                }
                OutlinedButton(
                    onClick = onReject,
                    enabled = enabled,
                    modifier = Modifier.weight(1f),
                ) {
                    Icon(
                        Icons.Filled.Close,
                        contentDescription = null,
                        modifier = Modifier.size(18.dp),
                    )
                    Spacer(Modifier.size(8.dp))
                    Text(stringResource(R.string.action_reject))
                }
            }
        }
    }
}

@Composable
private fun InvoiceCard(invoice: InvoiceSummary) {
    val accent = statusColor(invoice.status)
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.surfaceContainerLow,
        ),
    ) {
        Column(
            modifier = Modifier.padding(horizontal = 16.dp, vertical = 14.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.Top,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = invoice.clientName,
                        style = MaterialTheme.typography.titleMedium,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Text(
                        text = invoice.number,
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                Text(
                    text = money(invoice.amountBdt),
                    style = MaterialTheme.typography.titleMedium,
                    fontWeight = FontWeight.SemiBold,
                )
            }

            if (invoice.description.isNotBlank()) {
                Text(
                    text = invoice.description,
                    style = MaterialTheme.typography.bodySmall,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }

            Spacer(Modifier.height(6.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Pill(text = statusLabel(invoice.status), color = accent)
                Text(
                    text = invoice.dueDate?.let {
                        stringResource(R.string.invoice_due, formatDate(it))
                    } ?: stringResource(R.string.invoice_no_due),
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
    }
}

@Composable
private fun Pill(text: String, color: Color) {
    Surface(
        shape = CircleShape,
        color = color.copy(alpha = 0.14f),
        contentColor = color,
    ) {
        Text(
            text = text,
            style = MaterialTheme.typography.labelSmall,
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
        )
    }
}

@Composable
private fun SectionHeader(title: String, count: Int) {
    Row(
        modifier = Modifier.fillMaxWidth().padding(top = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Text(
            text = title,
            style = MaterialTheme.typography.titleSmall,
            color = MaterialTheme.colorScheme.primary,
            modifier = Modifier.weight(1f),
        )
        if (count > 0) {
            Text(
                text = count.toString(),
                style = MaterialTheme.typography.labelMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}

@Composable
private fun HintRow(text: String) {
    Text(
        text = text,
        style = MaterialTheme.typography.bodySmall,
        color = MaterialTheme.colorScheme.onSurfaceVariant,
        modifier = Modifier.padding(bottom = 4.dp),
    )
}

@Composable
private fun ErrorCard(
    message: String,
    unauthorized: Boolean,
    onRetry: () -> Unit,
    onOpenSettings: () -> Unit,
) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.errorContainer,
        ),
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
                    Icons.Filled.Warning,
                    contentDescription = null,
                    tint = MaterialTheme.colorScheme.onErrorContainer,
                )
                Text(
                    text = if (unauthorized) {
                        stringResource(R.string.unauthorized_title)
                    } else {
                        stringResource(R.string.error_refresh_title)
                    },
                    style = MaterialTheme.typography.titleSmall,
                    color = MaterialTheme.colorScheme.onErrorContainer,
                )
            }

            Text(
                text = if (unauthorized) {
                    stringResource(R.string.unauthorized_body)
                } else {
                    message.ifBlank { stringResource(R.string.offline_notice) }
                },
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onErrorContainer,
            )

            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                TextButton(onClick = onRetry) {
                    Text(stringResource(R.string.action_retry))
                }
                TextButton(onClick = onOpenSettings) {
                    Text(stringResource(R.string.action_settings))
                }
            }
        }
    }
}

@Composable
private fun ErrorState(
    message: String,
    unauthorized: Boolean,
    onRetry: () -> Unit,
    onOpenSettings: () -> Unit,
) {
    Column(
        modifier = Modifier.fillMaxSize().padding(24.dp),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Icon(
            Icons.Filled.Warning,
            contentDescription = null,
            tint = MaterialTheme.colorScheme.error,
            modifier = Modifier.size(40.dp),
        )
        Spacer(Modifier.height(12.dp))
        Text(
            text = if (unauthorized) {
                stringResource(R.string.unauthorized_title)
            } else {
                stringResource(R.string.error_refresh_title)
            },
            style = MaterialTheme.typography.titleMedium,
        )
        Spacer(Modifier.height(6.dp))
        Text(
            text = if (unauthorized) {
                stringResource(R.string.unauthorized_body)
            } else {
                message.ifBlank { stringResource(R.string.offline_notice) }
            },
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        Spacer(Modifier.height(20.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Button(onClick = onRetry) {
                Text(stringResource(R.string.action_retry))
            }
            OutlinedButton(onClick = onOpenSettings) {
                Text(stringResource(R.string.action_settings))
            }
        }
    }
}

@Composable
private fun LoadingState() {
    Column(
        modifier = Modifier.fillMaxSize().padding(24.dp),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        CircularProgressIndicator()
        Spacer(Modifier.height(16.dp))
        Text(
            text = stringResource(R.string.loading_invoices),
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

@Composable
private fun EmptyState(title: String, body: String, action: String, onAction: () -> Unit) {
    Column(
        modifier = Modifier.fillMaxSize().padding(24.dp),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Text(
            text = title,
            style = MaterialTheme.typography.titleLarge,
        )
        Spacer(Modifier.height(8.dp))
        Text(
            text = body,
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        Spacer(Modifier.height(20.dp))
        Button(onClick = onAction) {
            Text(action)
        }
    }
}

@Composable
private fun statusLabel(status: String): String = when (status) {
    "draft" -> stringResource(R.string.status_draft)
    "sent" -> stringResource(R.string.status_sent)
    "awaiting_payment" -> stringResource(R.string.status_awaiting_payment)
    "payment_submitted" -> stringResource(R.string.status_payment_submitted)
    "pending_review" -> stringResource(R.string.status_pending_review)
    "paid" -> stringResource(R.string.status_paid)
    "overdue" -> stringResource(R.string.status_overdue)
    "cancelled" -> stringResource(R.string.status_cancelled)
    else -> status.replace('_', ' ')
}

@Composable
private fun statusColor(status: String): Color {
    val amber = if (isSystemInDarkTheme()) Color(0xFFFFB74D) else Color(0xFF8A5300)
    return when (status) {
        "paid" -> MaterialTheme.colorScheme.primary
        "awaiting_payment", "sent" -> MaterialTheme.colorScheme.secondary
        "payment_submitted", "pending_review" -> amber
        "overdue" -> MaterialTheme.colorScheme.error
        else -> MaterialTheme.colorScheme.onSurfaceVariant
    }
}

private fun money(amount: String): String {
    val value = amount.toBigDecimalOrNull() ?: BigDecimal.ZERO
    return "৳ " + MONEY_FORMAT.format(value)
}

private fun formatDate(isoDate: String): String =
    runCatching {
        LocalDate.parse(isoDate)
            .format(DateTimeFormatter.ofPattern("d MMM yyyy", Locale.getDefault()))
    }.getOrDefault(isoDate)

@Composable
internal fun relativeTime(iso: String?): String? = relativeTime(parseInstant(iso))

@Composable
internal fun relativeTime(instant: Instant?): String? {
    if (instant == null) return null
    val minutes = Duration.between(instant, Instant.now()).toMinutes()
    return when {
        minutes < 1 -> stringResource(R.string.time_just_now)
        minutes < 60 -> stringResource(R.string.time_minutes_ago, minutes.toInt())
        minutes < 24 * 60 -> stringResource(R.string.time_hours_ago, (minutes / 60).toInt())
        else -> absoluteDate(instant)
    }
}

private fun absoluteDate(instant: Instant): String =
    SimpleDateFormat("d MMM, HH:mm", Locale.getDefault()).format(Date.from(instant))

internal fun parseInstant(iso: String?): Instant? {
    if (iso.isNullOrBlank()) return null
    return runCatching { OffsetDateTime.parse(iso).toInstant() }
        .recoverCatching { Instant.parse(iso) }
        .getOrNull()
}

private fun hasPermission(context: Context, permission: String): Boolean =
    ContextCompat.checkSelfPermission(context, permission) == PackageManager.PERMISSION_GRANTED

private val MONEY_FORMAT = DecimalFormat("#,##0.00", DecimalFormatSymbols(Locale.US))
