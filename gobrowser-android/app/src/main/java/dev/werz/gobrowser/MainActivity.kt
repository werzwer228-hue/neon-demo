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
import android.text.Editable
import android.text.TextUtils
import android.text.TextWatcher
import android.view.Gravity
import android.view.KeyEvent
import android.view.View
import android.view.ViewGroup
import android.view.Window
import android.view.WindowManager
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
import androidx.core.content.ContextCompat
import androidx.swiperefreshlayout.widget.SwipeRefreshLayout
import java.io.ByteArrayInputStream
import java.net.URLEncoder
import java.util.concurrent.atomic.AtomicInteger

class MainActivity : AppCompatActivity() {

    private class Engine(val id: String, val name: String, val action: String, val param: String)

    private class BrowserTab(val id: Long, val webView: WebView, val refresh: SwipeRefreshLayout) {
        var title: String = "Новая вкладка"
        var url: String = ""
        var isHome: Boolean = true
    }

    companion object {
        private const val HOME_URL = "https://gobrowser.home/"
        private val TRACKER_DOMAINS = listOf(
            "doubleclick.net", "googlesyndication.com", "google-analytics.com", "googletagmanager.com",
            "googleadservices.com", "googletagservices.com", "scorecardresearch.com", "quantserve.com",
            "criteo.com", "taboola.com", "outbrain.com", "adsrvr.org", "adnxs.com", "rubiconproject.com",
            "pubmatic.com", "openx.net", "casalemedia.com", "amazon-adsystem.com", "hotjar.com",
            "clarity.ms", "yandex-metrica.com", "mc.yandex.ru", "facebook.net", "connect.facebook.net",
            "analytics.google.com", "stats.g.doubleclick.net", "pixel.facebook.com", "bat.bing.com"
        )
        private val ACCENT = Color.parseColor("#00ff7f")
        private val TEXT = Color.parseColor("#d8ffe9")
        private val MUTED = Color.parseColor("#6fb893")
        private val BG = Color.parseColor("#030806")
        private val PANEL = Color.parseColor("#050d0a")
        private val SURFACE = Color.parseColor("#081710")
        private val RED = Color.parseColor("#ff7a7a")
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

    private val tabs = mutableListOf<BrowserTab>()
    private var activeTab: BrowserTab? = null
    private var nextTabId = 1L

    private val blockedTrackers = AtomicInteger(0)
    private val requestsTotal = AtomicInteger(0)

    private val prefs by lazy { getSharedPreferences("gobrowser", Context.MODE_PRIVATE) }
    @Volatile private var anonMode: Boolean = true
    private var engineId: String = "ddg-lite"

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density + 0.5f).toInt()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = BG
        window.navigationBarColor = PANEL
        setContentView(R.layout.activity_main)

        anonMode = prefs.getBoolean("anon_mode", true)
        engineId = prefs.getString("engine", "ddg-lite") ?: "ddg-lite"
        if (!engines.containsKey(engineId)) engineId = "ddg-lite"

        webContainer = findViewById(R.id.webContainer)
        progressBar = findViewById(R.id.progressBar)
        addressBar = findViewById(R.id.addressBar)
        anonBadge = findViewById(R.id.anonBadge)
        navBack = findViewById(R.id.nav_back)
        navForward = findViewById(R.id.nav_forward)
        navTabsLabel = findViewById(R.id.navTabsLabel)

        val navHome = findViewById<LinearLayout>(R.id.nav_home)
        val navTabs = findViewById<LinearLayout>(R.id.nav_tabs)
        val navMenu = findViewById<LinearLayout>(R.id.nav_menu)

        navBack.setOnClickListener {
            val wv = activeTab?.webView ?: return@setOnClickListener
            if (wv.canGoBack()) wv.goBack()
        }
        navForward.setOnClickListener {
            val wv = activeTab?.webView ?: return@setOnClickListener
            if (wv.canGoForward()) wv.goForward()
        }
        navHome.setOnClickListener { goHomeActive() }
        navTabs.setOnClickListener { showTabsDialog() }
        navMenu.setOnClickListener { showMenu() }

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
                addressBar.post { addressBar.selectAll() }
            }
        }

        updateAnonBadge()

        val startUrl = intent?.data?.toString()
        if (!startUrl.isNullOrBlank() && (startUrl.startsWith("http://") || startUrl.startsWith("https://"))) {
            createTab(startUrl)
        } else {
            createTab(null)
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        val url = intent.data?.toString() ?: return
        if (url.startsWith("http://") || url.startsWith("https://")) {
            if (activeTab?.isHome == true && activeTab?.webView?.canGoBack() == false) {
                loadUrl(activeTab!!, url)
            } else {
                createTab(url)
            }
        }
    }

    override fun onBackPressed() {
        val tab = activeTab
        val wv = tab?.webView
        if (wv != null && wv.canGoBack()) {
            wv.goBack()
            return
        }
        if (tab != null && !tab.isHome) {
            goHomeActive()
            return
        }
        super.onBackPressed()
    }

    override fun onDestroy() {
        if (anonMode) clearBrowsingData()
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

    private fun currentEngine(): Engine = engines[engineId] ?: engines.values.first()

    private fun homeHtml(): String {
        val raw = assets.open("home.html").bufferedReader(Charsets.UTF_8).use { it.readText() }
        val e = currentEngine()
        return raw
            .replace("__ENGINE_ACTION__", TextUtils.htmlEncode(e.action))
            .replace("__ENGINE_PARAM__", TextUtils.htmlEncode(e.param))
            .replace("__ENGINE_NAME__", TextUtils.htmlEncode(e.name))
    }

    private fun isHomeUrl(url: String?): Boolean {
        if (url.isNullOrBlank()) return true
        return url == HOME_URL || url == "about:blank" || url.startsWith(HOME_URL)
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
        val tab = activeTab ?: createTab(null)
        loadUrl(tab, url)
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun configureWebView(tab: BrowserTab) {
        val wv = tab.webView
        val s = wv.settings
        s.javaScriptEnabled = true
        s.domStorageEnabled = true
        s.databaseEnabled = true
        s.setGeolocationEnabled(false)
        s.javaScriptCanOpenWindowsAutomatically = false
        s.setSupportMultipleWindows(false)
        s.allowFileAccess = false
        s.allowContentAccess = false
        s.loadsImagesAutomatically = true
        s.mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
        s.mediaPlaybackRequiresUserGesture = true
        s.cacheMode = WebSettings.LOAD_DEFAULT
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            try { s.safeBrowsingEnabled = false } catch (_: Exception) {}
        }
        val defaultUa = s.userAgentString ?: ""
        var ua = defaultUa.replace("; wv", "").replace(Regex("Version/\\d+(\\.\\d+)*\\s*"), "")
        if (!ua.contains("Mobile")) ua += " Mobile"
        s.userAgentString = ua

        val cm = CookieManager.getInstance()
        cm.setAcceptCookie(true)
        cm.setAcceptThirdPartyCookies(wv, false)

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
                    val local = host == "localhost" || host == "127.0.0.1" || host == "::1" || host == "gobrowser.home"
                    if (!local) {
                        requestsTotal.incrementAndGet()
                        if (anonMode && isTrackerHost(host)) {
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
                if (anonMode && !t.isHome && !url.isNullOrBlank()) {
                    view?.evaluateJavascript(privacyJs(), null)
                }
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
                progressBar.progress = newProgress
                progressBar.visibility = if (newProgress in 1..99) View.VISIBLE else View.GONE
            }

            override fun onReceivedTitle(view: WebView?, title: String?) {
                val t = tabOf(view) ?: return
                if (!t.isHome && !title.isNullOrBlank()) t.title = title
            }

            override fun onGeolocationPermissionsShowPrompt(origin: String?, callback: android.webkit.GeolocationPermissions.Callback?) {
                callback?.invoke(origin, false, false)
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

    private fun privacyJs(): String = """
        (function(){try{
          if(window.__gbPrivacy)return; window.__gbPrivacy=1;
          var N=window.RTCPeerConnection;
          if(N){
            var W=function(c,d){var cfg=Object.assign({},c||{});cfg.iceTransportPolicy='relay';return new N(cfg,d)};
            W.prototype=N.prototype; try{Object.setPrototypeOf(W,N)}catch(e){} try{window.RTCPeerConnection=W}catch(e){}
          }
          if(window.webkitRTCPeerConnection){try{window.webkitRTCPeerConnection=undefined}catch(e){}}
          try{var m=document.createElement('meta');m.name='referrer';m.content='no-referrer';(document.head||document.documentElement).appendChild(m)}catch(e){}
          try{Object.defineProperty(navigator,'doNotTrack',{get:function(){return '1'},configurable:true})}catch(e){}
        }catch(e){}})();
    """.trimIndent()

    private fun errorPage(url: String, description: String): String {
        val u = TextUtils.htmlEncode(url)
        val d = TextUtils.htmlEncode(description)
        return """
            <!DOCTYPE html><html lang="ru"><head><meta charset="utf-8">
            <meta name="viewport" content="width=device-width,initial-scale=1">
            <style>
            body{margin:0;padding:36px 20px;background:#030806;color:#d8ffe9;font-family:ui-monospace,monospace}
            h1{color:#00ff7f;font-size:20px}
            p{font-size:13px;line-height:1.6;color:#6fb893;word-break:break-all}
            a{display:inline-block;margin-top:16px;padding:12px 16px;border:1px solid #00ff7f;border-radius:10px;color:#00ff7f;text-decoration:none}
            </style></head><body>
            <h1>[ ошибка сети ]</h1>
            <p>$d</p><p>$u</p>
            <a href="$u">повторить</a>
            </body></html>
        """.trimIndent()
    }

    private fun createTab(url: String?, makeActive: Boolean = true): BrowserTab {
        val wv = WebView(this)
        val refresh = SwipeRefreshLayout(this)
        refresh.setColorSchemeColors(ACCENT)
        refresh.setProgressBackgroundColorSchemeColor(SURFACE)
        val wvParams = SwipeRefreshLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
        )
        refresh.addView(wv, wvParams)
        val tab = BrowserTab(nextTabId++, wv, refresh)
        configureWebView(tab)
        refresh.setOnRefreshListener {
            if (tab.isHome) {
                loadHome(tab)
                refresh.isRefreshing = false
            } else {
                wv.reload()
            }
        }
        tabs.add(tab)
        refresh.visibility = View.GONE
        webContainer.addView(refresh, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
        ))
        if (makeActive) selectTab(tab)
        if (url.isNullOrBlank()) loadHome(tab) else loadUrl(tab, normalizeInput(url))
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
    }

    private fun loadHome(tab: BrowserTab) {
        tab.isHome = true
        tab.url = ""
        tab.title = "Новая вкладка"
        tab.webView.loadDataWithBaseURL(HOME_URL, homeHtml(), "text/html", "utf-8", null)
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

    private fun goHomeActive() {
        val tab = activeTab ?: createTab(null)
        loadHome(tab)
        hideKeyboard()
    }

    private fun reloadActive() {
        val tab = activeTab ?: return
        if (tab.isHome) loadHome(tab) else tab.webView.reload()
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
        anonBadge.text = if (anonMode) "[ анонимен ]" else "[ обычный ]"
        anonBadge.setTextColor(if (anonMode) ACCENT else MUTED)
    }

    private fun toggleAnonMode() {
        anonMode = !anonMode
        prefs.edit().putBoolean("anon_mode", anonMode).apply()
        updateAnonBadge()
        if (anonMode) {
            clearBrowsingData()
            toast("Анонимный режим включён · данные очищены")
        } else {
            toast("Анонимный режим выключен")
        }
    }

    private fun clearBrowsingData() {
        try {
            CookieManager.getInstance().removeAllCookies(null)
            CookieManager.getInstance().flush()
        } catch (_: Exception) {}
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
        tv.setPadding(dp(10), dp(13), dp(10), dp(13))
        tv.background = ContextCompat.getDrawable(this, R.drawable.bg_menu_item)
        tv.isClickable = onClick != null
        tv.isFocusable = onClick != null
        if (onClick != null) tv.setOnClickListener { onClick() }
        val lp = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
        lp.topMargin = dp(3)
        root.addView(tv, lp)
        return tv
    }

    private fun divider(root: LinearLayout) {
        val v = View(this)
        v.setBackgroundColor(Color.parseColor("#2600ff7f"))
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

    private fun showMenu() {
        val handle = showCustomDialog("[ меню ]") { root, h ->
            menuButton(root, "[ новая вкладка ]") { h.dismiss(); createTab(null) }
            menuButton(root, "[ вкладки (${tabs.size}) ]") { h.dismiss(); showTabsDialog() }
            menuButton(root, "[ обновить ]") { h.dismiss(); reloadActive() }
            menuButton(root, "[ на главную ]") { h.dismiss(); goHomeActive() }
            divider(root)
            menuButton(root, "анонимный режим: ${if (anonMode) "вкл [x]" else "выкл [ ]"}") {
                h.dismiss(); toggleAnonMode(); showMenu()
            }
            menuButton(root, "поисковик: ${currentEngine().name} ›") {
                h.dismiss(); showEngineDialog()
            }
            menuButton(root, "стереть все данные", RED) {
                h.dismiss(); clearBrowsingData(); toast("Данные очищены")
            }
            divider(root)
            menuButton(root, "[+] заблокировано трекеров: ${blockedTrackers.get()}", MUTED)
            menuButton(root, "[+] запросов обработано: ${requestsTotal.get()}", MUTED)
            divider(root)
            menuButton(root, "Go Browser Mobile 1.0.0", MUTED)
            menuButton(root, "быстр / анонимен", MUTED)
        }
    }

    private fun showEngineDialog() {
        showCustomDialog("[ поисковик ]") { root, h ->
            for (e in engines.values) {
                val mark = if (e.id == engineId) " [x]" else ""
                menuButton(root, "${e.name}$mark", if (e.id == engineId) ACCENT else TEXT) {
                    engineId = e.id
                    prefs.edit().putString("engine", e.id).apply()
                    h.dismiss()
                    for (t in tabs) if (t.isHome) loadHome(t)
                    toast("Поисковик: ${e.name}")
                }
            }
        }
    }

    private fun showTabsDialog() {
        showCustomDialog("[ вкладки ]") { root, h ->
            for (tab in tabs.toList()) {
                val row = LinearLayout(this)
                row.orientation = LinearLayout.HORIZONTAL
                row.gravity = Gravity.CENTER_VERTICAL
                row.setPadding(dp(8), dp(9), dp(6), dp(9))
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
                sub.text = if (tab.isHome) "Go Browser — стартовая" else tab.url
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
            menuButton(root, "[ + новая вкладка ]", ACCENT) {
                h.dismiss(); createTab(null)
            }
        }
    }
}
