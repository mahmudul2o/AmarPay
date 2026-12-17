package bd.amarpay.companion

import android.util.Base64
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.InetAddress
import java.net.URL
import java.security.KeyStore
import java.security.MessageDigest
import java.security.cert.Certificate
import java.security.cert.CertificateFactory
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.TrustManagerFactory

/**
 * One place that builds requests to the owner's own server. Keeping the host
 * and the bearer token here means no other class can accidentally talk to a
 * different destination.
 */
internal fun openRequest(
    settings: AppSettings,
    path: String,
    method: String,
): HttpURLConnection =
    (URL(settings.normalizedServerUrl + path).openConnection() as HttpURLConnection).apply {
        requestMethod = method
        connectTimeout = CONNECT_TIMEOUT_MS
        readTimeout = READ_TIMEOUT_MS
        setRequestProperty("Accept", "application/json")
        if (settings.deviceToken.isNotBlank()) {
            setRequestProperty("Authorization", "Bearer ${settings.deviceToken}")
        }
        if (this is HttpsURLConnection) {
            this.sslSocketFactory = pinnedSslSocketFactory(settings.normalizedServerUrl)
            this.hostnameVerifier = PinnedHostnameVerifier(settings.normalizedServerUrl)
        }
    }

internal fun HttpURLConnection.readBodyText(): String {
    val code = responseCode
    val stream = if (code >= 400) errorStream else inputStream
    return stream?.bufferedReader()?.use { it.readText() }.orEmpty()
}

internal const val CONNECT_TIMEOUT_MS = 15_000
internal const val READ_TIMEOUT_MS = 20_000

// --- Certificate pinning ---

// SHA-256 of the server's leaf certificate public key (SubjectPublicKeyInfo).
// The owner must update this when the server certificate is renewed.
// Obtain with: openssl s_client -connect <host>:443 -showcerts </dev/null | openssl x509 -pubkey -noout | openssl pkey -pubin -outform DER | openssl dgst -sha256 -binary | base64
private const val PINNED_SERVER_CERT_SHA256 =
    "REPLACE_WITH_SERVER_CERT_SHA256_BASE64"

private val pinnedSslContext by lazy {
    val context = SSLContext.getInstance("TLS")
    val trustManagerFactory = TrustManagerFactory.getInstance(
        TrustManagerFactory.getDefaultAlgorithm()
    )
    val keyStore = KeyStore.getInstance(KeyStore.getDefaultType())
    keyStore.load(null)
    trustManagerFactory.init(keyStore)
    context.init(null, trustManagerFactory.trustManagers, null)
    context
}

private fun pinnedSslSocketFactory(serverUrl: String): javax.net.ssl.SSLSocketFactory {
    val url = java.net.URL(serverUrl)
    val host = url.host
    // In release builds, pin the certificate. In debug, allow any valid cert
    // so self-signed dev certs work.
    if (BuildConfig.DEBUG) return pinnedSslContext.socketFactory
    return PinnedSslSocketFactory(pinnedSslContext.socketFactory, host, PINNED_SERVER_CERT_SHA256)
}

private class PinnedHostnameVerifier(private val serverUrl: String) :
    javax.net.ssl.HostnameVerifier {
    override fun verify(hostname: String, session: javax.net.ssl.SSLSession): Boolean {
        val url = java.net.URL(serverUrl)
        return hostname.equals(url.host, ignoreCase = true)
    }
}

private class PinnedSslSocketFactory(
    private val delegate: javax.net.ssl.SSLSocketFactory,
    private val host: String,
    private val expectedPinBase64: String,
) : javax.net.ssl.SSLSocketFactory {

    override fun createSocket(): java.net.Socket = wrap(delegate.createSocket())

    override fun createSocket(host: String, port: Int): java.net.Socket =
        wrap(delegate.createSocket(host, port))

    override fun createSocket(host: InetAddress, port: Int): java.net.Socket =
        wrap(delegate.createSocket(host, port))

    override fun createSocket(
        host: String,
        port: Int,
        localHost: InetAddress,
        localPort: Int,
    ): java.net.Socket =
        wrap(delegate.createSocket(host, port, localHost, localPort))

    override fun createSocket(
        host: InetAddress,
        port: Int,
        localHost: InetAddress,
        localPort: Int,
    ): java.net.Socket =
        wrap(delegate.createSocket(host, port, localHost, localPort))

    override fun createSocket(s: java.net.Socket, host: String, port: Int, autoClose: Boolean): java.net.Socket =
        wrap(delegate.createSocket(s, host, port, autoClose))

    private fun wrap(socket: java.net.Socket): java.net.Socket {
        if (socket !is javax.net.ssl.SSLSocket) return socket
        (socket as javax.net.ssl.SSLSocket).addHandshakeCompletedListener { event ->
            val peerCerts = event.peerCertificates
            if (peerCerts.isEmpty()) {
                throw java.security.cert.CertificateException("No peer certificates presented")
            }
            val leaf = peerCerts[0]
            val pubKeyDer = leaf.publicKey.encoded
            val sha256 = MessageDigest.getInstance("SHA-256").digest(pubKeyDer)
            val actualPin = android.util.Base64.encodeToString(sha256, android.util.Base64.NO_WRAP)
            if (!actualPin.equals(expectedPinBase64, ignoreCase = true)) {
                throw java.security.cert.CertificateException(
                    "Certificate pin mismatch for $host",
                )
            }
        }
        return socket
    }

    override fun getDefaultCipherSuites(): Array<String> = delegate.defaultCipherSuites
    override fun getSupportedCipherSuites(): Array<String> = delegate.supportedCipherSuites
}
