package bd.amarpay.companion

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class UploadPolicyTest {

    @Test
    fun manualUploadBypassesPausedAutoUpload() {
        assertFalse(UploadPolicy.shouldRun(isConfigured = true, autoUpload = false, force = false))
        assertTrue(UploadPolicy.shouldRun(isConfigured = true, autoUpload = false, force = true))
        assertFalse(UploadPolicy.shouldRun(isConfigured = false, autoUpload = true, force = true))
    }

    @Test
    fun rejected4xxRemovesItemWhileUnauthorizedPreservesQueue() {
        assertEquals(
            UploadAction.REMOVE_AND_CONTINUE,
            UploadPolicy.decide(UploadOutcome.Accepted("ok")),
        )
        assertEquals(
            UploadAction.REMOVE_AND_CONTINUE,
            UploadPolicy.decide(UploadOutcome.Rejected("bad payload")),
        )
        assertEquals(
            UploadAction.STOP_FAIL_KEEP_ITEM,
            UploadPolicy.decide(UploadOutcome.Unauthorized("HTTP 401")),
        )
        assertEquals(
            UploadAction.STOP_RETRY_KEEP_ITEM,
            UploadPolicy.decide(UploadOutcome.Retry("timeout")),
        )
    }
}
