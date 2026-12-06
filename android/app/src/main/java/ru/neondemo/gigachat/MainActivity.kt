package ru.neondemo.gigachat

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.Base64
import android.view.ViewGroup
import android.view.WindowManager
import android.webkit.JavascriptInterface
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.core.content.FileProvider
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.asRequestBody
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
    private val pool = Executors.newFixedThreadPool(4)
    private val prefs by lazy { getSharedPreferences("agent", MODE_PRIVATE) }
    private val client: OkHttpClient by lazy { buildClient() }
    @Volatile private var cancelled = false
    @Volatile private var playing: WebView? = null

    companion object {
        const val DEFAULT_KEY = "MDFhMTliZGMtNWExOC03OWIwLTlkMTktNTBhOTdjNzkzMzkwOmY0MGYyZTc0LTNmZGQtNDgyYi04Njc1LTY0YWJmY2Y2OTZiYg=="
        const val OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
        const val CHAT_URL = "https://gigachat.devices.sberbank.ru/api/v1/chat/completions"
        const val BUILD_REPO = "werzwer228-hue/apk-builder"
        const val BUILD_WORKFLOW = "build-game.yml"
        const val DEFAULT_BUILD_TOKEN = ""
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
        ui.post {
            web.evaluateJavascript("window.__back && window.__back()") { handled ->
                if (handled != "true") {
                    if (playing != null) closePlayer() else finish()
                }
            }
        }
    }

    private fun buildClient(): OkHttpClient {
        val builder = OkHttpClient.Builder()
            .connectTimeout(30, TimeUnit.SECONDS)
            .readTimeout(200, TimeUnit.SECONDS)
            .writeTimeout(120, TimeUnit.SECONDS)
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
            val extra = tmf.trustManagers.filterIsInstance<X509TrustManager>().first()
            val sys = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm())
            sys.init(null as KeyStore?)
            val system = sys.trustManagers.filterIsInstance<X509TrustManager>().first()
            val both = MultiTrust(system, extra)
            val ctx = SSLContext.getInstance("TLS")
            ctx.init(null, arrayOf(both), SecureRandom())
            builder.sslSocketFactory(ctx.socketFactory, both)
        } catch (_: Throwable) {
        }
        return builder.build()
    }

    private class MultiTrust(
        private val system: X509TrustManager,
        private val extra: X509TrustManager
    ) : X509TrustManager {
        override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String) =
            system.checkClientTrusted(chain, authType)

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

    private fun deliverObj(cb: String, json: JSONObject) {
        val js = "window.__native(" + JSONObject.quote(cb) + "," + JSONObject.quote(json.toString()) + ")"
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
            .put("temperature", src.optDouble("temperature", 0.7))
            .put("max_tokens", src.optInt("max_tokens", 8192))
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

    private fun ensureTemplate(): File {
        val tpl = File(filesDir(), "template.apk")
        if (!tpl.exists() || tpl.length() < 50_000) {
            assets.open("template.apk").use { input ->
                tpl.outputStream().use { input.copyTo(it) }
            }
        }
        return tpl
    }

    private fun saveLocal(name: String, base64: String): JSONObject = try {
        val safe = name.replace(Regex("[\\\\/:*?\"<>|]"), "_").ifBlank { "file.txt" }
        var f = File(filesDir(), safe)
        var i = 1
        while (f.exists()) {
            f = File(filesDir(), "${safe.substringBeforeLast('.')}-$i.${safe.substringAfterLast('.', "txt")}")
            i++
        }
        f.writeBytes(Base64.decode(base64, Base64.DEFAULT))
        JSONObject().put("ok", true).put("name", f.name).put("path", f.absolutePath).put("size", f.length())
    } catch (e: Throwable) {
        JSONObject().put("ok", false).put("error", e.message ?: "не сохранилось")
    }

    /** Показывает игру на весь экран: HTML с диска приложения. */
    private fun playHtml(name: String) {
        val f = File(filesDir(), name)
        if (!f.exists()) return
        val w = WebView(this)
        w.settings.javaScriptEnabled = true
        w.settings.domStorageEnabled = true
        w.settings.setSupportZoom(false)
        w.setBackgroundColor(Color.BLACK)
        w.webViewClient = WebViewClient()
        playing = w
        setContentView(w)
        w.loadUrl("file:///" + f.absolutePath)
    }

    private fun closePlayer() {
        val w = playing ?: return
        playing = null
        (w.parent as? ViewGroup)?.removeView(w)
        w.destroy()
        setContentView(web)
    }

    /** Сборка APK на GitHub Actions: коммит игры в отдельный репозиторий, ожидание артефакта. */
    private fun buildApkRemote(spec: JSONObject, cb: String) {
        val token = prefs.getString("gh_token", "").orEmpty().ifBlank { DEFAULT_BUILD_TOKEN }
        if (token.isBlank()) {
            deliverObj(cb, JSONObject().put("ok", false)
                .put("error", "Нет токена GitHub. Вставь его в Настройки → Токен сборки APK."))
            return
        }
        val repo = prefs.getString("gh_repo", BUILD_REPO)!!
        val title = spec.optString("title", "Моя игра")
        val html = spec.optString("html")
        val slug = title.lowercase().replace(Regex("[^a-zа-я0-9]+"), "-").trim('-').ifBlank { "game" }
        val branch = "build-" + System.currentTimeMillis()
        val api = "https://api.github.com/repos/$repo"

        fun gh(path: String, method: String = "GET", body: String? = null): JSONObject {
            val b = Request.Builder()
                .url("$api$path")
                .addHeader("Authorization", "token $token")
                .addHeader("Accept", "application/vnd.github+json")
                .addHeader("User-Agent", "GigaChatAgent")
            if (method == "GET") b.get()
            else b.method(method, (body ?: "{}").toRequestBody("application/json".toMediaType()))
            client.newCall(b.build()).execute().use { r ->
                val t = r.body?.string() ?: "{}"
                if (!r.isSuccessful) throw IllegalStateException("GitHub ${r.code}: ${t.take(240)}")
                return JSONObject(t)
            }
        }

        try {
            val main = gh("/git/ref/heads/main")
            val baseSha = main.getJSONObject("object").getString("sha")
            val baseCommit = gh("/git/commits/$baseSha")
            val tree = gh(
                "/git/trees",
                "POST",
                JSONObject().put("base_tree", baseCommit.getString("tree").let { JSONObject(baseCommit.toString()).getJSONObject("tree").getString("sha") })
                    .put("tree", JSONArray().put(
                        JSONObject().put("path", "src/index.html").put("mode", "100644").put("type", "blob").put("content", html)
                    ).put(
                        JSONObject().put("path", "src/app.json").put("mode", "100644").put("type", "blob")
                            .put("content", JSONObject().put("title", title).put("package", "ru.gigabuild." + slug.replace("-", "").take(20) + System.currentTimeMillis() % 10000).toString())
                    ))
            ).toString()
            val commit = gh("/git/commits", "POST", JSONObject()
                .put("message", "Build $title")
                .put("tree", JSONObject(tree).getString("sha"))
                .put("parents", JSONArray().put(baseSha)).toString())
            gh("/git/refs", "POST", JSONObject()
                .put("ref", "refs/heads/$branch")
                .put("sha", JSONObject(commit).getString("sha")).toString())

            deliverObj(cb, JSONObject().put("ok", true).put("stage", "queued").put("branch", branch)
                .put("message", "Сборка запущена. Обычно 2–4 минуты."))

            val deadline = System.currentTimeMillis() + 12 * 60_000L
            var runId: Long? = null
            while (System.currentTimeMillis() < deadline) {
                if (runId == null) {
                    val runs = gh("/actions/runs?branch=$branch&per_page=5")
                    val arr = runs.getJSONArray("workflow_runs")
                    for (i in 0 until arr.length()) {
                        val r = arr.getJSONObject(i)
                        if (r.optString("head_branch") == branch) { runId = r.getLong("id"); break }
                    }
                }
                val id = runId
                if (id != null) {
                    val run = gh("/actions/runs/$id")
                    val status = run.optString("status")
                    if (status == "completed") {
                        if (run.optString("conclusion") != "success")
                            throw IllegalStateException("Сборка упала (${run.optString("conclusion")}). Проверь лог на GitHub.")
                        val arts = gh("/actions/runs/$id/artifacts")
                        val list = arts.getJSONArray("artifacts")
                        if (list.length() == 0) throw IllegalStateException("Сборка прошла, но APK не найден")
                        val art = list.getJSONObject(0)
                        val url = art.getString("archive_download_url")
                        val res = Request.Builder().url(url)
                            .addHeader("Authorization", "token $token")
                            .addHeader("User-Agent", "GigaChatAgent")
                            .build().let { client.newCall(it).execute() }
                        res.use { r ->
                            if (!r.isSuccessful) throw IllegalStateException("Не скачался APK: HTTP ${r.code}")
                            val zipFile = File(filesDir(), "build.zip")
                            zipFile.outputStream().use { out -> r.body!!.byteStream().copyTo(out) }
                            val apk = extractFirstApk(zipFile)
                            zipFile.delete()
                            if (apk == null) throw IllegalStateException("В архиве нет .apk")
                            val finalName = title.replace(Regex("[\\\\/:*?\"<>|]"), "_").take(40) + ".apk"
                            val dest = File(filesDir(), finalName)
                            apk.copyTo(dest, overwrite = true)
                            apk.delete()
                            deliverObj(cb, JSONObject().put("ok", true).put("stage", "done")
                                .put("name", dest.name).put("size", dest.length()))
                        }
                        return
                    }
                }
                Thread.sleep(8000)
            }
            throw IllegalStateException("Сборка не успела за 12 минут — загляни в Actions на GitHub")
        } catch (e: Throwable) {
            deliverObj(cb, JSONObject().put("ok", false).put("error", e.message ?: e.javaClass.simpleName))
        }
    }

    private fun extractFirstApk(zip: File): File? {
        java.util.zip.ZipFile(zip).use { z ->
            for (e in z.entries()) {
                if (e.name.endsWith(".apk", true)) {
                    val out = File(zip.parentFile, "built.apk")
                    z.getInputStream(e).use { input -> out.outputStream().use { input.copyTo(it) } }
                    return out
                }
            }
        }
        return null
    }

    /** Локальная сборка: шаблон угнанного APK + подмена assets. */
    private fun buildApkLocal(spec: JSONObject, cb: String): JSONObject {
        val title = spec.optString("title", "Моя игра").take(40)
        val html = spec.optString("html")
        if (html.length < 20) throw IllegalStateException("модель не прислала код игры")
        val tpl = ensureTemplate()
        val out = File(filesDir(), title.replace(Regex("[\\\\/:*?\"<>|]"), "_") + ".apk")
        val manifest = ApkBuilder.rewriteManifest(tpl, spec.optString("package", ""), title)
        ApkBuilder.rebuild(tpl, out, manifest, html.toByteArray(Charsets.UTF_8))
        try {
            val signer = ApkBuilderSigner(this)
            signer.signAndroidDebug(out)
        } catch (_: Throwable) {
        }
        return JSONObject().put("ok", true).put("name", out.name).put("size", out.length())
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
        fun hasSetting(key: String): Boolean = !prefs.getString(key, null).isNullOrBlank()

        @JavascriptInterface
        fun resetToken() {
            prefs.edit().remove("token").remove("token_until").apply()
        }

        @JavascriptInterface
        fun saveBase64(name: String, base64: String): String = saveLocal(name, base64).toString()

        @JavascriptInterface
        fun listFiles(): String {
            val arr = JSONArray()
            filesDir().listFiles()?.sortedByDescending { it.lastModified() }?.forEach { f ->
                if (f.isFile && f.name != "template.apk") arr.put(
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
                "pdf" -> "application/pdf"
                "csv" -> "text/csv"
                "html" -> "text/html"
                "apk" -> "application/vnd.android.package-archive"
                else -> "application/octet-stream"
            }
            val intent = Intent(Intent.ACTION_SEND).apply {
                type = mime
                putExtra(Intent.EXTRA_STREAM, uri)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            ui.post { startActivity(Intent.createChooser(intent, "Отправить файл")) }
        }

        @JavascriptInterface
        fun install(name: String) {
            val f = File(filesDir(), name)
            if (!f.exists()) return
            val uri = FileProvider.getUriForFile(this@MainActivity, packageName + ".files", f)
            val intent = Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, "application/vnd.android.package-archive")
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            ui.post {
                try { startActivity(intent) }
                catch (_: Throwable) {
                    try {
                        startActivity(Intent(android.provider.Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, uri))
                    } catch (_: Throwable) {}
                }
            }
        }

        @JavascriptInterface
        fun play(name: String) { ui.post { playHtml(name) } }

        @JavascriptInterface
        fun closePlay() { ui.post { closePlayer() } }

        @JavascriptInterface
        fun image(prompt: String, cb: String) {
            pool.execute {
                try {
                    val english = try {
                        chatOnce(
                            JSONObject().put(
                                "messages", JSONArray().put(
                                    JSONObject().put("role", "system")
                                        .put("content", "Переведи описание в один короткий английский промпт для генератора. Только промпт.")
                                ).put(JSONObject().put("role", "user").put("content", prompt))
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
                        deliver(cb, true, Base64.encodeToString(bytes, Base64.NO_WRAP))
                    }
                } catch (e: Throwable) {
                    deliverErr(cb, e.message ?: "не удалось нарисовать")
                }
            }
        }

        @JavascriptInterface
        fun buildApp(specJson: String, cb: String) {
            pool.execute {
                try {
                    val spec = JSONObject(specJson)
                    deliverObj(cb, JSONObject().put("ok", true).put("stage", "started"))
                    val token = prefs.getString("gh_token", "").orEmpty().ifBlank { DEFAULT_BUILD_TOKEN }
                    if (token.isNotBlank()) {
                        buildApkRemote(spec, cb)
                    } else {
                        val r = buildApkLocal(spec, cb)
                        r.put("stage", "done")
                        deliverObj(cb, r)
                    }
                } catch (e: Throwable) {
                    deliverObj(cb, JSONObject().put("ok", false).put("error", e.message ?: e.javaClass.simpleName))
                }
            }
        }
    }
}
