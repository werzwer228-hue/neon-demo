using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;

namespace werz_drive;

/// <summary>Клиент Google Drive: OAuth (PKCE, loopback), список, загрузка, скачивание, удаление.</summary>
public sealed class GoogleDriveClient
{
    private const string AuthUrl = "https://accounts.google.com/o/oauth2/v2/auth";
    private const string TokenUrl = "https://oauth2.googleapis.com/token";
    private const string Api = "https://www.googleapis.com/drive/v3";
    private const string UploadApi = "https://www.googleapis.com/upload/drive/v3/files";
    private const string Scope = "https://www.googleapis.com/auth/drive";

    private readonly HttpClient _http = new() { Timeout = TimeSpan.FromHours(2) };

    public string ClientId { get; }
    public string ClientSecret { get; }
    public string AccessToken { get; private set; }
    public string RefreshToken { get; set; }
    public DateTime Expires { get; private set; } = DateTime.MinValue;
    public string Email { get; private set; }

    public GoogleDriveClient(string clientId, string clientSecret, string refreshToken = null)
    {
        ClientId = (clientId ?? "").Trim();
        ClientSecret = (clientSecret ?? "").Trim();
        RefreshToken = refreshToken;
    }

    // ---------- OAuth ----------

    private static string B64Url(byte[] data) =>
        Convert.ToBase64String(data).Replace('+', '-').Replace('/', '_').TrimEnd('=');

    public async Task SignInAsync(Action<string> openBrowser = null)
    {
        if (ClientId.Length == 0) throw new InvalidOperationException("Нужен Client ID из Google Cloud");

        var verifier = B64Url(RandomNumberGenerator.GetBytes(48));
        var challenge = B64Url(SHA256.HashData(Encoding.ASCII.GetBytes(verifier)));

        var listener = StartListener(out var port);
        var redirect = $"http://127.0.0.1:{port}/";
        var url = AuthUrl +
                  $"?client_id={Uri.EscapeDataString(ClientId)}" +
                  $"&redirect_uri={Uri.EscapeDataString(redirect)}" +
                  "&response_type=code" +
                  $"&scope={Uri.EscapeDataString(Scope)}" +
                  $"&code_challenge={challenge}&code_challenge_method=S256" +
                  "&access_type=offline&prompt=consent";

        openBrowser?.Invoke(url);
        try { Process.Start(new ProcessStartInfo(url) { UseShellExecute = true }); } catch { }

        var ctx = await listener.GetContextAsync().WaitAsync(TimeSpan.FromMinutes(3));
        var code = ctx.Request.QueryString["code"];
        var err = ctx.Request.QueryString["error"];
        var html = Encoding.UTF8.GetBytes(
            "<html><body style='background:#0c0a12;color:#f2eef5;font:16px sans-serif;padding:40px'>" +
            (err != null ? "Доступ не выдан: " + WebUtility.HtmlEncode(err) : "Готово. Вернись в приложение werz_drive.") +
            "</body></html>");
        ctx.Response.ContentType = "text/html; charset=utf-8";
        ctx.Response.OutputStream.Write(html);
        ctx.Response.Close();
        listener.Stop();

        if (err != null) throw new InvalidOperationException("Google: " + err);
        if (string.IsNullOrEmpty(code)) throw new InvalidOperationException("Google не вернул код");

        await ExchangeAsync(new Dictionary<string, string>
        {
            ["code"] = code,
            ["client_id"] = ClientId,
            ["client_secret"] = ClientSecret,
            ["redirect_uri"] = redirect,
            ["grant_type"] = "authorization_code",
            ["code_verifier"] = verifier
        });
    }

    private static HttpListener StartListener(out int port)
    {
        for (var attempt = 0; attempt < 12; attempt++)
        {
            port = Random.Shared.Next(49152, 61000);
            var l = new HttpListener();
            l.Prefixes.Add($"http://127.0.0.1:{port}/");
            try
            {
                l.Start();
                return l;
            }
            catch
            {
                try { l.Close(); } catch { }
            }
        }
        throw new InvalidOperationException("Не удалось открыть локальный порт для входа");
    }

    private async Task ExchangeAsync(Dictionary<string, string> form)
    {
        using var resp = await _http.PostAsync(TokenUrl, new FormUrlEncodedContent(form));
        var text = await resp.Content.ReadAsStringAsync();
        if (!resp.IsSuccessStatusCode)
            throw new InvalidOperationException($"Google OAuth: {(int)resp.StatusCode} {Shorten(text)}");
        using var doc = JsonDocument.Parse(text);
        AccessToken = doc.RootElement.GetProperty("access_token").GetString();
        var refresh = doc.RootElement.TryGetProperty("refresh_token", out var rt) ? rt.GetString() : null;
        if (!string.IsNullOrEmpty(refresh)) RefreshToken = refresh;
        var expiresIn = doc.RootElement.TryGetProperty("expires_in", out var e) ? e.GetInt32() : 3500;
        Expires = DateTime.UtcNow.AddSeconds(expiresIn);
    }

    public async Task EnsureTokenAsync()
    {
        if (!string.IsNullOrEmpty(AccessToken) && DateTime.UtcNow < Expires.AddMinutes(-2)) return;
        if (string.IsNullOrEmpty(RefreshToken))
            throw new InvalidOperationException("Нужно войти в Google");
        await ExchangeAsync(new Dictionary<string, string>
        {
            ["client_id"] = ClientId,
            ["client_secret"] = ClientSecret,
            ["refresh_token"] = RefreshToken,
            ["grant_type"] = "refresh_token"
        });
    }

    private static string Shorten(string s) => s.Length > 300 ? s[..300] : s;

    // ---------- API ----------

    private async Task<HttpRequestMessage> AuthAsync(HttpMethod method, string url)
    {
        await EnsureTokenAsync();
        var req = new HttpRequestMessage(method, url);
        req.Headers.Authorization = new AuthenticationHeaderValue("Bearer", AccessToken);
        return req;
    }

    public async Task<(string email, long limit, long usage)> InfoAsync()
    {
        using var req = await AuthAsync(HttpMethod.Get, Api + "/about?fields=user(emailAddress),storageQuota(limit,usage)");
        using var resp = await _http.SendAsync(req);
        var text = await resp.Content.ReadAsStringAsync();
        if (!resp.IsSuccessStatusCode) throw new InvalidOperationException($"Drive: {(int)resp.StatusCode} {Shorten(text)}");
        using var doc = JsonDocument.Parse(text);
        var email = doc.RootElement.TryGetProperty("user", out var u) && u.TryGetProperty("emailAddress", out var em)
            ? em.GetString() : "";
        long limit = 0, usage = 0;
        if (doc.RootElement.TryGetProperty("storageQuota", out var q))
        {
            if (q.TryGetProperty("limit", out var l) && long.TryParse(l.GetString(), out var lv)) limit = lv;
            if (q.TryGetProperty("usage", out var us) && long.TryParse(us.GetString(), out var uv)) usage = uv;
        }
        Email = email;
        return (email, limit, usage);
    }

    public async Task<List<DriveItem>> ListAsync(string folderId = "root")
    {
        var result = new List<DriveItem>();
        string pageToken = null;
        do
        {
            var q = Uri.EscapeDataString($"'{folderId}' in parents and trashed=false");
            var url = Api + "/files?q=" + q +
                      "&fields=nextPageToken,files(id,name,mimeType,size,modifiedTime)" +
                      "&pageSize=1000&orderBy=folder,name_natural" +
                      (pageToken != null ? "&pageToken=" + Uri.EscapeDataString(pageToken) : "");
            using var req = await AuthAsync(HttpMethod.Get, url);
            using var resp = await _http.SendAsync(req);
            var text = await resp.Content.ReadAsStringAsync();
            if (!resp.IsSuccessStatusCode) throw new InvalidOperationException($"Drive: {(int)resp.StatusCode} {Shorten(text)}");
            using var doc = JsonDocument.Parse(text);
            if (doc.RootElement.TryGetProperty("files", out var files))
            {
                foreach (var f in files.EnumerateArray())
                {
                    result.Add(new DriveItem
                    {
                        Id = f.GetProperty("id").GetString(),
                        Name = f.TryGetProperty("name", out var n) ? n.GetString() : "",
                        Mime = f.TryGetProperty("mimeType", out var m) ? m.GetString() : "",
                        Size = f.TryGetProperty("size", out var s) && long.TryParse(s.GetString(), out var sv) ? sv : 0,
                        Modified = f.TryGetProperty("modifiedTime", out var mt) &&
                                   DateTime.TryParse(mt.GetString(), null,
                                       System.Globalization.DateTimeStyles.AdjustToUniversal, out var dt)
                            ? dt.ToLocalTime() : DateTime.MinValue
                    });
                }
            }
            pageToken = doc.RootElement.TryGetProperty("nextPageToken", out var pt) ? pt.GetString() : null;
        } while (!string.IsNullOrEmpty(pageToken));

        return result.OrderByDescending(i => i.IsFolder).ThenBy(i => i.Name, StringComparer.CurrentCultureIgnoreCase).ToList();
    }

    public async Task UploadAsync(string localPath, string folderId, IProgress<double> progress = null)
    {
        var info = new FileInfo(localPath);
        var meta = JsonSerializer.Serialize(new Dictionary<string, object>
        {
            ["name"] = info.Name,
            ["parents"] = new[] { folderId }
        });

        await using var stream = File.OpenRead(localPath);
        var content = new MultipartRelatedContent(meta, stream, info.Name);
        await EnsureTokenAsync();
        using var req = new HttpRequestMessage(HttpMethod.Post, UploadApi + "?uploadType=multipart&fields=id,name")
        {
            Content = content
        };
        req.Headers.Authorization = new AuthenticationHeaderValue("Bearer", AccessToken);
        if (progress != null) content.Progress = progress;
        using var resp = await _http.SendAsync(req);
        if (!resp.IsSuccessStatusCode)
            throw new InvalidOperationException($"Drive: {(int)resp.StatusCode} {Shorten(await resp.Content.ReadAsStringAsync())}");
    }

    public async Task DownloadAsync(string id, string targetPath, IProgress<double> progress = null)
    {
        using var req = await AuthAsync(HttpMethod.Get, Api + "/files/" + id + "?alt=media");
        using var resp = await _http.SendAsync(req, HttpCompletionOption.ResponseHeadersRead);
        if (!resp.IsSuccessStatusCode)
            throw new InvalidOperationException($"Drive: {(int)resp.StatusCode} {Shorten(await resp.Content.ReadAsStringAsync())}");
        var total = resp.Content.Headers.ContentLength ?? -1;
        await using var src = await resp.Content.ReadAsStreamAsync();
        await using var dst = File.Create(targetPath);
        var buffer = new byte[81920];
        long done = 0;
        int read;
        while ((read = await src.ReadAsync(buffer)) > 0)
        {
            await dst.WriteAsync(buffer.AsMemory(0, read));
            done += read;
            if (total > 0) progress?.Report((double)done / total);
        }
    }

    public async Task DeleteAsync(string id)
    {
        using var req = await AuthAsync(HttpMethod.Delete, Api + "/files/" + id);
        using var resp = await _http.SendAsync(req);
        if (!resp.IsSuccessStatusCode && resp.StatusCode != HttpStatusCode.NotFound)
            throw new InvalidOperationException($"Drive: {(int)resp.StatusCode} {Shorten(await resp.Content.ReadAsStringAsync())}");
    }

    public async Task<string> CreateFolderAsync(string name, string parentId)
    {
        await EnsureTokenAsync();
        var json = JsonSerializer.Serialize(new Dictionary<string, object>
        {
            ["name"] = name,
            ["mimeType"] = "application/vnd.google-apps.folder",
            ["parents"] = new[] { parentId }
        });
        using var req = new HttpRequestMessage(HttpMethod.Post, Api + "/files?fields=id,name")
        {
            Content = new StringContent(json, Encoding.UTF8, "application/json")
        };
        req.Headers.Authorization = new AuthenticationHeaderValue("Bearer", AccessToken);
        using var resp = await _http.SendAsync(req);
        var text = await resp.Content.ReadAsStringAsync();
        if (!resp.IsSuccessStatusCode) throw new InvalidOperationException($"Drive: {(int)resp.StatusCode} {Shorten(text)}");
        using var doc = JsonDocument.Parse(text);
        return doc.RootElement.GetProperty("id").GetString();
    }
}

public sealed class DriveItem
{
    public string Id { get; set; }
    public string Name { get; set; }
    public string Mime { get; set; }
    public long Size { get; set; }
    public DateTime Modified { get; set; }

    public bool IsFolder => Mime == "application/vnd.google-apps.folder";
    public bool IsGoogleDoc => Mime != null && Mime.StartsWith("application/vnd.google-apps.");
    public string Icon => IsFolder ? "📁" : "📄";
    public string SizeText => IsFolder ? "" : GoogleDriveClientFormat.Size(Size);
    public string DateText => Modified == DateTime.MinValue ? "" : Modified.ToString("dd.MM.yyyy HH:mm");

    // общий форматтер живёт в MainWindow, но чтобы XAML не ломался — локальная копия
    private static class GoogleDriveClientFormat
    {
        public static string Size(long n)
        {
            string[] u = { "Б", "КБ", "МБ", "ГБ", "ТБ" };
            double v = n;
            int i = 0;
            while (v >= 1024 && i < u.Length - 1) { v /= 1024; i++; }
            return i == 0 ? $"{v:0} {u[i]}" : $"{v:0.0} {u[i]}";
        }
    }
}

internal sealed class MultipartRelatedContent : HttpContent
{
    private readonly string _metadata;
    private readonly Stream _file;
    private readonly string _fileName;
    private readonly string _boundary = "werz" + Guid.NewGuid().ToString("N");
    public IProgress<double> Progress { get; set; }

    public MultipartRelatedContent(string metadata, Stream file, string fileName)
    {
        _metadata = metadata;
        _file = file;
        _fileName = fileName;
        Headers.ContentType = MediaTypeHeaderValue.Parse("multipart/related; boundary=" + _boundary);
    }

    protected override async Task SerializeToStreamAsync(Stream target, TransportContext context)
    {
        var nl = Encoding.UTF8.GetBytes("\r\n");
        var head = Encoding.UTF8.GetBytes(
            $"--{_boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{_metadata}\r\n" +
            $"--{_boundary}\r\nContent-Type: application/octet-stream\r\n\r\n");
        await target.WriteAsync(head);
        var buffer = new byte[81920];
        long sent = 0;
        int read;
        while ((read = await _file.ReadAsync(buffer)) > 0)
        {
            await target.WriteAsync(buffer.AsMemory(0, read));
            sent += read;
            if (_file.Length > 0) Progress?.Report((double)sent / _file.Length);
        }
        await target.WriteAsync(nl);
        await target.WriteAsync(Encoding.UTF8.GetBytes($"--{_boundary}--\r\n"));
    }

    protected override bool TryComputeLength(out long length)
    {
        length = -1;
        return false;
    }
}
