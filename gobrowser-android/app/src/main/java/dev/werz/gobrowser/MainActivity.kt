package dev.werz.gobrowser

import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.ColorDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.text.TextUtils
import android.view.Gravity
import android.view.KeyEvent
import android.view.View
import android.view.ViewGroup
import android.view.Window
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
import android.webkit.CookieManager
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebStorage
import android.webkit.WebView
import android.webkit.WebViewClient
import android.webkit.WebViewDatabase
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.appcompat.widget.SwitchCompat
import androidx.core.content.ContextCompat
import androidx.swiperefreshlayout.widget.SwipeRefreshLayout
import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener
import java.io.ByteArrayInputStream
import java.net.SocketTimeoutException
import java.net.URL
import java.net.URLEncoder
import java.security.KeyStore
import java.security.SecureRandom
import java.security.cert.CertificateFactory
import java.security.cert.X509Certificate
import java.util.UUID
import java.util.concurrent.atomic.AtomicInteger
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLHandshakeException
import javax.net.ssl.TrustManagerFactory
import javax.net.ssl.X509TrustManager

class MainActivity : AppCompatActivity() {

    private class Engine(val id: String, val name: String, val action: String, val param: String)

    private class BrowserTab(val id: Long, val webView: WebView, val refresh: SwipeRefreshLayout) {
        var title: String = "Новая вкладка"
        var url: String = ""
        var isHome: Boolean = true
    }

    companion object {
        private val TRACKER_DOMAINS = listOf(
            "doubleclick.net", "googlesyndication.com", "google-analytics.com", "googletagmanager.com",
            "googleadservices.com", "googletagservices.com", "scorecardresearch.com", "quantserve.com",
            "criteo.com", "taboola.com", "outbrain.com", "adsrvr.org", "adnxs.com", "rubiconproject.com",
            "pubmatic.com", "openx.net", "casalemedia.com", "amazon-adsystem.com", "hotjar.com",
            "clarity.ms", "yandex-metrica.com", "mc.yandex.ru", "facebook.net", "connect.facebook.net",
            "analytics.google.com", "stats.g.doubleclick.net", "pixel.facebook.com", "bat.bing.com"
        )
        private val ACCENT = Color.parseColor("#6fc3a0")
        private val TEXT = Color.parseColor("#e6ebf2")
        private val MUTED = Color.parseColor("#8b95a6")
        private val BG = Color.parseColor("#0e1116")
        private val PANEL = Color.parseColor("#141922")
        private val SURFACE = Color.parseColor("#1b2230")
        private val RED = Color.parseColor("#e06c75")
    }

    private val engines = linkedMapOf(
        "ddg-lite" to Engine("ddg-lite", "DuckDuckGo Lite", "https://lite.duckduckgo.com/lite/", "q"),
        "ddg" to Engine("ddg", "DuckDuckGo", "https://duckduckgo.com/", "q"),
        "google" to Engine("google", "Google", "https://www.google.com/search", "q"),
        "yandex" to Engine("yandex", "Яндекс", "https://yandex.ru/search/", "text"),
        "mojeek" to Engine("mojeek", "Mojeek", "https://www.mojeek.com/search", "q"),
        "marginalia" to Engine("marginalia", "Marginalia", "https://search.marginalia.nu/search", "query"),
        "stract" to Engine("stract", "Stract", "https://stract.com/search", "q"),
        "wiby" to Engine("wiby", "Wiby", "https://wiby.me/", "q"),
        "searx" to Engine("searx", "SearXNG", "https://searx.be/search", "q"),
        "wiki" to Engine("wiki", "Википедия", "https://ru.wikipedia.org/w/index.php", "search")
    )

    private lateinit var webContainer: FrameLayout
    private lateinit var progressBar: ProgressBar
    private lateinit var addressBar: EditText
    private lateinit var anonBadge: TextView
    private lateinit var navBack: LinearLayout
    private lateinit var navForward: LinearLayout
    private lateinit var navTabsLabel: TextView
    private lateinit var settingsScreen: LinearLayout
    private lateinit var settingsContent: LinearLayout
    private lateinit var settingsScroll: ScrollView

    private val tabs = mutableListOf<BrowserTab>()
    private var activeTab: BrowserTab? = null
    private var nextTabId = 1L
    private var settingsVisible = false

    private val blockedTrackers = AtomicInteger(0)
    private val requestsTotal = AtomicInteger(0)

    private val prefs by lazy { getSharedPreferences("gobrowser", Context.MODE_PRIVATE) }
    private var engineId: String = "ddg-lite"

    // ИИ-помощник GigaChat-2-Max
    private lateinit var aiPanel: LinearLayout
    private lateinit var aiChat: LinearLayout
    private lateinit var aiScroll: ScrollView
    private lateinit var aiInput: EditText
    private var aiBusy = false
    private val aiHistory = mutableListOf<Pair<String, String>>()
    @Volatile private var gigaToken: String = ""
    @Volatile private var gigaTokenExp: Long = 0L
    private val aiUi = Handler(Looper.getMainLooper())
    private val aiSsl: SSLContext by lazy { buildAiSsl() }

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density + 0.5f).toInt()

    private fun boolPref(key: String, def: Boolean = true): Boolean = prefs.getBoolean(key, def)

    private fun intPref(key: String, def: Int): Int = prefs.getInt(key, def)

    private fun currentEngine(): Engine = engines[engineId] ?: engines.values.first()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = BG
        window.navigationBarColor = PANEL
        setContentView(R.layout.activity_main)

        engineId = prefs.getString("engine", "ddg-lite") ?: "ddg-lite"
        if (!engines.containsKey(engineId)) engineId = "ddg-lite"

        webContainer = findViewById(R.id.webContainer)
        progressBar = findViewById(R.id.progressBar)
        addressBar = findViewById(R.id.addressBar)
        anonBadge = findViewById(R.id.anonBadge)
        navBack = findViewById(R.id.nav_back)
        navForward = findViewById(R.id.nav_forward)
        navTabsLabel = findViewById(R.id.navTabsLabel)
        settingsScreen = findViewById(R.id.settingsScreen)
        settingsContent = findViewById(R.id.settingsContent)
        settingsScroll = findViewById(R.id.settingsScroll)

        val navSettings = findViewById<LinearLayout>(R.id.nav_settings)
        val navTabs = findViewById<LinearLayout>(R.id.nav_tabs)
        val navMenu = findViewById<LinearLayout>(R.id.nav_menu)
        val settingsClose = findViewById<TextView>(R.id.settingsClose)

        navBack.setOnClickListener {
            if (settingsVisible) { closeSettings(); return@setOnClickListener }
            val wv = activeTab?.webView ?: return@setOnClickListener
            if (wv.canGoBack()) wv.goBack()
        }
        navForward.setOnClickListener {
            if (settingsVisible) { closeSettings(); return@setOnClickListener }
            val wv = activeTab?.webView ?: return@setOnClickListener
            if (wv.canGoForward()) wv.goForward()
        }
        navSettings.setOnClickListener {
            if (settingsVisible) closeSettings() else openSettings()
        }
        navTabs.setOnClickListener { closeSettings(); showTabsDialog() }
        navMenu.setOnClickListener { closeSettings(); showMenu() }
        settingsClose.setOnClickListener { closeSettings() }

        addressBar.setOnEditorActionListener { _, actionId, event ->
            if (actionId == EditorInfo.IME_ACTION_GO || actionId == EditorInfo.IME_ACTION_DONE ||
                (event != null && event.keyCode == KeyEvent.KEYCODE_ENTER)) {
                val text = addressBar.text.toString().trim()
                if (text.isNotEmpty()) navigateInput(text)
                hideKeyboard()
                true
            } else false
        }
        addressBar.setOnFocusChangeListener { _, hasFocus ->
            if (hasFocus) {
                closeSettings()
                addressBar.post { addressBar.selectAll() }
            }
        }

        updateAnonBadge()
        initAi()

        val startUrl = intent?.data?.toString()
        if (!startUrl.isNullOrBlank() && (startUrl.startsWith("http://") || startUrl.startsWith("https://"))) {
            createTab(startUrl)
        } else if (boolPref("restore_tabs", false)) {
            restoreTabs()
        } else {
            createTab(null)
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        val url = intent.data?.toString() ?: return
        if (url.startsWith("http://") || url.startsWith("https://")) {
            closeSettings()
            if (activeTab?.isHome == true && activeTab?.webView?.canGoBack() == false) {
                loadUrl(activeTab!!, url)
            } else {
                createTab(url)
            }
        }
    }

    override fun onBackPressed() {
        if (::aiPanel.isInitialized && aiPanel.visibility == View.VISIBLE) {
            closeAiPanel()
            return
        }
        if (settingsVisible) {
            closeSettings()
            return
        }
        val tab = activeTab
        val wv = tab?.webView
        if (wv != null && wv.canGoBack()) {
            wv.goBack()
            return
        }
        super.onBackPressed()
    }

    override fun onPause() {
        saveTabs()
        super.onPause()
    }

    override fun onDestroy() {
        if (boolPref("anon_mode", true) || boolPref("clear_on_exit", false)) {
            clearBrowsingData()
        }
        if (boolPref("anon_mode", true)) {
            prefs.edit().remove("saved_tabs").apply()
        }
        for (tab in tabs) {
            try {
                tab.webView.stopLoading()
                tab.webView.removeAllViews()
                webContainer.removeView(tab.refresh)
                tab.webView.destroy()
            } catch (_: Exception) {}
        }
        tabs.clear()
        super.onDestroy()
    }

    private fun isHomeUrl(url: String?): Boolean {
        if (url.isNullOrBlank()) return true
        return url == "about:blank" || url.startsWith("about:blank")
    }

    private fun normalizeInput(raw: String): String {
        val s = raw.trim()
        if (s.isEmpty()) return ""
        if (s.startsWith("http://", true) || s.startsWith("https://", true)) return s
        if (s.startsWith("about:", true)) return s
        val noSpaces = !s.contains(" ")
        if (noSpaces) {
            val local = Regex("^localhost(:\\d+)?([/?#].*)?$", RegexOption.IGNORE_CASE).matches(s) ||
                Regex("^\\d{1,3}(\\.\\d{1,3}){3}(:\\d+)?([/?#].*)?$").matches(s)
            if (local) return "http://$s"
            if (Regex("^[^\\s]+\\.[a-z]{2,}(:\\d+)?([/?#].*)?$", RegexOption.IGNORE_CASE).matches(s)) {
                return "https://$s"
            }
        }
        val e = currentEngine()
        return e.action + "?" + e.param + "=" + URLEncoder.encode(s, "UTF-8")
    }

    private fun navigateInput(raw: String) {
        val url = normalizeInput(raw)
        if (url.isEmpty()) return
        closeSettings()
        val tab = activeTab ?: createTab(null)
        loadUrl(tab, url)
    }

    private fun applyWebSettings(wv: WebView) {
        val s = wv.settings
        s.javaScriptEnabled = boolPref("js_enabled", true)
        s.domStorageEnabled = true
        s.databaseEnabled = true
        s.setGeolocationEnabled(!boolPref("block_geo", true))
        s.javaScriptCanOpenWindowsAutomatically = !boolPref("block_popups", true)
        s.setSupportMultipleWindows(false)
        s.allowFileAccess = false
        s.allowContentAccess = false
        s.loadsImagesAutomatically = boolPref("load_images", true)
        s.mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
        s.mediaPlaybackRequiresUserGesture = !boolPref("autoplay_media", false)
        s.cacheMode = WebSettings.LOAD_DEFAULT
        s.textZoom = intPref("text_zoom", 100)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            try { s.safeBrowsingEnabled = false } catch (_: Exception) {}
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun configureWebView(tab: BrowserTab) {
        val wv = tab.webView
        val s = wv.settings
        wv.setBackgroundColor(BG)
        applyWebSettings(wv)
        val defaultUa = s.userAgentString ?: ""
        var ua = defaultUa.replace("; wv", "").replace(Regex("Version/\\d+(\\.\\d+)*\\s*"), "")
        if (!ua.contains("Mobile")) ua += " Mobile"
        s.userAgentString = ua

        val cm = CookieManager.getInstance()
        cm.setAcceptCookie(true)
        try { cm.setAcceptThirdPartyCookies(wv, !boolPref("block_third_party_cookies", true)) } catch (_: Exception) {}

        wv.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                val uri = request?.url ?: return false
                val scheme = uri.scheme?.lowercase() ?: ""
                if (scheme == "http" || scheme == "https") return false
                return try {
                    startActivity(Intent(Intent.ACTION_VIEW, uri))
                    true
                } catch (_: Exception) { true }
            }

            override fun shouldInterceptRequest(view: WebView?, request: WebResourceRequest?): WebResourceResponse? {
                val uri = request?.url ?: return super.shouldInterceptRequest(view, request)
                if (uri.scheme == "http" || uri.scheme == "https") {
                    val host = uri.host?.lowercase() ?: return super.shouldInterceptRequest(view, request)
                    val local = host == "localhost" || host == "127.0.0.1" || host == "::1"
                    if (!local) {
                        requestsTotal.incrementAndGet()
                        if (boolPref("block_trackers", true) && isTrackerHost(host)) {
                            blockedTrackers.incrementAndGet()
                            return WebResourceResponse(
                                "text/plain", "utf-8", 204, "No Content", emptyMap<String, String>(),
                                ByteArrayInputStream(ByteArray(0))
                            )
                        }
                    }
                }
                return super.shouldInterceptRequest(view, request)
            }

            override fun onPageStarted(view: WebView?, url: String?, favicon: android.graphics.Bitmap?) {
                val t = tabOf(view) ?: return
                if (isHomeUrl(url)) {
                    t.isHome = true; t.url = ""; t.title = "Новая вкладка"
                } else {
                    t.isHome = false; t.url = url ?: ""
                }
                if (t === activeTab) { updateAddressForActive(); updateNavButtons() }
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                val t = tabOf(view) ?: return
                if (isHomeUrl(url)) {
                    t.isHome = true; t.url = ""; t.title = "Новая вкладка"
                } else {
                    t.isHome = false; t.url = url ?: ""
                }
                t.refresh.isRefreshing = false
                progressBar.visibility = View.GONE
                if (t === activeTab) { updateAddressForActive(); updateNavButtons() }
                if (!t.isHome && !url.isNullOrBlank()) {
                    val js = privacyJs()
                    if (js.isNotEmpty()) view?.evaluateJavascript(js, null)
                }
                saveTabs()
            }

            override fun onReceivedError(view: WebView?, request: WebResourceRequest?, error: WebResourceError?) {
                if (request?.isForMainFrame != true) return
                val t = tabOf(view) ?: return
                t.refresh.isRefreshing = false
                progressBar.visibility = View.GONE
                val failing = request.url?.toString() ?: ""
                val html = errorPage(failing, error?.description?.toString() ?: "Не удалось загрузить страницу")
                view?.loadDataWithBaseURL(failing, html, "text/html", "utf-8", null)
            }
        }

        wv.webChromeClient = object : WebChromeClient() {
            override fun onProgressChanged(view: WebView?, newProgress: Int) {
                if (!boolPref("show_progress", true)) {
                    progressBar.visibility = View.GONE
                    return
                }
                progressBar.progress = newProgress
                progressBar.visibility = if (newProgress in 1..99) View.VISIBLE else View.GONE
            }

            override fun onReceivedTitle(view: WebView?, title: String?) {
                val t = tabOf(view) ?: return
                if (!t.isHome && !title.isNullOrBlank()) t.title = title
            }

            override fun onGeolocationPermissionsShowPrompt(origin: String?, callback: android.webkit.GeolocationPermissions.Callback?) {
                callback?.invoke(origin, !boolPref("block_geo", true), false)
            }

            override fun onPermissionRequest(request: android.webkit.PermissionRequest?) {
                request?.deny()
            }
        }

        wv.setDownloadListener { url, _, _, _, _ ->
            try { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) } catch (_: Exception) {}
        }
    }

    private fun tabOf(view: WebView?): BrowserTab? = tabs.firstOrNull { it.webView === view }

    private fun isTrackerHost(host: String): Boolean =
        TRACKER_DOMAINS.any { host == it || host.endsWith(".$it") }

    private fun privacyJs(): String {
        val rtc = boolPref("rtc_guard", true)
        val dnt = boolPref("dnt", true)
        if (!rtc && !dnt) return ""
        val sb = StringBuilder()
        sb.append("(function(){try{if(window.__gbPrivacy)return;window.__gbPrivacy=1;")
        if (rtc) {
            sb.append("var N=window.RTCPeerConnection;if(N){var W=function(c,d){var cfg=Object.assign({},c||{});cfg.iceTransportPolicy='relay';return new N(cfg,d)};W.prototype=N.prototype;try{Object.setPrototypeOf(W,N)}catch(e){}try{window.RTCPeerConnection=W}catch(e){}}try{window.webkitRTCPeerConnection=undefined}catch(e){}")
        }
        if (dnt) {
            sb.append("try{var m=document.createElement('meta');m.name='referrer';m.content='no-referrer';(document.head||document.documentElement).appendChild(m)}catch(e){}try{Object.defineProperty(navigator,'doNotTrack',{get:function(){return '1'},configurable:true})}catch(e){}")
        }
        sb.append("}catch(e){}})();")
        return sb.toString()
    }

    private fun errorPage(url: String, description: String): String {
        val u = TextUtils.htmlEncode(url)
        val d = TextUtils.htmlEncode(description)
        return """
            <!DOCTYPE html><html lang="ru"><head><meta charset="utf-8">
            <meta name="viewport" content="width=device-width,initial-scale=1">
            <style>
            body{margin:0;padding:36px 20px;background:#0e1116;color:#e6ebf2;font-family:ui-monospace,monospace}
            h1{color:#6fc3a0;font-size:18px;font-weight:600}
            p{font-size:13px;line-height:1.6;color:#8b95a6;word-break:break-all}
            a{display:inline-block;margin-top:16px;padding:11px 16px;border:1px solid #2a3342;border-radius:10px;color:#6fc3a0;text-decoration:none;background:#1b2230}
            </style></head><body>
            <h1>Ошибка сети</h1>
            <p>$d</p><p>$u</p>
            <a href="$u">Повторить</a>
            </body></html>
        """.trimIndent()
    }

    private fun createTab(url: String?, makeActive: Boolean = true): BrowserTab {
        val wv = WebView(this)
        val refresh = SwipeRefreshLayout(this)
        refresh.setColorSchemeColors(ACCENT)
        refresh.setProgressBackgroundColorSchemeColor(SURFACE)
        refresh.isEnabled = boolPref("swipe_refresh", true)
        val wvParams = ViewGroup.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
        )
        refresh.addView(wv, wvParams)
        val tab = BrowserTab(nextTabId++, wv, refresh)
        configureWebView(tab)
        refresh.setOnRefreshListener {
            if (tab.isHome) {
                refresh.isRefreshing = false
            } else {
                if (boolPref("swipe_refresh", true)) wv.reload()
            }
        }
        tabs.add(tab)
        refresh.visibility = View.GONE
        webContainer.addView(refresh, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
        ))
        if (makeActive) selectTab(tab)
        if (url.isNullOrBlank()) loadBlank(tab) else loadUrl(tab, normalizeInput(url))
        updateTabsUi()
        return tab
    }

    private fun selectTab(tab: BrowserTab) {
        activeTab = tab
        for (t in tabs) {
            t.refresh.visibility = if (t === tab) View.VISIBLE else View.GONE
        }
        updateAddressForActive()
        updateNavButtons()
        updateTabsUi()
    }

    private fun removeTab(tab: BrowserTab) {
        val idx = tabs.indexOf(tab)
        if (idx < 0) return
        val wasActive = tab === activeTab
        tabs.removeAt(idx)
        try {
            tab.webView.stopLoading()
            webContainer.removeView(tab.refresh)
            tab.webView.destroy()
        } catch (_: Exception) {}
        if (tabs.isEmpty()) {
            activeTab = null
            createTab(null)
        } else if (wasActive) {
            val next = tabs[minOf(idx, tabs.size - 1)]
            activeTab = null
            selectTab(next)
        } else {
            updateTabsUi()
        }
        saveTabs()
    }

    private fun loadBlank(tab: BrowserTab) {
        tab.isHome = true
        tab.url = ""
        tab.title = "Новая вкладка"
        tab.webView.loadUrl("about:blank")
        if (tab === activeTab) {
            updateAddressForActive()
            updateNavButtons()
        }
        updateTabsUi()
    }

    private fun loadUrl(tab: BrowserTab, url: String) {
        if (url.isBlank()) return
        tab.isHome = false
        tab.url = url
        tab.webView.loadUrl(url)
        if (tab === activeTab) {
            addressBar.setText(url)
            addressBar.setSelection(addressBar.text.length)
            updateNavButtons()
        }
        updateTabsUi()
    }

    private fun reloadActive() {
        val tab = activeTab ?: return
        if (tab.isHome) loadBlank(tab) else tab.webView.reload()
    }

    private fun updateAddressForActive() {
        if (addressBar.hasFocus()) return
        val tab = activeTab ?: return
        val text = if (tab.isHome) "" else tab.url
        if (addressBar.text.toString() != text) addressBar.setText(text)
    }

    private fun updateNavButtons() {
        val wv = activeTab?.webView
        val canBack = try { wv?.canGoBack() == true } catch (_: Exception) { false }
        val canFwd = try { wv?.canGoForward() == true } catch (_: Exception) { false }
        navBack.alpha = if (canBack) 1f else 0.35f
        navForward.alpha = if (canFwd) 1f else 0.35f
        navTabsLabel.text = "вкладки (${tabs.size})"
    }

    private fun updateTabsUi() {
        navTabsLabel.text = "вкладки (${tabs.size})"
    }

    private fun updateAnonBadge() {
        val show = boolPref("show_anon_badge", true)
        anonBadge.visibility = if (show) View.VISIBLE else View.GONE
        val anon = boolPref("anon_mode", true)
        anonBadge.text = if (anon) "анонимно" else "обычный"
        anonBadge.setTextColor(if (anon) ACCENT else MUTED)
    }

    private fun toggleAnonMode() {
        val next = !boolPref("anon_mode", true)
        prefs.edit().putBoolean("anon_mode", next).apply()
        updateAnonBadge()
        if (next) {
            clearBrowsingData()
            toast("Анонимный режим включён · данные очищены")
        } else {
            toast("Анонимный режим выключен")
        }
        if (settingsVisible) renderSettings()
    }

    private fun clearCookies() {
        try {
            CookieManager.getInstance().removeAllCookies(null)
            CookieManager.getInstance().flush()
        } catch (_: Exception) {}
    }

    private fun clearBrowsingData() {
        clearCookies()
        try { WebStorage.getInstance().deleteAllData() } catch (_: Exception) {}
        try {
            WebViewDatabase.getInstance(this).clearFormData()
            WebViewDatabase.getInstance(this).clearHttpAuthUsernamePassword()
        } catch (_: Exception) {}
        for (t in tabs) {
            try {
                t.webView.clearCache(true)
                t.webView.clearHistory()
            } catch (_: Exception) {}
        }
        blockedTrackers.set(0)
        requestsTotal.set(0)
    }

    private fun saveTabs() {
        if (!boolPref("restore_tabs", false)) return
        if (boolPref("anon_mode", true)) return
        val arr = JSONArray()
        for (t in tabs) {
            if (!t.isHome && (t.url.startsWith("http://") || t.url.startsWith("https://"))) arr.put(t.url)
        }
        prefs.edit().putString("saved_tabs", arr.toString()).apply()
    }

    private fun restoreTabs() {
        val raw = prefs.getString("saved_tabs", null)
        if (raw.isNullOrBlank()) {
            createTab(null)
            return
        }
        var restored = 0
        try {
            val arr = JSONArray(raw)
            for (i in 0 until arr.length()) {
                val u = arr.optString(i)
                if (u.startsWith("http://") || u.startsWith("https://")) {
                    createTab(u)
                    restored++
                }
            }
        } catch (_: Exception) {}
        if (restored == 0 || tabs.isEmpty()) {
            createTab(null)
        } else {
            activeTab?.let { selectTab(it) }
        }
    }

    private fun applySettingsToAllTabs() {
        for (t in tabs) {
            try {
                applyWebSettings(t.webView)
                CookieManager.getInstance().setAcceptThirdPartyCookies(t.webView, !boolPref("block_third_party_cookies", true))
                t.refresh.isEnabled = boolPref("swipe_refresh", true)
            } catch (_: Exception) {}
        }
        updateAnonBadge()
    }

    private fun hideKeyboard() {
        try {
            val imm = getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager
            imm.hideSoftInputFromWindow(addressBar.windowToken, 0)
        } catch (_: Exception) {}
        addressBar.clearFocus()
        updateAddressForActive()
    }

    private fun toast(msg: String) {
        Toast.makeText(this, msg, Toast.LENGTH_SHORT).show()
    }

    private fun menuButton(root: LinearLayout, label: String, color: Int = TEXT, onClick: (() -> Unit)? = null): TextView {
        val tv = TextView(this)
        tv.text = label
        tv.textSize = 14f
        tv.typeface = Typeface.MONOSPACE
        tv.setTextColor(color)
        tv.setPadding(dp(12), dp(13), dp(12), dp(13))
        tv.background = ContextCompat.getDrawable(this, R.drawable.bg_menu_item)
        tv.isClickable = onClick != null
        tv.isFocusable = onClick != null
        if (onClick != null) tv.setOnClickListener { onClick() }
        val lp = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
        lp.topMargin = dp(4)
        root.addView(tv, lp)
        return tv
    }

    private fun divider(root: LinearLayout) {
        val v = View(this)
        v.setBackgroundColor(Color.parseColor("#222b38"))
        val lp = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(1))
        lp.topMargin = dp(8); lp.bottomMargin = dp(8)
        root.addView(v, lp)
    }

    private fun showCustomDialog(title: String, build: (LinearLayout, DialogHandle) -> Unit): DialogHandle {
        val dialog = android.app.Dialog(this)
        dialog.requestWindowFeature(Window.FEATURE_NO_TITLE)
        val handle = DialogHandle(dialog)
        val scroll = ScrollView(this)
        val root = LinearLayout(this)
        root.orientation = LinearLayout.VERTICAL
        root.setPadding(dp(16), dp(14), dp(16), dp(14))
        root.background = ContextCompat.getDrawable(this, R.drawable.bg_dialog)
        val tvTitle = TextView(this)
        tvTitle.text = title
        tvTitle.textSize = 13f
        tvTitle.typeface = Typeface.MONOSPACE
        tvTitle.setTextColor(ACCENT)
        tvTitle.setPadding(0, 0, 0, dp(8))
        root.addView(tvTitle)
        build(root, handle)
        scroll.addView(root)
        dialog.setContentView(scroll)
        dialog.window?.setBackgroundDrawable(ColorDrawable(Color.TRANSPARENT))
        dialog.show()
        dialog.window?.let { w ->
            val width = (resources.displayMetrics.widthPixels * 0.92f).toInt()
            w.setLayout(width, ViewGroup.LayoutParams.WRAP_CONTENT)
            w.setGravity(Gravity.CENTER)
        }
        return handle
    }

    private class DialogHandle(val dialog: android.app.Dialog) {
        fun dismiss() { try { dialog.dismiss() } catch (_: Exception) {} }
    }

    private fun openSettings() {
        if (::aiPanel.isInitialized) aiPanel.visibility = View.GONE
        settingsVisible = true
        settingsScreen.visibility = View.VISIBLE
        progressBar.visibility = View.GONE
        hideKeyboard()
        renderSettings()
        settingsScroll.scrollTo(0, 0)
    }

    private fun closeSettings() {
        if (!settingsVisible) return
        settingsVisible = false
        settingsScreen.visibility = View.GONE
        updateAnonBadge()
    }

    private fun section(root: LinearLayout, title: String) {
        val tv = TextView(this)
        tv.text = title
        tv.textSize = 11f
        tv.typeface = Typeface.MONOSPACE
        tv.setTextColor(MUTED)
        tv.setPadding(dp(4), dp(16), dp(4), dp(4))
        root.addView(tv)
    }

    private fun rowBox(root: LinearLayout): LinearLayout {
        val row = LinearLayout(this)
        row.orientation = LinearLayout.HORIZONTAL
        row.gravity = Gravity.CENTER_VERTICAL
        row.setPadding(dp(12), dp(10), dp(10), dp(10))
        row.background = ContextCompat.getDrawable(this, R.drawable.bg_menu_item)
        val lp = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
        lp.topMargin = dp(5)
        root.addView(row, lp)
        return row
    }

    private fun rowTexts(row: LinearLayout, title: String, desc: String?): LinearLayout {
        val col = LinearLayout(this)
        col.orientation = LinearLayout.VERTICAL
        val t = TextView(this)
        t.text = title
        t.textSize = 14f
        t.typeface = Typeface.MONOSPACE
        t.setTextColor(TEXT)
        col.addView(t)
        if (!desc.isNullOrBlank()) {
            val d = TextView(this)
            d.text = desc
            d.textSize = 11f
            d.typeface = Typeface.MONOSPACE
            d.setTextColor(MUTED)
            d.setPadding(0, dp(2), 0, 0)
            col.addView(d)
        }
        row.addView(col, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        return col
    }

    private fun addSwitch(
        root: LinearLayout,
        title: String,
        desc: String,
        key: String,
        def: Boolean,
        onChange: ((Boolean) -> Unit)? = null
    ) {
        val row = rowBox(root)
        rowTexts(row, title, desc)
        val sw = SwitchCompat(this)
        sw.isChecked = boolPref(key, def)
        sw.setOnCheckedChangeListener { _, checked ->
            prefs.edit().putBoolean(key, checked).apply()
            applySettingsToAllTabs()
            if (key == "anon_mode" && checked) clearBrowsingData()
            if (key == "anon_mode") {
                updateAnonBadge()
                toast(if (checked) "Анонимный режим включён · данные очищены" else "Анонимный режим выключен")
            }
            if (key == "restore_tabs" && !checked) prefs.edit().remove("saved_tabs").apply()
            onChange?.invoke(checked)
        }
        row.addView(sw)
    }

    private fun addChoice(root: LinearLayout, title: String, value: String, onClick: () -> Unit) {
        val row = rowBox(root)
        rowTexts(row, title, null)
        val v = TextView(this)
        v.text = value
        v.textSize = 13f
        v.typeface = Typeface.MONOSPACE
        v.setTextColor(ACCENT)
        v.setPadding(dp(10), 0, dp(4), 0)
        row.addView(v)
        val arrow = TextView(this)
        arrow.text = "›"
        arrow.textSize = 18f
        arrow.setTextColor(MUTED)
        row.addView(arrow)
        row.isClickable = true
        row.setOnClickListener { onClick() }
    }

    private fun addAction(root: LinearLayout, title: String, color: Int = ACCENT, onClick: () -> Unit) {
        menuButton(root, title, color, onClick)
    }

    private fun addInfo(root: LinearLayout, title: String, value: String) {
        val row = rowBox(root)
        rowTexts(row, title, null)
        val v = TextView(this)
        v.text = value
        v.textSize = 12f
        v.typeface = Typeface.MONOSPACE
        v.setTextColor(MUTED)
        row.addView(v)
    }

    private fun renderSettings() {
        settingsContent.removeAllViews()

        section(settingsContent, "ПРИВАТНОСТЬ")
        addSwitch(settingsContent, "Анонимный режим", "Блокировка и очистка данных при включении и выходе", "anon_mode", true)
        addSwitch(settingsContent, "Блокировка трекеров", "Реклама, аналитика и трекеры не загружаются", "block_trackers", true)
        addSwitch(settingsContent, "Запрещать сторонние cookies", "Cookies только для текущего сайта", "block_third_party_cookies", true)
        addSwitch(settingsContent, "Защита WebRTC", "Скрывает локальный IP при WebRTC-запросах", "rtc_guard", true)
        addSwitch(settingsContent, "Do Not Track", "Отправляет сигнал DNT и no-referrer", "dnt", true)
        addSwitch(settingsContent, "Запрещать геолокацию", "Сайты не смогут запросить ваше местоположение", "block_geo", true)
        addSwitch(settingsContent, "Очистка данных при выходе", "Удалять cookies и кэш при закрытии браузера", "clear_on_exit", false)

        section(settingsContent, "БРАУЗЕР")
        addChoice(settingsContent, "Поисковик", currentEngine().name) { showEngineDialog() }
        addSwitch(settingsContent, "JavaScript", "Выполнять скрипты на сайтах", "js_enabled", true)
        addSwitch(settingsContent, "Загружать изображения", "Отключение экономит трафик", "load_images", true)
        addSwitch(settingsContent, "Блокировать всплывающие окна", "Запрещать сайтам открывать новые окна", "block_popups", true)
        addSwitch(settingsContent, "Автовоспроизведение", "Видео и звук запускаются без нажатия", "autoplay_media", false)
        addChoice(settingsContent, "Масштаб текста", "${intPref("text_zoom", 100)}%") { showTextZoomDialog() }
        addSwitch(settingsContent, "Свайп-обновление", "Обновлять страницу жестом сверху вниз", "swipe_refresh", true)
        addSwitch(settingsContent, "Восстанавливать вкладки", "Открывать прежние вкладки после запуска", "restore_tabs", false)

        section(settingsContent, "ИНТЕРФЕЙС")
        addSwitch(settingsContent, "Бейдж анонимности", "Показывать индикатор рядом с адресной строкой", "show_anon_badge", true)
        addSwitch(settingsContent, "Прогресс-бар", "Тонкая полоса загрузки сверху", "show_progress", true)

        section(settingsContent, "ДАННЫЕ")
        addInfo(settingsContent, "Заблокировано трекеров", blockedTrackers.get().toString())
        addInfo(settingsContent, "Обработано запросов", requestsTotal.get().toString())
        addAction(settingsContent, "Очистить cookies", TEXT) {
            clearCookies()
            toast("Cookies очищены")
        }
        addAction(settingsContent, "Очистить кэш", TEXT) {
            for (t in tabs) {
                try { t.webView.clearCache(true) } catch (_: Exception) {}
            }
            toast("Кэш очищен")
        }
        addAction(settingsContent, "Очистить все данные", RED) {
            clearBrowsingData()
            prefs.edit().remove("saved_tabs").apply()
            renderSettings()
            toast("Все данные очищены")
        }
        addAction(settingsContent, "Сбросить настройки", RED) {
            prefs.edit().clear().apply()
            engineId = "ddg-lite"
            applySettingsToAllTabs()
            updateAnonBadge()
            renderSettings()
            toast("Настройки сброшены")
        }

        section(settingsContent, "О БРАУЗЕРЕ")
        addInfo(settingsContent, "Go Browser Mobile", "1.1.0")
        addInfo(settingsContent, "Режим", "быстр / анонимен")
    }

    private fun showTextZoomDialog() {
        val values = listOf(80, 90, 100, 110, 120, 130)
        showCustomDialog("Масштаб текста") { root, h ->
            val current = intPref("text_zoom", 100)
            for (v in values) {
                val mark = if (v == current) "  [x]" else ""
                menuButton(root, "$v%$mark", if (v == current) ACCENT else TEXT) {
                    prefs.edit().putInt("text_zoom", v).apply()
                    applySettingsToAllTabs()
                    h.dismiss()
                    if (settingsVisible) renderSettings()
                }
            }
        }
    }

    private fun showMenu() {
        val handle = showCustomDialog("меню") { root, h ->
            menuButton(root, "новая вкладка") { h.dismiss(); createTab(null) }
            menuButton(root, "вкладки (${tabs.size})") { h.dismiss(); showTabsDialog() }
            menuButton(root, "обновить") { h.dismiss(); reloadActive() }
            menuButton(root, "настройки") { h.dismiss(); openSettings() }
            divider(root)
            menuButton(root, "анонимный режим: ${if (boolPref("anon_mode", true)) "вкл [x]" else "выкл [ ]"}") {
                h.dismiss(); toggleAnonMode()
            }
            menuButton(root, "поисковик: ${currentEngine().name} ›") {
                h.dismiss(); showEngineDialog()
            }
            menuButton(root, "стереть все данные", RED) {
                h.dismiss(); clearBrowsingData(); toast("Данные очищены")
            }
            divider(root)
            menuButton(root, "заблокировано трекеров: ${blockedTrackers.get()}", MUTED)
            menuButton(root, "запросов обработано: ${requestsTotal.get()}", MUTED)
            divider(root)
            menuButton(root, "Go Browser Mobile 1.2.0", MUTED)
            menuButton(root, "быстр / анонимен / с ИИ", MUTED)
        }
    }

    private fun showEngineDialog() {
        showCustomDialog("Поисковик") { root, h ->
            for (e in engines.values) {
                val mark = if (e.id == engineId) "  [x]" else ""
                menuButton(root, "${e.name}$mark", if (e.id == engineId) ACCENT else TEXT) {
                    engineId = e.id
                    prefs.edit().putString("engine", e.id).apply()
                    h.dismiss()
                    if (settingsVisible) renderSettings()
                    toast("Поисковик: ${e.name}")
                }
            }
        }
    }

    private fun showTabsDialog() {
        showCustomDialog("Вкладки") { root, h ->
            for (tab in tabs.toList()) {
                val row = LinearLayout(this)
                row.orientation = LinearLayout.HORIZONTAL
                row.gravity = Gravity.CENTER_VERTICAL
                row.setPadding(dp(10), dp(10), dp(6), dp(10))
                row.background = ContextCompat.getDrawable(this, R.drawable.bg_menu_item)
                val info = LinearLayout(this)
                info.orientation = LinearLayout.VERTICAL
                val title = TextView(this)
                title.text = tab.title.ifBlank { "Новая вкладка" }
                title.textSize = 13.5f
                title.typeface = Typeface.MONOSPACE
                title.setTextColor(if (tab === activeTab) ACCENT else TEXT)
                title.maxLines = 1
                title.ellipsize = TextUtils.TruncateAt.END
                val sub = TextView(this)
                sub.text = if (tab.isHome) "Новая вкладка" else tab.url
                sub.textSize = 10.5f
                sub.typeface = Typeface.MONOSPACE
                sub.setTextColor(MUTED)
                sub.maxLines = 1
                sub.ellipsize = TextUtils.TruncateAt.END
                info.addView(title)
                info.addView(sub)
                row.addView(info, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
                val close = TextView(this)
                close.text = "×"
                close.textSize = 24f
                close.typeface = Typeface.MONOSPACE
                close.setTextColor(RED)
                close.setPadding(dp(12), dp(4), dp(12), dp(4))
                close.isClickable = true
                close.setOnClickListener {
                    h.dismiss()
                    removeTab(tab)
                    if (tabs.isNotEmpty()) showTabsDialog()
                }
                row.addView(close)
                row.isClickable = true
                row.setOnClickListener {
                    h.dismiss()
                    selectTab(tab)
                }
                val lp = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
                lp.topMargin = dp(4)
                root.addView(row, lp)
            }
            divider(root)
            menuButton(root, "+ новая вкладка", ACCENT) {
                h.dismiss(); createTab(null)
            }
        }
    }

    // ---------- ИИ-помощник GigaChat-2-Max ----------
    private fun initAi() {
        aiPanel = findViewById(R.id.aiPanel)
        aiChat = findViewById(R.id.aiChat)
        aiScroll = findViewById(R.id.aiScroll)
        aiInput = findViewById(R.id.aiInput)
        findViewById<TextView>(R.id.aiOpenBtn).setOnClickListener {
            closeSettings()
            showAiPanel()
        }
        findViewById<TextView>(R.id.aiClose).setOnClickListener { closeAiPanel() }
        findViewById<TextView>(R.id.aiKeyBtn).setOnClickListener { showAiKeyDialog() }
        findViewById<TextView>(R.id.aiSend).setOnClickListener { sendAiFromInput() }
        findViewById<TextView>(R.id.aiChipSummary).setOnClickListener {
            askAi("Кратко перескажи текущую страницу и выдели главное.", true)
        }
        findViewById<TextView>(R.id.aiChipTranslate).setOnClickListener {
            askAi("Переведи на русский язык выделенный фрагмент или текст текущей страницы (если он уже на русском — объясни смысл).", true)
        }
        findViewById<TextView>(R.id.aiChipExplain).setOnClickListener {
            askAi("Объясни простыми словами, о чём эта страница, и назови главные мысли.", true)
        }
        aiInput.setOnEditorActionListener { _, actionId, event ->
            if (actionId == EditorInfo.IME_ACTION_SEND || (event != null && event.keyCode == KeyEvent.KEYCODE_ENTER && !event.isShiftPressed)) {
                sendAiFromInput()
                true
            } else false
        }
    }

    private fun showAiPanel() {
        aiPanel.visibility = View.VISIBLE
        progressBar.visibility = View.GONE
        hideKeyboard()
        if (aiChat.childCount == 0) {
            addAiMessage("assistant", "Привет! Я — GigaChat-2-Max внутри Go Browser. Могу кратко пересказать страницу, перевести текст, объяснить тему или ответить на вопрос с учётом открытой страницы.\n\nДля ответов нужен ключ GigaChat (auth_key) — нажми «ключ» вверху и вставь его. Ключ хранится только на этом устройстве.")
        }
        aiScroll.post { aiScroll.fullScroll(View.FOCUS_DOWN) }
    }

    private fun closeAiPanel() {
        if (!::aiPanel.isInitialized) return
        aiPanel.visibility = View.GONE
        try {
            val imm = getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager
            imm.hideSoftInputFromWindow(aiInput.windowToken, 0)
        } catch (_: Exception) {}
        aiInput.clearFocus()
        updateAddressForActive()
    }

    private fun addAiMessage(role: String, text: String) {
        val tv = TextView(this)
        tv.text = text
        tv.textSize = 13.5f
        tv.typeface = Typeface.MONOSPACE
        tv.setTextColor(if (role == "user") TEXT else ACCENT)
        tv.setTextIsSelectable(true)
        tv.setPadding(dp(12), dp(10), dp(12), dp(10))
        tv.background = ContextCompat.getDrawable(this, R.drawable.bg_menu_item)
        val lp = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
        lp.topMargin = dp(8)
        aiChat.addView(tv, lp)
        aiScroll.post { aiScroll.fullScroll(View.FOCUS_DOWN) }
    }

    private fun sendAiFromInput() {
        val text = aiInput.text.toString().trim()
        if (text.isEmpty()) return
        aiInput.setText("")
        askAi(text, true)
    }

    private fun setAiBusyUi(busy: Boolean) {
        val send = findViewById<TextView>(R.id.aiSend)
        send.alpha = if (busy) 0.4f else 1f
        send.isEnabled = !busy
    }

    private fun askAi(prompt: String, withPage: Boolean) {
        if (aiBusy) {
            toast("Подожди, GigaChat ещё отвечает")
            return
        }
        if (prefs.getString("gigachat_key", "").isNullOrBlank()) {
            toast("Сначала укажи ключ GigaChat (кнопка «ключ»)")
            showAiKeyDialog()
            return
        }
        addAiMessage("user", prompt)
        aiHistory.add("user" to prompt)
        aiBusy = true
        setAiBusyUi(true)
        val tab = activeTab
        if (!withPage || tab == null || tab.isHome) {
            runAiRequest("")
            return
        }
        val js = """(function(){try{var s=window.getSelection?String(window.getSelection()):'';var t=(document.body&&document.body.innerText)||'';return JSON.stringify({title:document.title||'',sel:s.slice(0,1500),text:t.replace(/\s+/g,' ').slice(0,6000)});}catch(e){return '{}';}})()"""
        try {
            tab.webView.evaluateJavascript(js) { raw ->
                var ctx = ""
                try {
                    val decoded = JSONTokener(raw ?: "{}").nextValue()
                    val obj = JSONObject(if (decoded is String) decoded else "{}")
                    val title = obj.optString("title")
                    val sel = obj.optString("sel").trim()
                    val body = obj.optString("text").trim()
                    val sb = StringBuilder()
                    sb.append("Страница: ").append(tab.title.ifBlank { title.ifBlank { "без названия" } }).append("\n")
                    sb.append("URL: ").append(tab.url).append("\n")
                    if (sel.isNotEmpty()) sb.append("Выделено пользователем: ").append(sel).append("\n")
                    if (body.isNotEmpty()) sb.append("Текст страницы: ").append(body)
                    ctx = sb.toString()
                } catch (_: Exception) {}
                val context = if (ctx.isNotBlank()) ctx else "Страница: ${tab.title}\nURL: ${tab.url}"
                runAiRequest(context)
            }
        } catch (_: Exception) {
            runAiRequest("")
        }
    }

    private fun runAiRequest(pageContext: String) {
        val key = prefs.getString("gigachat_key", "") ?: ""
        val scope = (prefs.getString("gigachat_scope", "") ?: "").ifBlank { "GIGACHAT_API_PERS" }
        val model = (prefs.getString("gigachat_model", "") ?: "").ifBlank { "GigaChat-2-Max" }
        val history = aiHistory.toList()
        Thread {
            try {
                val answer = gigaChatComplete(key, scope, model, pageContext, history)
                aiUi.post {
                    if (isFinishing || isDestroyed) return@post
                    aiHistory.add("assistant" to answer)
                    addAiMessage("assistant", answer)
                    aiBusy = false
                    setAiBusyUi(false)
                }
            } catch (e: Exception) {
                aiUi.post {
                    if (isFinishing || isDestroyed) return@post
                    if (aiHistory.isNotEmpty() && aiHistory.last().first == "user") aiHistory.removeAt(aiHistory.size - 1)
                    addAiMessage("assistant", "Не получилось: ${friendlyAiError(e)}")
                    aiBusy = false
                    setAiBusyUi(false)
                }
            }
        }.start()
    }

    private fun friendlyAiError(e: Exception): String {
        val m = e.message ?: return "ошибка сети"
        if (m.contains("временно ограничил", true) || m.contains("429")) return "GigaChat временно ограничил частоту запросов. Подожди пару секунд и попробуй снова."
        return m
    }

    private fun gigaChatComplete(key: String, scope: String, model: String, pageContext: String, history: List<Pair<String, String>>): String {
        val sys = StringBuilder()
        sys.append("Ты — ИИ-помощник GigaChat-2-Max (модель GigaChat-2-Max от Сбера) внутри мобильного браузера Go Browser. Отвечай по-русски, кратко и по делу, помогай с текстом страницы: пересказ, перевод, объяснение, вопросы. Не выдумывай факты, которых нет в тексте.\n")
        if (pageContext.isNotBlank()) sys.append("\nКонтекст открытой страницы:\n").append(pageContext.take(9000))
        val body = JSONObject()
        body.put("model", model)
        val arr = JSONArray()
        arr.put(JSONObject().put("role", "system").put("content", sys.toString()))
        for ((role, content) in history.takeLast(12)) {
            arr.put(JSONObject().put("role", role).put("content", content))
        }
        body.put("messages", arr)
        body.put("temperature", 0.35)
        body.put("max_tokens", 2000)
        val chatUrl = "https://gigachat.devices.sberbank.ru/api/v1/chat/completions"
        var token = ensureGigaToken(key, scope, false)
        var res = aiHttp(chatUrl, "POST",
            mapOf("Authorization" to "Bearer $token", "Content-Type" to "application/json", "Accept" to "application/json"),
            body.toString())
        if (res.first == 401 || res.first == 403) {
            token = ensureGigaToken(key, scope, true)
            res = aiHttp(chatUrl, "POST",
                mapOf("Authorization" to "Bearer $token", "Content-Type" to "application/json", "Accept" to "application/json"),
                body.toString())
        }
        if (res.first == 429 || res.first >= 500) {
            try { Thread.sleep(2000) } catch (_: InterruptedException) {}
            res = aiHttp(chatUrl, "POST",
                mapOf("Authorization" to "Bearer $token", "Content-Type" to "application/json", "Accept" to "application/json"),
                body.toString())
        }
        val (code, text) = res
        if (code !in 200..299) {
            if (code == 429) throw Exception("GigaChat временно ограничил частоту запросов")
            val msg = try { JSONObject(text).optString("message").ifBlank { "HTTP $code" } } catch (_: Exception) { "HTTP $code" }
            throw Exception(msg)
        }
        val root = JSONObject(text)
        val choices = root.optJSONArray("choices")
        val content = choices?.optJSONObject(0)?.optJSONObject("message")?.optString("content") ?: ""
        if (content.isBlank()) throw Exception("GigaChat вернул пустой ответ")
        return content
    }

    @Synchronized
    private fun ensureGigaToken(key: String, scope: String, force: Boolean): String {
        if (!force && gigaToken.isNotBlank() && System.currentTimeMillis() < gigaTokenExp - 60000) return gigaToken
        val form = "scope=" + URLEncoder.encode(scope, "UTF-8")
        val res = aiHttp("https://ngw.devices.sberbank.ru:9443/api/v2/oauth", "POST",
            mapOf(
                "Authorization" to "Basic $key",
                "RqUID" to UUID.randomUUID().toString(),
                "Content-Type" to "application/x-www-form-urlencoded",
                "Accept" to "application/json"
            ),
            form)
        if (res.first !in 200..299) {
            val msg = try { JSONObject(res.second).optString("message").ifBlank { "HTTP ${res.first}" } } catch (_: Exception) { "HTTP ${res.first}" }
            throw Exception("GigaChat OAuth: $msg")
        }
        val obj = JSONObject(res.second)
        val tok = obj.optString("access_token")
        if (tok.isBlank()) throw Exception("GigaChat OAuth: пустой токен")
        gigaToken = tok
        val exp = obj.optLong("expires_at", 0L)
        gigaTokenExp = if (exp > 0) exp else System.currentTimeMillis() + 25 * 60000L
        return tok
    }

    private fun aiHttp(url: String, method: String, headers: Map<String, String>, body: String?): Pair<Int, String> {
        var conn: HttpsURLConnection? = null
        try {
            val c = URL(url).openConnection() as HttpsURLConnection
            conn = c
            c.sslSocketFactory = aiSsl.socketFactory
            c.connectTimeout = 30000
            c.readTimeout = 90000
            c.requestMethod = method
            c.instanceFollowRedirects = false
            for ((k, v) in headers) c.setRequestProperty(k, v)
            if (body != null) {
                c.doOutput = true
                c.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
            }
            val code = c.responseCode
            val stream = if (code in 200..299) c.inputStream else c.errorStream
            val text = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() } ?: ""
            return Pair(code, text)
        } catch (e: SSLHandshakeException) {
            throw Exception("Не удалось проверить сертификат GigaChat: ${e.message ?: "SSL ошибка"}")
        } catch (e: SocketTimeoutException) {
            throw Exception("GigaChat не ответил вовремя. Попробуй ещё раз")
        } catch (e: Exception) {
            throw Exception(e.message ?: "ошибка сети")
        } finally {
            try { conn?.disconnect() } catch (_: Exception) {}
        }
    }

    private fun buildAiSsl(): SSLContext {
        val ks = KeyStore.getInstance(KeyStore.getDefaultType())
        ks.load(null, null)
        val cf = CertificateFactory.getInstance("X.509")
        for (name in listOf("russian_trusted_root_ca.pem", "russian_trusted_sub_ca.pem", "russian_trusted_sub_ca_2024.pem")) {
            try {
                assets.open("certs/$name").use { input ->
                    val cert = cf.generateCertificate(input) as X509Certificate
                    ks.setCertificateEntry(name, cert)
                }
            } catch (_: Exception) {}
        }
        val tmfExtra = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm())
        tmfExtra.init(ks)
        val extra = tmfExtra.trustManagers.filterIsInstance<X509TrustManager>().firstOrNull()
        val tmfSys = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm())
        tmfSys.init(null as KeyStore?)
        val system = tmfSys.trustManagers.filterIsInstance<X509TrustManager>().first()
        val ctx = SSLContext.getInstance("TLS")
        if (extra != null) ctx.init(null, arrayOf(MultiTrust(system, extra)), SecureRandom()) else ctx.init(null, null, SecureRandom())
        return ctx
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
            } catch (_: Exception) {
                extra.checkServerTrusted(chain, authType)
            }
        }

        override fun getAcceptedIssuers(): Array<X509Certificate> =
            system.acceptedIssuers + extra.acceptedIssuers
    }

    private fun aiField(root: LinearLayout, hint: String, value: String, password: Boolean): EditText {
        val et = EditText(this)
        et.hint = hint
        et.setText(value)
        et.textSize = 12.5f
        et.typeface = Typeface.MONOSPACE
        et.setTextColor(TEXT)
        et.setHintTextColor(MUTED)
        et.background = ContextCompat.getDrawable(this, R.drawable.bg_address)
        et.setPadding(dp(10), dp(10), dp(10), dp(10))
        et.inputType = if (password) InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD else InputType.TYPE_CLASS_TEXT
        et.isSingleLine = true
        val lp = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
        lp.topMargin = dp(6)
        root.addView(et, lp)
        return et
    }

    private fun showAiKeyDialog() {
        showCustomDialog("Ключ GigaChat-2-Max") { root, h ->
            val keyEt = aiField(root, "auth_key из личного кабинета GigaChat", prefs.getString("gigachat_key", "") ?: "", true)
            val scopeEt = aiField(root, "scope", prefs.getString("gigachat_scope", "GIGACHAT_API_PERS") ?: "GIGACHAT_API_PERS", false)
            val modelEt = aiField(root, "модель", prefs.getString("gigachat_model", "GigaChat-2-Max") ?: "GigaChat-2-Max", false)
            val note = TextView(this)
            note.text = "Ключ хранится только на этом устройстве и не попадает в APK. Модель по умолчанию — GigaChat-2-Max."
            note.textSize = 10.5f
            note.typeface = Typeface.MONOSPACE
            note.setTextColor(MUTED)
            note.setPadding(dp(2), dp(8), dp(2), dp(2))
            root.addView(note)
            menuButton(root, "сохранить", ACCENT) {
                val k = keyEt.text.toString().trim()
                if (k.isEmpty()) {
                    toast("Вставь ключ auth_key")
                    return@menuButton
                }
                prefs.edit()
                    .putString("gigachat_key", k)
                    .putString("gigachat_scope", scopeEt.text.toString().trim().ifBlank { "GIGACHAT_API_PERS" })
                    .putString("gigachat_model", modelEt.text.toString().trim().ifBlank { "GigaChat-2-Max" })
                    .apply()
                gigaToken = ""
                gigaTokenExp = 0L
                h.dismiss()
                toast("Ключ сохранён · модель GigaChat-2-Max")
            }
            menuButton(root, "убрать ключ", RED) {
                prefs.edit().remove("gigachat_key").apply()
                gigaToken = ""
                gigaTokenExp = 0L
                h.dismiss()
                toast("Ключ удалён с устройства")
            }
        }
    }
}
