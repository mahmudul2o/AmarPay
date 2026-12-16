package bd.amarpay.companion

import com.google.zxing.BarcodeFormat
import com.google.zxing.BinaryBitmap
import com.google.zxing.DecodeHintType
import com.google.zxing.MultiFormatReader
import com.google.zxing.RGBLuminanceSource
import com.google.zxing.common.HybridBinarizer
import com.google.zxing.qrcode.QRCodeWriter
import org.junit.Assert.assertEquals
import org.junit.Test

class QrPayloadTest {

    @Test
    fun pairingUriSurvivesARealQrRoundTrip() {
        val payload =
            "amarpay://pair?server=http%3A%2F%2F127.0.0.1%3A8000&code=SINGLEUSE_CODE_1234567890"
        val size = 480
        val matrix = QRCodeWriter().encode(payload, BarcodeFormat.QR_CODE, size, size)
        val pixels = IntArray(size * size) { index ->
            if (matrix[index % size, index / size]) 0xFF000000.toInt() else 0xFFFFFFFF.toInt()
        }

        val bitmap = BinaryBitmap(
            HybridBinarizer(RGBLuminanceSource(size, size, pixels)),
        )
        val decoded = MultiFormatReader().decode(
            bitmap,
            mapOf(DecodeHintType.POSSIBLE_FORMATS to listOf(BarcodeFormat.QR_CODE)),
        )

        assertEquals(payload, decoded.text)
        val parsed = PairingLink.parse(decoded.text)
        assertEquals("http://127.0.0.1:8000", parsed?.serverUrl)
        assertEquals("SINGLEUSE_CODE_1234567890", parsed?.pairingCode)
        assertEquals(true, parsed?.usesOneTimeCode)
    }
}
