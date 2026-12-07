using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;

namespace warz_stats_console;

public partial class MainWindow : Window
{
    private static readonly string ConfigDir =
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "warz_stats");
    private static readonly string ConfigFile = Path.Combine(ConfigDir, "config.json");
    private static readonly HttpClient Http = new() { Timeout = TimeSpan.FromSeconds(30) };

    private List<Visit> _all = new();
    private Visit _selected;

    public MainWindow()
    {
        InitializeComponent();
        LoadConfig();
        FilesList.SelectionChanged += (_, _) =>
        {
            if (FilesList.SelectedItem is Visit v) ShowDetails(v);
        };
    }

    // ---------- настройки ----------

    private void LoadConfig()
    {
        try
        {
            if (!File.Exists(ConfigFile)) return;
            var cfg = JsonSerializer.Deserialize<Config>(File.ReadAllText(ConfigFile));
            if (cfg == null) return;
            WorkerUrlBox.Text = cfg.workerUrl ?? "";
            TokenBox.Password = cfg.token ?? "";
        }
        catch { }
    }

    private void SaveConfig()
    {
        try
        {
            Directory.CreateDirectory(ConfigDir);
            File.WriteAllText(ConfigFile, JsonSerializer.Serialize(new Config
            {
                workerUrl = WorkerUrlBox.Text.Trim(),
                token = TokenBox.Password.Trim()
            }));
        }
        catch { }
    }

    private async void Connect_Click(object sender, RoutedEventArgs e)
    {
        ConnectError.Text = "";
        if (string.IsNullOrWhiteSpace(WorkerUrlBox.Text))
        {
            ConnectError.Text = "Укажи адрес Worker'а, например https://warz-stats.имя.workers.dev";
            return;
        }
        SaveConfig();
        LoginView.Visibility = Visibility.Collapsed;
        DashView.Visibility = Visibility.Visible;
        await LoadAsync();
    }

    private void Disconnect_Click(object sender, RoutedEventArgs e)
    {
        DashView.Visibility = Visibility.Collapsed;
        LoginView.Visibility = Visibility.Visible;
        TokenBox.Password = "";
    }

    private string Base => WorkerUrlBox.Text.Trim().TrimEnd('/');

    // ---------- данные ----------

    private async void Refresh_Click(object sender, RoutedEventArgs e) => await LoadAsync();

    private async Task LoadAsync()
    {
        StatusText.Text = "загружаю…";
        try
        {
            var req = new HttpRequestMessage(HttpMethod.Get, Base + "/api/visits?limit=1000");
            req.Headers.Authorization = new AuthenticationHeaderValue("Bearer", TokenBox.Password.Trim());
            using var resp = await Http.SendAsync(req);
            var text = await resp.Content.ReadAsStringAsync();
            if (!resp.IsSuccessStatusCode)
            {
                StatusText.Text = (int)resp.StatusCode == 401
                    ? "Токен не подошёл"
                    : $"Ошибка {(int)resp.StatusCode}: {Cut(text, 200)}";
                return;
            }
            using var doc = JsonDocument.Parse(text);
            var root = doc.RootElement;
            _all = new List<Visit>();
            if (root.TryGetProperty("visits", out var arr))
            {
                foreach (var v in arr.EnumerateArray()) _all.Add(Visit.From(v));
            }
            var stats = root.TryGetProperty("stats", out var s) ? s : default;
            long total = Stat(stats, "total"), uniques = Stat(stats, "uniques"),
                 today = Stat(stats, "today"), visitors = Stat(stats, "visitors");
            UsageText.Text = $"всего: {total}  ·  за сутки: {today}  ·  уникальных IP: {uniques}  ·  посетителей: {visitors}";
            ApplyFilter();
            StatusText.Text = $"показано записей: {_all.Count}";
            EmptyText.Visibility = _all.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
        }
        catch (Exception ex)
        {
            StatusText.Text = "Не соединился: " + ex.Message;
        }
    }

    private static long Stat(JsonElement el, string name) =>
        el.ValueKind == JsonValueKind.Object && el.TryGetProperty(name, out var v)
            ? (v.ValueKind == JsonValueKind.Number ? v.GetInt64() :
               long.TryParse(v.ToString(), out var n) ? n : 0)
            : 0;

    private static string Cut(string s, int n) => s.Length > n ? s[..n] : s;

    private void ApplyFilter()
    {
        var q = (SearchBox.Text ?? "").Trim();
        IEnumerable<Visit> src = _all;
        if (q.Length > 0)
        {
            src = _all.Where(v =>
                (v.Ip ?? "").Contains(q, StringComparison.OrdinalIgnoreCase) ||
                (v.Country ?? "").Contains(q, StringComparison.OrdinalIgnoreCase) ||
                (v.City ?? "").Contains(q, StringComparison.OrdinalIgnoreCase) ||
                (v.Ua ?? "").Contains(q, StringComparison.OrdinalIgnoreCase) ||
                (v.Path ?? "").Contains(q, StringComparison.OrdinalIgnoreCase) ||
                (v.AsnOrg ?? "").Contains(q, StringComparison.OrdinalIgnoreCase));
        }
        FilesList.ItemsSource = null;
        FilesList.ItemsSource = src.ToList();
        if (FilesList.Items is { Count: > 0 }) FilesList.SelectedIndex = 0;
        EmptyText.Visibility = (FilesList.Items?.Count ?? 0) == 0 ? Visibility.Visible : Visibility.Collapsed;
    }

    private void SearchBox_TextChanged(object sender, TextChangedEventArgs e) => ApplyFilter();
    private void SearchBox_KeyDown(object sender, KeyEventArgs e)
    {
        if (e.Key == Key.Escape) { SearchBox.Text = ""; }
    }

    private void ShowDetails(Visit v)
    {
        _selected = v;
        DetailPanel.Children.Clear();
        void Add(string k, string val)
        {
            var g = new StackPanel { Margin = new Thickness(0, 0, 0, 10) };
            g.Children.Add(new TextBlock
            {
                Text = k, Foreground = new SolidColorBrush(Color.FromRgb(0xA8, 0x9F, 0xB8)), FontSize = 11
            });
            g.Children.Add(new TextBlock
            {
                Text = string.IsNullOrEmpty(val) ? "—" : val,
                Foreground = new SolidColorBrush(Color.FromRgb(0xF2, 0xEE, 0xF5)),
                FontSize = 13,
                TextWrapping = TextWrapping.Wrap
            });
            DetailPanel.Children.Add(g);
        }
        Add("Когда", v.DateText);
        Add("IP-адрес", v.Ip);
        Add("Страна / город", $"{v.Country} {v.Region} {v.City}".Trim());
        Add("Провайдер (ASN)", v.AsnOrg);
        Add("Страница", v.Path);
        Add("Откуда пришёл", v.Ref);
        Add("Устройство (UA)", v.Ua);
        Add("Экран / окно", $"{v.Screen} · {v.Viewport} · DPR {v.Dpr}");
        Add("Язык / часовой пояс", $"{v.Lang} · {v.Tz}");
        Add("Ядра / память", $"{v.Cores} / {v.Mem} ГБ");
        Add("Визитор (cookie ID)", v.Vid);
    }

    private void ExportCsv_Click(object sender, RoutedEventArgs e)
    {
        var dlg = new Microsoft.Win32.SaveFileDialog
        {
            FileName = $"werz-visits-{DateTime.Now:yyyy-MM-dd-HHmm}.csv",
            Filter = "CSV|*.csv"
        };
        if (dlg.ShowDialog() != true) return;
        var sb = new StringBuilder();
        sb.AppendLine("time,ip,country,region,city,asn,path,referrer,lang,tz,screen,viewport,dpr,touch,cores,mem,ua,vid");
        foreach (var v in FilesList.Items.Cast<Visit>())
            sb.AppendLine(string.Join(",", new[]
            {
                v.DateText, v.Ip, v.Country, v.Region, v.City, v.AsnOrg, v.Path, v.Ref, v.Lang, v.Tz,
                v.Screen, v.Viewport, v.Dpr.ToString("0.##"), v.Touch.ToString(), v.Cores.ToString(),
                v.Mem.ToString(), v.Ua, v.Vid
            }.Select(Csv)));
        File.WriteAllText(dlg.FileName, sb.ToString(), new UTF8Encoding(true));
        StatusText.Text = "сохранено: " + dlg.FileName;
    }

    private static string Csv(string s)
    {
        s ??= "";
        return s.Contains(',') || s.Contains('"') || s.Contains('\n')
            ? "\"" + s.Replace("\"", "\"\"") + "\""
            : s;
    }

    private void CopyIp_Click(object sender, RoutedEventArgs e)
    {
        if (_selected == null) return;
        try { Clipboard.SetText(_selected.Ip ?? ""); StatusText.Text = "IP скопирован"; } catch { }
    }

    public class Config
    {
        public string workerUrl { get; set; }
        public string token { get; set; }
    }

    public class Visit
    {
        public string Ip { get; set; }
        public string Country { get; set; }
        public string City { get; set; }
        public string Region { get; set; }
        public string AsnOrg { get; set; }
        public string Path { get; set; }
        public string Ref { get; set; }
        public string Lang { get; set; }
        public string Tz { get; set; }
        public string Screen { get; set; }
        public string Viewport { get; set; }
        public double Dpr { get; set; }
        public int Touch { get; set; }
        public int Cores { get; set; }
        public int Mem { get; set; }
        public string Ua { get; set; }
        public string Vid { get; set; }
        public DateTime When { get; set; }

        public string DateText => When == DateTime.MinValue ? "" : When.ToString("dd.MM.yyyy HH:mm:ss");

        public static Visit From(JsonElement e)
        {
            string S(string n) => e.TryGetProperty(n, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() : "";
            double D(string n) => e.TryGetProperty(n, out var v) && v.ValueKind == JsonValueKind.Number ? v.GetDouble() : 0;
            int I(string n) => e.TryGetProperty(n, out var v) && v.ValueKind == JsonValueKind.Number ? (int)v.GetDouble() : 0;
            long ms = e.TryGetProperty("ts", out var t) && t.ValueKind == JsonValueKind.Number ? t.GetInt64() : 0;
            return new Visit
            {
                Ip = S("ip"), Country = S("country"), City = S("city"), Region = S("region"),
                AsnOrg = S("asn_org"), Path = S("path"), Ref = S("ref"), Lang = S("lang"), Tz = S("tz"),
                Screen = S("screen"), Viewport = S("viewport"), Ua = S("ua"), Vid = S("vid"),
                Dpr = D("dpr"), Touch = I("touch"), Cores = I("cores"), Mem = I("mem"),
                When = ms > 0 ? DateTimeOffset.FromUnixTimeMilliseconds(ms).LocalDateTime : DateTime.MinValue
            };
        }
    }
}
