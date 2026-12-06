package ru.neondemo.gigachat

import android.app.Activity
import android.content.Intent
import android.graphics.Color
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.Base64
import android.view.WindowManager
import android.webkit.JavascriptInterface
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.core.content.FileProvider
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.security.KeyStore
import java.security.SecureRandom
import java.security.cert.CertificateFactory
import java.security.cert.X509Certificate
import java.util.UUID
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLContext
import javax.net.ssl.TrustManagerFactory
import javax.net.ssl.X509TrustManager

class MainActivity : Activity() {

    private lateinit var web: WebView
    private val ui = Handler(Looper.getMainLooper())
    private val pool = Executors.newFixedThreadPool(3)
    private val prefs by lazy { getSharedPreferences("agent", MODE_PRIVATE) }
    private val client: OkHttpClient by lazy { buildClient() }
    @Volatile private var cancelled = false

    companion object {
        const val DEFAULT_KEY = "MDFhMTliZGMtNWExOC03OWIwLTlkMTktNTBhOTdjNzkzMzkwOmY0MGYyZTc0LTNmZGQtNDgyYi04Njc1LTY0YWJmY2Y2OTZiYg=="
        const val OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
        const val CHAT_URL = "https://gigachat.devices.sberbank.ru/api/v1/chat/completions"
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        window.statusBarColor = Color.parseColor("#12060f")
        window.navigationBarColor = Color.parseColor("#12060f")

        web = WebView(this)
        web.setBackgroundColor(Color.parseColor("#12060f"))
        web.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            databaseEnabled = true
            allowFileAccess = true
            cacheMode = WebSettings.LOAD_DEFAULT
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            textZoom = 100
        }
        web.setLayerType(WebView.LAYER_TYPE_HARDWARE, null)
        web.webViewClient = WebViewClient()
        web.addJavascriptInterface(Bridge(), "Android")
        web.loadUrl("file:///android_asset/ui/index.html")
        setContentView(web)
    }

    override fun onBackPressed() {
        web.evaluateJavascript("window.__back && window.__back()") { handled ->
            if (handled != "true") super.onBackPressed()
        }
    }

    private fun buildClient(): OkHttpClient {
        val builder = OkHttpClient.Builder()
            .connectTimeout(30, TimeUnit.SECONDS)
            .readTimeout(180, TimeUnit.SECONDS)
            .writeTimeout(60, TimeUnit.SECONDS)
        try {
            val cf = CertificateFactory.getInstance("X.509")
            val ca = assets.open("russian_trusted_root_ca.pem").use {
                cf.generateCertificate(it) as X509Certificate
            }
            val ks = KeyStore.getInstance(KeyStore.getDefaultType())
            ks.load(null, null)
            ks.setCertificateEntry("russian_trusted", ca)
            val tmf = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm())
            tmf.init(ks)
            val custom = tmf.trustManagers.filterIsInstance<X509TrustManager>().first()
            val sysTmf = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm())
            sysTmf.init(null as KeyStore?)
            val system = sysTmf.trustManagers.filterIsInstance<X509TrustManager>().first()
            val ctx = SSLContext.getInstance("TLS")
            ctx.init(null, arrayOf(MultiTrust(system, custom)), SecureRandom())
            builder.sslSocketFactory(ctx.socketFactory, MultiTrust(system, custom))
        } catch (_: Throwable) {
        }
        return builder.build()
    }

    private class MultiTrust(
        private val system: X509TrustManager,
        private val extra: X509TrustManager
    ) : X509TrustManager {
        override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String) {
            system.checkClientTrusted(chain, authType)
        }

        override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String) {
            try {
                system.checkServerTrusted(chain, authType)
            } catch (e: Exception) {
                extra.checkServerTrusted(chain, authType)
            }
        }

        override fun getAcceptedIssuers(): Array<X509Certificate> =
            system.acceptedIssuers + extra.acceptedIssuers
    }

    private fun deliver(cb: String, ok: Boolean, payload: String) {
        val json = JSONObject().put("ok", ok).put("data", payload).toString()
        val js = "window.__native(" + JSONObject.quote(cb) + "," + JSONObject.quote(json) + ")"
        ui.post { web.evaluateJavascript(js, null) }
    }

    private fun deliverErr(cb: String, message: String) {
        val json = JSONObject().put("ok", false).put("error", message).toString()
        val js = "window.__native(" + JSONObject.quote(cb) + "," + JSONObject.quote(json) + ")"
        ui.post { web.evaluateJavascript(js, null) }
    }

    private fun token(): String {
        val saved = prefs.getString("token", null)
        val until = prefs.getLong("token_until", 0L)
        if (!saved.isNullOrEmpty() && System.currentTimeMillis() < until - 60_000L) return saved

        val key = prefs.getString("key", DEFAULT_KEY) ?: DEFAULT_KEY
        val body = "scope=GIGACHAT_API_PERS".toRequestBody("application/x-www-form-urlencoded".toMediaType())
        val req = Request.Builder()
            .url(OAUTH_URL)
            .addHeader("Authorization", "Basic $key")
            .addHeader("RqUID", UUID.randomUUID().toString())
            .addHeader("Accept", "application/json")
            .post(body)
            .build()
        client.newCall(req).execute().use { resp ->
            val text = resp.body?.string() ?: ""
            if (!resp.isSuccessful) throw IllegalStateException("Авторизация: HTTP ${resp.code}. ${text.take(240)}")
            val obj = JSONObject(text)
            val t = obj.optString("access_token")
            if (t.isEmpty()) throw IllegalStateException("Авторизация: пустой токен")
            val exp = obj.optLong("expires_at", System.currentTimeMillis() + 25 * 60_000L)
            prefs.edit().putString("token", t).putLong("token_until", exp).apply()
            return t
        }
    }

    private fun chatOnce(payload: String): String {
        val src = JSONObject(payload)
        val model = src.optString("model", prefs.getString("model", "GigaChat") ?: "GigaChat")
        val inMessages = src.getJSONArray("messages")
        val messages = JSONArray()
        for (i in 0 until inMessages.length()) {
            val m = inMessages.getJSONObject(i)
            messages.put(JSONObject().put("role", m.getString("role")).put("content", m.getString("content")))
        }
        val body = JSONObject()
            .put("model", model)
            .put("messages", messages)
            .put("temperature", 0.7)
            .put("max_tokens", 4096)
        val req = Request.Builder()
            .url(CHAT_URL)
            .addHeader("Authorization", "Bearer " + token())
            .addHeader("Accept", "application/json")
            .post(body.toString().toRequestBody("application/json".toMediaType()))
            .build()
        client.newCall(req).execute().use { resp ->
            val text = resp.body?.string() ?: ""
            if (!resp.isSuccessful) throw IllegalStateException("GigaChat: HTTP ${resp.code}. ${text.take(300)}")
            val choice = JSONObject(text).getJSONArray("choices").getJSONObject(0)
            return choice.getJSONObject("message").optString("content")
        }
    }

    private fun filesDir(): File {
        val dir = File(getExternalFilesDir(null), "files")
        if (!dir.exists()) dir.mkdirs()
        return dir
    }

    inner class Bridge {
        @JavascriptInterface
        fun chat(payload: String, cb: String) {
            cancelled = false
            pool.execute {
                try {
                    if (cancelled) { deliverErr(cb, "остановлено"); return@execute }
                    deliver(cb, true, chatOnce(payload))
                } catch (e: Throwable) {
                    deliverErr(cb, e.message ?: e.javaClass.simpleName)
                }
            }
        }

        @JavascriptInterface
        fun stop() { cancelled = true }

        @JavascriptInterface
        fun getSetting(key: String, fallback: String): String =
            prefs.getString(key, fallback) ?: fallback

        @JavascriptInterface
        fun setSetting(key: String, value: String) {
            prefs.edit().putString(key, value).apply()
        }

        @JavascriptInterface
        fun resetToken() {
            prefs.edit().remove("token").remove("token_until").apply()
        }

        @JavascriptInterface
        fun saveBase64(name: String, base64: String): String {
            return try {
                val safe = name.replace(Regex("[\\\\/:*?\"<>|]"), "_").ifBlank { "file.txt" }
                var f = File(filesDir(), safe)
                var i = 1
                while (f.exists()) {
                    f = File(filesDir(), "${safe.substringBeforeLast('.')}-$i.${safe.substringAfterLast('.', "txt")}")
                    i++
                }
                val data = Base64.decode(base64, Base64.DEFAULT)
                f.writeBytes(data)
                JSONObject().put("ok", true).put("name", f.name).put("path", f.absolutePath).put("size", f.length()).toString()
            } catch (e: Throwable) {
                JSONObject().put("ok", false).put("error", e.message ?: "не сохранилось").toString()
            }
        }

        @JavascriptInterface
        fun listFiles(): String {
            val arr = JSONArray()
            filesDir().listFiles()?.sortedByDescending { it.lastModified() }?.forEach { f ->
                if (f.isFile) arr.put(
                    JSONObject().put("name", f.name).put("size", f.length()).put("time", f.lastModified())
                )
            }
            return arr.toString()
        }

        @JavascriptInterface
        fun readText(name: String): String {
            val f = File(filesDir(), name)
            if (!f.exists() || !f.canonicalPath.startsWith(filesDir().canonicalPath)) return ""
            return if (f.length() > 400_000) f.readText().take(400_000) + "\n… (обрезано)" else f.readText()
        }

        @JavascriptInterface
        fun deleteFile(name: String): Boolean {
            val f = File(filesDir(), name)
            if (!f.exists() || !f.canonicalPath.startsWith(filesDir().canonicalPath)) return false
            return f.delete()
        }

        @JavascriptInterface
        fun share(name: String) {
            val f = File(filesDir(), name)
            if (!f.exists()) return
            val uri = FileProvider.getUriForFile(this@MainActivity, packageName + ".files", f)
            val mime = when (f.extension.lowercase()) {
                "jpg", "jpeg" -> "image/jpeg"
                "png" -> "image/png"
                "webp" -> "image/webp"
                "pdf" -> "application/pdf"
                "csv" -> "text/csv"
                "html" -> "text/html"
                "json" -> "application/json"
                else -> "text/plain"
            }
            val intent = Intent(Intent.ACTION_SEND).apply {
                type = mime
                putExtra(Intent.EXTRA_STREAM, uri)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            ui.post { startActivity(Intent.createChooser(intent, "Отправить файл")) }
        }

        @JavascriptInterface
        fun image(prompt: String, cb: String) {
            pool.execute {
                try {
                    val english = try {
                        chatOnce(
                            JSONObject().put(
                                "messages", JSONArray().put(
                                    JSONObject()
                                        .put("role", "system")
                                        .put("content", "Ты переводишь описание картинки в один короткий английский промпт для генератора изображений. Без кавычек и пояснений. Только промпт.")
                                ).put(
                                    JSONObject().put("role", "user").put("content", prompt)
                                )
                            ).put("model", "GigaChat").toString()
                        ).trim().replace("\n", " ").take(220)
                    } catch (_: Throwable) {
                        prompt
                    }
                    val url = "https://image.pollinations.ai/prompt/" +
                        java.net.URLEncoder.encode(english, "UTF-8") +
                        "?width=1024&height=1024&nologo=true&seed=" + (System.currentTimeMillis() % 100000)
                    val req = Request.Builder().url(url).get().build()
                    client.newCall(req).execute().use { resp ->
                        val bytes = resp.body?.bytes() ?: ByteArray(0)
                        if (!resp.isSuccessful || bytes.size < 2000)
                            throw IllegalStateException("Генератор картинок не ответил (HTTP ${resp.code})")
                        val b64 = Base64.encodeToString(bytes, Base64.NO_WRAP)
                        deliver(cb, true, b64)
                    }
                } catch (e: Throwable) {
                    deliverErr(cb, e.message ?: "не удалось нарисовать")
                }
            }
        }
    }
}
