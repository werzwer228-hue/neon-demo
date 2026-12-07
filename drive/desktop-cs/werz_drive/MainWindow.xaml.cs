using Microsoft.Win32;
using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;

namespace werz_drive;

public partial class MainWindow : Window
{
    private GoogleDriveClient _drive;
    private readonly ObservableCollection<DriveItem> _items = new();
    private string _folderId = "root";
    private readonly Stack<(string id, string name)> _path = new();

    private static readonly string ConfigDir =
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "werz_drive");
    private static readonly string ConfigFile = Path.Combine(ConfigDir, "config.json");

    public MainWindow()
    {
        InitializeComponent();
        FilesList.ItemsSource = _items;
        LoadSettings();
    }

    // ---------- настройки ----------

    private void LoadSettings()
    {
        try
        {
            if (!File.Exists(ConfigFile)) return;
            var cfg = JsonSerializer.Deserialize<Config>(File.ReadAllText(ConfigFile));
            if (cfg == null) return;
            ClientIdBox.Text = cfg.clientId ?? "";
            ClientSecretBox.Password = cfg.clientSecret ?? "";
            if (!string.IsNullOrEmpty(cfg.refreshToken) && !string.IsNullOrEmpty(cfg.clientId))
            {
                _drive = new GoogleDriveClient(cfg.clientId, cfg.clientSecret, cfg.refreshToken);
                _ = TryRestore();
            }
        }
        catch { }
    }

    private void SaveSettings()
    {
        try
        {
            Directory.CreateDirectory(ConfigDir);
            var cfg = new Config
            {
                clientId = (ClientIdBox.Text ?? "").Trim(),
                clientSecret = ClientSecretBox.Password.Trim(),
                refreshToken = _drive?.RefreshToken
            };
            File.WriteAllText(ConfigFile, JsonSerializer.Serialize(cfg));
        }
        catch { }
    }

    private async Task TryRestore()
    {
        try
        {
            var (email, limit, usage) = await _drive.InfoAsync();
            OpenDrive(email, limit, usage);
        }
        catch
        {
            _drive = null;
        }
    }

    // ---------- вход ----------

    private async void SignIn_Click(object sender, RoutedEventArgs e)
    {
        LoginError.Text = "";
        var id = (ClientIdBox.Text ?? "").Trim();
        var secret = ClientSecretBox.Password.Trim();
        if (id.Length == 0)
        {
            LoginError.Text = "Вставь Client ID из Google Cloud";
            return;
        }
        SignInButton.IsEnabled = false;
        SignInButton.Content = "Открываю браузер…";
        try
        {
            _drive = new GoogleDriveClient(id, secret);
            await _drive.SignInAsync(url => StatusNone(url));
            var (email, limit, usage) = await _drive.InfoAsync();
            SaveSettings();
            OpenDrive(email, limit, usage);
        }
        catch (Exception ex)
        {
            LoginError.Text = ex.Message;
            _drive = null;
        }
        finally
        {
            SignInButton.IsEnabled = true;
            SignInButton.Content = "Войти через Google";
        }
    }

    private static void StatusNone(string url) { }

    private void Hint_Click(object sender, MouseButtonEventArgs e)
    {
        Process.Start(new ProcessStartInfo("https://console.cloud.google.com/apis/credentials") { UseShellExecute = true });
    }

    private void OpenDrive(string email, long limit, long usage)
    {
        WhoText.Text = email;
        LoginView.Visibility = Visibility.Collapsed;
        FilesView.Visibility = Visibility.Visible;
        UpdateQuota(limit, usage);
        _ = RefreshAsync();
    }

    private void Logout_Click(object sender, RoutedEventArgs e)
    {
        _drive = null;
        try { File.Delete(ConfigFile); } catch { }
        FilesView.Visibility = Visibility.Collapsed;
        LoginView.Visibility = Visibility.Visible;
        ClientSecretBox.Password = "";
    }

    private void UpdateQuota(long limit, long usage)
    {
        UsageText.Text = limit > 0
            ? $"занято {Size(usage)} из {Size(limit)}"
            : $"занято {Size(usage)}";
        Quota.Value = limit > 0 ? 100.0 * usage / limit : 0;
    }

    private static string Size(long n)
    {
        string[] u = { "Б", "КБ", "МБ", "ГБ", "ТБ" };
        double v = n;
        int i = 0;
        while (v >= 1024 && i < u.Length - 1) { v /= 1024; i++; }
        return (i == 0 ? $"{v:0} " : $"{v:0.0} ") + u[i];
    }

    // ---------- файлы ----------

    private async void Refresh_Click(object sender, RoutedEventArgs e) => await RefreshAsync();

    private async Task RefreshAsync()
    {
        if (_drive == null) return;
        try
        {
            StatusText.Text = "обновляю…";
            var list = await _drive.ListAsync(_folderId);
            _items.Clear();
            foreach (var it in list) _items.Add(it);
            EmptyText.Visibility = _items.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
            BackButton.IsEnabled = _path.Count > 0;
            PathText.Text = "Мой диск" + string.Concat(_path.Reverse().Select(p => " / " + p.name));
            var (_, limit, usage) = await _drive.InfoAsync();
            UpdateQuota(limit, usage);
            StatusText.Text = $"элементов: {_items.Count}";
        }
        catch (Exception ex)
        {
            StatusText.Text = "Ошибка: " + ex.Message;
        }
    }

    private async void FilesList_DoubleClick(object sender, MouseButtonEventArgs e)
    {
        if (FilesList.SelectedItem is not DriveItem item) return;
        if (!item.IsFolder) return;
        _path.Push((_folderId, item.Name));
        _folderId = item.Id;
        await RefreshAsync();
    }

    private async void Back_Click(object sender, RoutedEventArgs e)
    {
        if (_path.Count == 0) return;
        var (id, _) = _path.Pop();
        _folderId = id;
        await RefreshAsync();
    }

    private async void Upload_Click(object sender, RoutedEventArgs e)
    {
        if (_drive == null) return;
        var dlg = new OpenFileDialog { Multiselect = true, Title = "Что загрузить в Google Диск" };
        if (dlg.ShowDialog() != true) return;
        await UploadAsync(dlg.FileNames);
    }

    private async Task UploadAsync(string[] paths)
    {
        if (_drive == null) { StatusText.Text = "Сначала войди в Google"; return; }
        int ok = 0;
        var errors = new List<string>();
        foreach (var path in paths)
        {
            var name = Path.GetFileName(path);
            try
            {
                StatusText.Text = $"загружаю {name}…";
                var progress = new Progress<double>(p =>
                    StatusText.Text = $"загружаю {name}: {p * 100:0}%");
                await _drive.UploadAsync(path, _folderId, progress);
                ok++;
            }
            catch (Exception ex)
            {
                errors.Add($"{name}: {ex.Message}");
            }
        }
        await RefreshAsync();
        StatusText.Text = $"загружено: {ok}" +
                          (errors.Count > 0 ? " · ошибки: " + string.Join("; ", errors.Take(2)) : "");
    }

    private async void Download_Click(object sender, RoutedEventArgs e)
    {
        if (_drive == null) return;
        var selected = FilesList.SelectedItems.Cast<DriveItem>().Where(i => !i.IsFolder).ToList();
        if (selected.Count == 0) { StatusText.Text = "выбери файл (папки скачиваются через правую кнопку — пока нет)"; return; }
        var dlg = new OpenFolderDialog { Title = "Куда сохранить" };
        if (dlg.ShowDialog() != true) return;
        foreach (var item in selected)
        {
            try
            {
                StatusText.Text = $"скачиваю {item.Name}…";
                var target = UniquePath(Path.Combine(dlg.FolderName, item.Name));
                var progress = new Progress<double>(p =>
                    StatusText.Text = $"скачиваю {item.Name}: {p * 100:0}%");
                await _drive.DownloadAsync(item.Id, target, progress);
                StatusText.Text = "сохранено: " + target;
            }
            catch (Exception ex)
            {
                StatusText.Text = "ошибка: " + ex.Message;
            }
        }
    }

    private static string UniquePath(string path)
    {
        if (!File.Exists(path)) return path;
        var dir = Path.GetDirectoryName(path) ?? "";
        var name = Path.GetFileNameWithoutExtension(path);
        var ext = Path.GetExtension(path);
        int i = 1;
        string candidate;
        do { candidate = Path.Combine(dir, $"{name} ({i++}){ext}"); } while (File.Exists(candidate));
        return candidate;
    }

    private async void Delete_Click(object sender, RoutedEventArgs e)
    {
        if (_drive == null) return;
        var selected = FilesList.SelectedItems.Cast<DriveItem>().ToList();
        if (selected.Count == 0) return;
        if (MessageBox.Show($"Удалить {selected.Count} элемент(ов) из Google Диска?", "werz_drive",
                MessageBoxButton.YesNo, MessageBoxImage.Question) != MessageBoxResult.Yes) return;
        foreach (var item in selected)
        {
            try { await _drive.DeleteAsync(item.Id); }
            catch (Exception ex) { StatusText.Text = "ошибка: " + ex.Message; }
        }
        await RefreshAsync();
    }

    private void Window_DragOver(object sender, DragEventArgs e)
    {
        e.Effects = e.Data.GetDataPresent(DataFormats.FileDrop) && FilesView.Visibility == Visibility.Visible
            ? DragDropEffects.Copy
            : DragDropEffects.None;
        e.Handled = true;
    }

    private async void Window_Drop(object sender, DragEventArgs e)
    {
        if (FilesView.Visibility != Visibility.Visible) return;
        if (e.Data.GetData(DataFormats.FileDrop) is string[] paths) await UploadAsync(paths);
    }

    public class Config
    {
        public string clientId { get; set; }
        public string clientSecret { get; set; }
        public string refreshToken { get; set; }
    }
}
