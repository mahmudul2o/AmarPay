package bd.amarpay.companion

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FloatingActionButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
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
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import androidx.core.app.NotificationManagerCompat
import kotlinx.coroutines.delay
import java.text.SimpleDateFormat
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter
import java.util.Date
import java.util.Locale

private enum class AppSection { Invoices, Settings }

private data class PendingDecision(
    val review: ReviewItem,
    val approve: Boolean,
)

private val INVOICE_FILTERS = listOf(
    "all" to R.string.filter_all,
    "open" to R.string.filter_open,
    "paid" to R.string.filter_paid,
)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun CompanionScreen(viewModel: MainViewModel) {
    val context = LocalContext.current
    var sectionIndex by rememberSaveable { mutableIntStateOf(0) }
    val section = AppSection.entries[sectionIndex]
    val selectedInvoice = viewModel.selectedInvoiceNumber
    var showCreateInvoice by remember { mutableStateOf(false) }

    var canReceiveSms by remember {
        mutableStateOf(hasPermission(context, Manifest.permission.RECEIVE_SMS))
    }
    var canReadSms by remember {
        mutableStateOf(hasPermission(context, Manifest.permission.READ_SMS))
    }
    var canPostNotifications by remember {
        mutableStateOf(notificationsEnabled(context))
    }

    val smsPermissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions(),
    ) {
        canReceiveSms = hasPermission(context, Manifest.permission.RECEIVE_SMS)
        canReadSms = hasPermission(context, Manifest.permission.READ_SMS)
    }
    val notificationPermissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission(),
    ) {
        canPostNotifications = notificationsEnabled(context)
    }

    LifecycleEventEffect(Lifecycle.Event.ON_RESUME) {
        canReceiveSms = hasPermission(context, Manifest.permission.RECEIVE_SMS)
        canReadSms = hasPermission(context, Manifest.permission.READ_SMS)
        canPostNotifications = notificationsEnabled(context)
        viewModel.refresh()
    }

    val gateSensitiveAction = rememberSensitiveActionGate(viewModel.requireConfirmation)
    val requestNotificationPermission = {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            notificationPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        } else {
            canPostNotifications = notificationsEnabled(context)
        }
    }

    val lifecycleOwner = LocalLifecycleOwner.current
    LaunchedEffect(section, selectedInvoice, lifecycleOwner) {
        lifecycleOwner.repeatOnLifecycle(Lifecycle.State.RESUMED) {
            while (true) {
                if (section == AppSection.Invoices && selectedInvoice == null) {
                    viewModel.loadOverview()
                    delay(15_000)
                } else if (section == AppSection.Settings) {
                    viewModel.refreshStatus()
                    delay(3_000)
                } else {
                    delay(15_000)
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

    BackHandler(enabled = section == AppSection.Settings || selectedInvoice != null) {
        if (section == AppSection.Settings) {
            sectionIndex = AppSection.Invoices.ordinal
        } else {
            viewModel.closeInvoice()
        }
    }

    if (showCreateInvoice) {
        CreateInvoiceDialog(
            busy = viewModel.creatingInvoice,
            onDismiss = { showCreateInvoice = false },
            onCreate = { clientName, description, amount, phone, email, dueDate, redirectUrl, notes ->
                viewModel.createInvoice(
                    clientName = clientName,
                    description = description,
                    amount = amount,
                    clientPhone = phone,
                    clientEmail = email,
                    dueDate = dueDate,
                    redirectUrl = redirectUrl,
                    notes = notes,
                ) { created ->
                    showCreateInvoice = false
                    viewModel.openInvoice(created.number)
                }
            },
        )
    }

    viewModel.pendingPairing?.let { config ->
        PairingConfirmDialog(
            config = config,
            currentServer = viewModel.serverUrl.trim().trimEnd('/'),
            queuedCount = viewModel.pendingCount,
            busy = viewModel.confirmingPairing,
            onDismiss = viewModel::cancelPendingPairing,
            onConfirm = viewModel::confirmPendingPairing,
        )
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = {
                    Text(
                        when {
                            section == AppSection.Settings -> stringResource(R.string.action_settings)
                            selectedInvoice != null -> selectedInvoice
                            else -> stringResource(R.string.app_name)
                        },
                    )
                },
                navigationIcon = {
                    if (section == AppSection.Settings || selectedInvoice != null) {
                        IconButton(
                            onClick = {
                                if (section == AppSection.Settings) {
                                    sectionIndex = AppSection.Invoices.ordinal
                                } else {
                                    viewModel.closeInvoice()
                                }
                            },
                        ) {
                            Icon(
                                Icons.AutoMirrored.Filled.ArrowBack,
                                contentDescription = stringResource(R.string.action_back),
                            )
                        }
                    }
                },
                actions = {
                    TextButton(
                        onClick = {
                            AppLocale.toggle(context)
                            (context as? Activity)?.recreate()
                        },
                    ) {
                        Text(
                            if (AppLocale.current(context) == AppLocale.BANGLA) "EN" else "বাং",
                        )
                    }
                    if (section == AppSection.Invoices) {
                        IconButton(
                            onClick = {
                                if (selectedInvoice != null) {
                                    viewModel.openInvoice(selectedInvoice)
                                } else {
                                    viewModel.loadOverview(showSpinner = true)
                                }
                            },
                        ) {
                            Icon(
                                Icons.Filled.Refresh,
                                contentDescription = stringResource(R.string.action_refresh),
                            )
                        }
                        if (selectedInvoice == null) {
                            IconButton(onClick = { sectionIndex = AppSection.Settings.ordinal }) {
                                Icon(
                                    Icons.Filled.Settings,
                                    contentDescription = stringResource(R.string.action_settings),
                                )
                            }
                        }
                    }
                },
            )
        },
        floatingActionButton = {
            if (section == AppSection.Invoices && selectedInvoice == null && viewModel.isConfigured) {
                FloatingActionButton(onClick = { showCreateInvoice = true }) {
                    Icon(
                        Icons.Filled.Add,
                        contentDescription = stringResource(R.string.action_new_invoice),
                    )
                }
            }
        },
        snackbarHost = { SnackbarHost(snackbarHostState) },
    ) { padding ->
        Column(modifier = Modifier.fillMaxSize().padding(padding)) {
            if (section == AppSection.Invoices && selectedInvoice == null &&
                viewModel.loadingOverview && viewModel.overview != null
            ) {
                LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
            }

            key(section, selectedInvoice) {
                when {
                    section == AppSection.Settings -> SettingsScreen(
                        viewModel = viewModel,
                        canReceiveSms = canReceiveSms,
                        canReadSms = canReadSms,
                        canPostNotifications = canPostNotifications,
                        onRequestSmsPermissions = {
                            smsPermissionLauncher.launch(
                                arrayOf(
                                    Manifest.permission.RECEIVE_SMS,
                                    Manifest.permission.READ_SMS,
                                ),
                            )
                        },
                        onRequestNotificationPermission = requestNotificationPermission,
                    )

                    selectedInvoice != null -> InvoiceDetailScreen(
                        viewModel = viewModel,
                        invoiceNumber = selectedInvoice,
                        gateSensitiveAction = gateSensitiveAction,
                        onOpenSettings = {
                            viewModel.closeInvoice()
                            sectionIndex = AppSection.Settings.ordinal
                        },
                    )

                    else -> InvoicesScreen(
                        viewModel = viewModel,
                        gateSensitiveAction = gateSensitiveAction,
                        canPostNotifications = canPostNotifications,
                        onRequestNotificationPermission = requestNotificationPermission,
                        onOpenInvoice = { viewModel.openInvoice(it) },
                        onOpenSettings = { sectionIndex = AppSection.Settings.ordinal },
                    )
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun InvoicesScreen(
    viewModel: MainViewModel,
    gateSensitiveAction: (() -> Unit) -> Unit,
    canPostNotifications: Boolean,
    onRequestNotificationPermission: () -> Unit,
    onOpenInvoice: (String) -> Unit,
    onOpenSettings: () -> Unit,
) {
    if (!viewModel.isConfigured) {
        val launchQrScanner = rememberQrPairingLauncher(viewModel)
        EmptyState(
            title = stringResource(R.string.setup_title),
            body = stringResource(R.string.setup_body),
            action = stringResource(R.string.setup_action),
            onAction = launchQrScanner,
            secondaryAction = stringResource(R.string.action_manual_setup),
            onSecondaryAction = onOpenSettings,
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
    val unmatched = overview.unmatched
    val filteredInvoices = overview.invoices.filter {
        InvoiceFilter.matches(it, viewModel.searchQuery)
    }
    var pendingDecision by remember { mutableStateOf<PendingDecision?>(null) }
    var linkingEvent by remember { mutableStateOf<SmsEventItem?>(null) }

    pendingDecision?.let { pending ->
        ReviewDecisionDialog(
            pending = pending,
            onDismiss = { pendingDecision = null },
            onConfirm = { note ->
                pendingDecision = null
                gateSensitiveAction {
                    viewModel.decide(pending.review, approve = pending.approve, note = note)
                }
            },
        )
    }

    linkingEvent?.let { event ->
        AssignUnmatchedDialog(
            event = event,
            openInvoices = InvoiceFilter.openInvoices(overview.invoices),
            onDismiss = { linkingEvent = null },
            onPick = { invoice ->
                linkingEvent = null
                viewModel.openInvoice(
                    invoice.number,
                    ManualPaymentPrefill(
                        method = "wallet",
                        reference = event.transactionId.orEmpty(),
                    ),
                )
            },
        )
    }

    PullToRefreshBox(
        isRefreshing = viewModel.loadingOverview,
        onRefresh = { viewModel.loadOverview(showSpinner = true) },
        modifier = Modifier.fillMaxSize(),
    ) {
    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 12.dp, bottom = 84.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item(key = "summary") {
            SummaryCard(
                overview = overview,
                lastLoadedAt = viewModel.lastLoadedAt,
                showingCached = viewModel.showingCachedOverview,
            )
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

        if (!canPostNotifications) {
            item(key = "notification-onboarding") {
                NotificationOnboardingCard(
                    onAllow = onRequestNotificationPermission,
                    onOpenSettings = { openNotificationSettings(viewModel.getApplication()) },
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
                    onOpen = {
                        if (review.invoiceNumber.isNotBlank()) {
                            onOpenInvoice(review.invoiceNumber)
                        }
                    },
                    onApprove = { pendingDecision = PendingDecision(review, approve = true) },
                    onReject = { pendingDecision = PendingDecision(review, approve = false) },
                )
            }
        }

        if (unmatched.isNotEmpty()) {
            item(key = "unmatched-header") {
                SectionHeader(
                    title = stringResource(R.string.section_unmatched),
                    count = overview.summary.unmatchedCount,
                )
            }
            items(unmatched, key = { "unmatched-${it.eventId}" }) { event ->
                SmsEventCard(
                    event = event,
                    hint = stringResource(R.string.unmatched_tap_hint),
                    onClick = { linkingEvent = event },
                )
            }
        }

        item(key = "invoices-header") {
            SectionHeader(
                title = stringResource(R.string.section_invoices),
                count = filteredInvoices.size,
            )
        }

        item(key = "invoice-search") {
            OutlinedTextField(
                value = viewModel.searchQuery,
                onValueChange = viewModel::updateSearchQuery,
                placeholder = { Text(stringResource(R.string.search_invoices_hint)) },
                leadingIcon = { Icon(Icons.Filled.Search, contentDescription = null) },
                trailingIcon = {
                    if (viewModel.searchQuery.isNotEmpty()) {
                        IconButton(onClick = { viewModel.updateSearchQuery("") }) {
                            Icon(
                                Icons.Filled.Close,
                                contentDescription = stringResource(R.string.action_clear),
                            )
                        }
                    }
                },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )
        }

        item(key = "invoice-filters") {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                INVOICE_FILTERS.forEach { (key, labelRes) ->
                    FilterChip(
                        selected = viewModel.invoiceFilter == key,
                        onClick = { viewModel.setFilter(key) },
                        label = { Text(stringResource(labelRes)) },
                    )
                }
            }
        }

        if (filteredInvoices.isEmpty()) {
            item(key = "invoices-empty") {
                HintRow(
                    if (viewModel.searchQuery.isNotBlank()) {
                        stringResource(R.string.invoices_search_empty, viewModel.searchQuery.trim())
                    } else {
                        stringResource(R.string.invoices_empty)
                    },
                )
            }
        } else {
            items(filteredInvoices, key = { "invoice-${it.number}" }) { invoice ->
                InvoiceCard(invoice = invoice, onClick = { onOpenInvoice(invoice.number) })
            }
        }

        if (overview.hasMore) {
            item(key = "load-more") {
                OutlinedButton(
                    onClick = { viewModel.loadMoreInvoices() },
                    enabled = !viewModel.loadingMore,
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    if (viewModel.loadingMore) {
                        CircularProgressIndicator(modifier = Modifier.size(18.dp), strokeWidth = 2.dp)
                    } else {
                        Text(stringResource(R.string.action_load_more))
                    }
                }
            }
        }
    }
    }
}

@Composable
private fun ReviewDecisionDialog(
    pending: PendingDecision,
    onDismiss: () -> Unit,
    onConfirm: (note: String?) -> Unit,
) {
    var note by remember(pending) { mutableStateOf("") }
    val item = pending.review
    AlertDialog(
        onDismissRequest = onDismiss,
        title = {
            Text(
                stringResource(
                    if (pending.approve) R.string.dialog_approve_title else R.string.dialog_reject_title,
                ),
            )
        },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text(
                    if (pending.approve) {
                        stringResource(
                            R.string.dialog_approve_body,
                            item.invoiceNumber,
                            money(item.amountBdt),
                            item.senderNumber.ifBlank { item.providerLabel },
                        )
                    } else {
                        stringResource(
                            R.string.dialog_reject_body,
                            item.invoiceNumber,
                            money(item.amountBdt),
                        )
                    },
                )
                OutlinedTextField(
                    value = note,
                    onValueChange = { note = it },
                    label = { Text(stringResource(R.string.field_decision_note)) },
                    maxLines = 3,
                    modifier = Modifier.fillMaxWidth(),
                )
            }
        },
        confirmButton = {
            TextButton(onClick = { onConfirm(note.trim().ifBlank { null }) }) {
                Text(
                    stringResource(
                        if (pending.approve) R.string.action_approve else R.string.action_reject,
                    ),
                )
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text(stringResource(R.string.action_cancel))
            }
        },
    )
}

@Composable
private fun AssignUnmatchedDialog(
    event: SmsEventItem,
    openInvoices: List<InvoiceSummary>,
    onDismiss: () -> Unit,
    onPick: (InvoiceSummary) -> Unit,
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(stringResource(R.string.assign_sms_title)) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                val summary = listOfNotNull(
                    event.amountBdt?.let { money(it) },
                    event.transactionId?.let { "TrxID $it" },
                ).joinToString(" · ")
                if (summary.isNotBlank()) {
                    Text(
                        text = summary,
                        style = MaterialTheme.typography.bodyMedium,
                        fontWeight = FontWeight.Medium,
                    )
                }
                if (openInvoices.isEmpty()) {
                    Text(
                        text = stringResource(R.string.assign_sms_empty),
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                } else {
                    openInvoices.take(8).forEach { invoice ->
                        Card(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable { onPick(invoice) },
                            colors = CardDefaults.cardColors(
                                containerColor = MaterialTheme.colorScheme.surfaceContainerLow,
                            ),
                        ) {
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(horizontal = 12.dp, vertical = 10.dp),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Column(modifier = Modifier.weight(1f)) {
                                    Text(
                                        text = invoice.clientName,
                                        style = MaterialTheme.typography.titleSmall,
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
                                    style = MaterialTheme.typography.titleSmall,
                                    fontWeight = FontWeight.SemiBold,
                                )
                            }
                        }
                    }
                }
            }
        },
        confirmButton = {},
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text(stringResource(R.string.action_cancel))
            }
        },
    )
}

@Composable
private fun CreateInvoiceDialog(
    busy: Boolean,
    onDismiss: () -> Unit,
    onCreate: (
        clientName: String,
        description: String,
        amount: String,
        phone: String?,
        email: String?,
        dueDate: String?,
        redirectUrl: String?,
        notes: String?,
    ) -> Unit,
) {
    var clientName by remember { mutableStateOf("") }
    var description by remember { mutableStateOf("") }
    var amount by remember { mutableStateOf("") }
    var phone by remember { mutableStateOf("") }
    var email by remember { mutableStateOf("") }
    var dueDate by remember { mutableStateOf("") }
    var redirectUrl by remember { mutableStateOf("") }
    var notes by remember { mutableStateOf("") }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(stringResource(R.string.create_invoice_title)) },
        text = {
            Column(
                modifier = Modifier.verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                OutlinedTextField(
                    value = clientName,
                    onValueChange = { clientName = it },
                    label = { Text(stringResource(R.string.field_client_name)) },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = description,
                    onValueChange = { description = it },
                    label = { Text(stringResource(R.string.field_description)) },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = amount,
                    onValueChange = { amount = it },
                    label = { Text(stringResource(R.string.field_amount_bdt)) },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = phone,
                    onValueChange = { phone = it },
                    label = { Text(stringResource(R.string.field_client_phone)) },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Phone),
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = email,
                    onValueChange = { email = it },
                    label = { Text(stringResource(R.string.field_client_email)) },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email),
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = dueDate,
                    onValueChange = { dueDate = it },
                    label = { Text(stringResource(R.string.field_due_date)) },
                    placeholder = { Text("YYYY-MM-DD") },
                    supportingText = { Text(stringResource(R.string.field_due_date_hint)) },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = redirectUrl,
                    onValueChange = { redirectUrl = it },
                    label = { Text(stringResource(R.string.field_redirect_url)) },
                    placeholder = { Text("https://example.com/thank-you") },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = notes,
                    onValueChange = { notes = it },
                    label = { Text(stringResource(R.string.field_notes)) },
                    maxLines = 3,
                    modifier = Modifier.fillMaxWidth(),
                )
            }
        },
        confirmButton = {
            TextButton(
                enabled = !busy,
                onClick = {
                    onCreate(
                        clientName,
                        description,
                        amount,
                        phone.trim().ifBlank { null },
                        email.trim().ifBlank { null },
                        dueDate.trim().ifBlank { null },
                        redirectUrl.trim().ifBlank { null },
                        notes.trim().ifBlank { null },
                    )
                },
            ) {
                Text(stringResource(R.string.action_create))
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text(stringResource(R.string.action_cancel))
            }
        },
    )
}

@Composable
private fun PairingConfirmDialog(
    config: PairingConfig,
    currentServer: String,
    queuedCount: Int,
    busy: Boolean,
    onDismiss: () -> Unit,
    onConfirm: () -> Unit,
) {
    val newServer = config.serverUrl.trim().trimEnd('/')
    val host = runCatching { java.net.URI(newServer).host }.getOrNull() ?: newServer
    val switching = currentServer.isNotBlank() && currentServer != newServer
    AlertDialog(
        onDismissRequest = { if (!busy) onDismiss() },
        title = { Text(stringResource(R.string.pairing_confirm_title)) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(
                    text = stringResource(R.string.pairing_confirm_body, host, newServer),
                    style = MaterialTheme.typography.bodyMedium,
                )
                if (config.usesOneTimeCode) {
                    Text(
                        text = stringResource(R.string.pairing_confirm_code),
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                if (switching) {
                    Text(
                        text = if (queuedCount > 0) {
                            stringResource(R.string.pairing_confirm_switch_clear, queuedCount)
                        } else {
                            stringResource(R.string.pairing_confirm_switch)
                        },
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.error,
                    )
                }
            }
        },
        confirmButton = {
            TextButton(onClick = onConfirm, enabled = !busy) {
                if (busy) {
                    CircularProgressIndicator(modifier = Modifier.size(18.dp), strokeWidth = 2.dp)
                } else {
                    Text(stringResource(R.string.action_connect))
                }
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss, enabled = !busy) {
                Text(stringResource(R.string.action_cancel))
            }
        },
    )
}

@Composable
private fun NotificationOnboardingCard(
    onAllow: () -> Unit,
    onOpenSettings: () -> Unit,
) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.tertiaryContainer,
        ),
    ) {
        Column(
            modifier = Modifier.padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Icon(
                    Icons.Filled.Warning,
                    contentDescription = null,
                    tint = MaterialTheme.colorScheme.onTertiaryContainer,
                )
                Text(
                    text = stringResource(R.string.status_notifications_missing),
                    style = MaterialTheme.typography.titleSmall,
                    color = MaterialTheme.colorScheme.onTertiaryContainer,
                )
            }
            Text(
                text = stringResource(R.string.notifications_help),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onTertiaryContainer,
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(
                    onClick = onAllow,
                    modifier = Modifier.weight(1f),
                ) {
                    Text(stringResource(R.string.action_allow_notifications))
                }
                OutlinedButton(
                    onClick = onOpenSettings,
                    modifier = Modifier.weight(1f),
                ) {
                    Text(stringResource(R.string.action_open_settings))
                }
            }
        }
    }
}

@Composable
private fun SummaryCard(overview: Overview, lastLoadedAt: Long, showingCached: Boolean) {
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
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Stat(
                    value = money(overview.summary.collectedTodayBdt),
                    label = stringResource(R.string.dashboard_collected_today),
                )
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

            if (overview.summary.unmatchedCount > 0) {
                Text(
                    text = "${stringResource(R.string.dashboard_unmatched)}: ${overview.summary.unmatchedCount}",
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.onPrimaryContainer,
                )
            }

            Text(
                text = if (lastLoadedAt == 0L) {
                    stringResource(R.string.dashboard_never_loaded)
                } else {
                    stringResource(
                        if (showingCached) R.string.dashboard_cached else R.string.dashboard_updated,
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
    onOpen: () -> Unit,
    onApprove: () -> Unit,
    onReject: () -> Unit,
) {
    Card(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onOpen),
    ) {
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

            review.evidence?.let { evidence ->
                EvidenceBlock(evidence)
            }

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
private fun EvidenceBlock(evidence: ReviewEvidence) {
    Surface(
        shape = MaterialTheme.shapes.small,
        color = MaterialTheme.colorScheme.surfaceContainerHigh,
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(
            modifier = Modifier.padding(10.dp),
            verticalArrangement = Arrangement.spacedBy(3.dp),
        ) {
            val sms = evidence.sms
            if (evidence.smsFound && sms != null) {
                Text(
                    text = stringResource(
                        R.string.evidence_sms_matched,
                        sms.amountBdt?.let { money(it) } ?: "—",
                        sms.transactionId ?: "—",
                    ),
                    style = MaterialTheme.typography.bodySmall,
                    fontWeight = FontWeight.Medium,
                )
                sms.senderNumber?.let { sender ->
                    Text(
                        text = stringResource(R.string.review_sender, sender),
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                relativeTime(sms.receivedAt)?.let { ago ->
                    Text(
                        text = ago,
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                val balanceText = when {
                    sms.balanceBeforeBdt != null && sms.balanceBdt != null ->
                        stringResource(
                            R.string.evidence_balance_change,
                            money(sms.balanceBeforeBdt),
                            money(sms.balanceBdt),
                        )
                    sms.balanceBdt != null ->
                        stringResource(R.string.evidence_balance_only, money(sms.balanceBdt))
                    else -> null
                }
                if (balanceText != null) {
                    Text(
                        text = balanceText,
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                if (evidence.senderMatches == false && !sms.senderNumber.isNullOrBlank()) {
                    Text(
                        text = stringResource(R.string.evidence_sender_mismatch, sms.senderNumber),
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.error,
                    )
                }
            } else {
                Text(
                    text = stringResource(R.string.evidence_sms_missing),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.error,
                )
            }

            if (evidence.balanceMismatch) {
                val reason = evidence.balanceReason?.takeIf { it.isNotBlank() }
                    ?: stringResource(R.string.evidence_balance_mismatch)
                Text(
                    text = reason,
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.error,
                    fontWeight = FontWeight.Medium,
                )
                if (evidence.currentBalanceBdt != null || evidence.targetBalanceBdt != null) {
                    Text(
                        text = stringResource(
                            R.string.evidence_balance_target,
                            evidence.currentBalanceBdt?.let { money(it) } ?: "—",
                            evidence.targetBalanceBdt?.let { money(it) } ?: "—",
                        ),
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.error,
                    )
                }
            }

            evidence.amountDifferenceBdt?.let { diff ->
                Text(
                    text = stringResource(R.string.evidence_amount_diff, money(diff)),
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.error,
                )
            }
        }
    }
}

@Composable
internal fun SmsEventCard(
    event: SmsEventItem,
    hint: String? = null,
    onClick: (() -> Unit)? = null,
) {
    val cardModifier = if (onClick != null) {
        Modifier.fillMaxWidth().clickable(onClick = onClick)
    } else {
        Modifier.fillMaxWidth()
    }
    Card(
        modifier = cardModifier,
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
                    text = event.amountBdt?.let { money(it) } ?: event.senderId,
                    style = MaterialTheme.typography.titleSmall,
                    fontWeight = FontWeight.SemiBold,
                )
                Pill(text = event.providerLabel, color = MaterialTheme.colorScheme.secondary)
            }

            val meta = listOfNotNull(
                event.transactionId?.let { stringResource(R.string.review_trx, it) },
                event.senderNumber?.let { stringResource(R.string.review_sender, it) },
            ).joinToString(" · ")
            if (meta.isNotBlank()) {
                Text(
                    text = meta,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }

            val balanceText = when {
                event.balanceBeforeBdt != null && event.balanceBdt != null ->
                    stringResource(
                        R.string.evidence_balance_change,
                        money(event.balanceBeforeBdt),
                        money(event.balanceBdt),
                    )
                event.balanceBdt != null ->
                    stringResource(R.string.evidence_balance_only, money(event.balanceBdt))
                else -> null
            }
            if (balanceText != null) {
                Text(
                    text = balanceText,
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }

            event.matchNote?.let { note ->
                Text(
                    text = note,
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }

            relativeTime(event.receivedAt)?.let { ago ->
                Text(
                    text = ago,
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }

            if (hint != null) {
                Text(
                    text = hint,
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.primary,
                )
            }
        }
    }
}

@Composable
private fun InvoiceCard(invoice: InvoiceSummary, onClick: () -> Unit) {
    val accent = statusColor(invoice.status)
    Card(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick),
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
            expiryText(invoice)?.let { text ->
                Text(
                    text = text,
                    style = MaterialTheme.typography.labelSmall,
                    color = if (isExpiringSoon(invoice)) {
                        MaterialTheme.colorScheme.error
                    } else {
                        MaterialTheme.colorScheme.onSurfaceVariant
                    },
                )
            }
        }
    }
}

@Composable
internal fun Pill(text: String, color: Color) {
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
internal fun SectionHeader(title: String, count: Int) {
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
internal fun HintRow(text: String) {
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
internal fun ErrorState(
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
internal fun LoadingState(message: String? = null) {
    Column(
        modifier = Modifier.fillMaxSize().padding(24.dp),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        CircularProgressIndicator()
        Spacer(Modifier.height(16.dp))
        Text(
            text = message ?: stringResource(R.string.loading_invoices),
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

@Composable
private fun EmptyState(
    title: String,
    body: String,
    action: String,
    onAction: () -> Unit,
    secondaryAction: String? = null,
    onSecondaryAction: (() -> Unit)? = null,
) {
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
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Button(onClick = onAction) {
                Text(action)
            }
            if (secondaryAction != null && onSecondaryAction != null) {
                OutlinedButton(onClick = onSecondaryAction) {
                    Text(secondaryAction)
                }
            }
        }
    }
}

@Composable
internal fun statusLabel(status: String): String = when (status) {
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
internal fun statusColor(status: String): Color {
    val amber = if (isSystemInDarkTheme()) Color(0xFFFFB74D) else Color(0xFF8A5300)
    return when (status) {
        "paid" -> MaterialTheme.colorScheme.primary
        "awaiting_payment", "sent" -> MaterialTheme.colorScheme.secondary
        "payment_submitted", "pending_review" -> amber
        "overdue" -> MaterialTheme.colorScheme.error
        else -> MaterialTheme.colorScheme.onSurfaceVariant
    }
}

internal fun formatDate(isoDate: String): String =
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

private fun notificationsEnabled(context: Context): Boolean =
    NotificationManagerCompat.from(context).areNotificationsEnabled()

@Composable
private fun expiryText(invoice: InvoiceSummary): String? {
    if (invoice.status !in setOf("awaiting_payment", "overdue")) return null
    val expires = parseInstant(invoice.paymentExpiresAt) ?: return null
    val seconds = Duration.between(Instant.now(), expires).seconds
    return when {
        seconds <= 0 -> stringResource(R.string.invoice_expired)
        seconds < 60 -> stringResource(R.string.invoice_expires_soon)
        seconds <= 300 -> stringResource(R.string.invoice_expires_min, (seconds / 60).toInt())
        else -> null
    }
}

private fun isExpiringSoon(invoice: InvoiceSummary): Boolean {
    if (invoice.status !in setOf("awaiting_payment", "overdue")) return false
    val expires = parseInstant(invoice.paymentExpiresAt) ?: return false
    return Duration.between(Instant.now(), expires).seconds <= 300
}

private fun hasPermission(context: Context, permission: String): Boolean =
    ContextCompat.checkSelfPermission(context, permission) == PackageManager.PERMISSION_GRANTED
