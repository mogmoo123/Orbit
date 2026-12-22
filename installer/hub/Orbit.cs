using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Reflection;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("Orbit")]
[assembly: AssemblyProduct("Orbit")]
[assembly: AssemblyDescription("ORCA 계산 허브")]
[assembly: AssemblyVersion("1.0.0.0")]

internal sealed class Orbit : ApplicationContext
{
    const string Hub = "http://127.0.0.1:7842/";
    const string Folder = @"\\wsl.localhost\Ubuntu\home\user\orca-cals\Orbit";
    const string RunPath = @"Software\Microsoft\Windows\CurrentVersion\Run";
    static readonly string RunName = "Orbit." + Environment.MachineName;
    static readonly string DirectoryPath = AppDomain.CurrentDomain.BaseDirectory;
    static readonly string LoginCommand = "\"" + Application.ExecutablePath + "\" --tray";

    enum Action { Probe, Connect, Desktop, Browser }
    readonly EventWaitHandle reopen;
    readonly NotifyIcon tray;
    readonly ContextMenuStrip menu = new ContextMenuStrip();
    readonly ToolStripMenuItem status = new ToolStripMenuItem(Environment.MachineName + " · 허브 시작 중") { Enabled = false };
    readonly ToolStripMenuItem login = new ToolStripMenuItem("Windows 로그인 시 실행");
    readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer { Interval = 350 };
    DateTime nextProbe;
    Action queued, running;
    bool busy, online, closing;

    [STAThread]
    static void Main(string[] args)
    {
        bool first;
        bool quiet = Array.IndexOf(args, "--tray") >= 0;
        // One tray per interactive Windows session. A second launch reopens the app.
        using (var signal = new EventWaitHandle(false, EventResetMode.AutoReset, @"Local\Orbit." + Environment.MachineName + ".7842", out first))
        {
            if (!first) { if (!quiet) signal.Set(); return; }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (var app = new Orbit(signal, quiet)) Application.Run(app);
        }
    }

    Orbit(EventWaitHandle signal, bool quiet)
    {
        reopen = signal;
        menu.Items.Add(status);
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add("Orbit 앱 열기", null, (s,e) => Request(Action.Desktop));
        menu.Items.Add("웹 브라우저에서 열기", null, (s,e) => Request(Action.Browser));
        menu.Items.Add("계산 폴더 열기", null, (s,e) => OpenFolder());
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add("허브 다시 연결", null, (s,e) => Request(Action.Connect));
        menu.Items.Add(login);
        login.Click += (s,e) => ToggleLogin();
        menu.Opening += (s,e) => ReadLogin();
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add("트레이 종료 · 허브 유지", null, (s,e) => ExitThread());
        tray = new NotifyIcon {
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath) ?? SystemIcons.Application,
            Text = "Orbit · " + Environment.MachineName + " · 허브 시작 중", ContextMenuStrip = menu, Visible = true
        };
        tray.DoubleClick += (s,e) => Request(Action.Desktop);
        queued = quiet ? Action.Connect : Action.Desktop;
        timer.Tick += Tick;
        timer.Start();
    }

    void Request(Action action)
    {
        if (busy && running == action) return;
        queued = action;
        nextProbe = DateTime.MinValue;
    }

    async void Tick(object sender, EventArgs args)
    {
        if (reopen.WaitOne(0)) Request(Action.Desktop);
        if (busy || (queued == Action.Probe && DateTime.UtcNow < nextProbe)) return;
        busy = true;
        running = queued;
        queued = Action.Probe;
        bool connect = running != Action.Probe;
        string error = null;
        if (connect && !online) SetStatus("허브 시작 중");
        try
        {
            online = await Task.Run(() => {
                if (connect && (!online || !Healthy())) StartHub();
                return Healthy();
            });
        }
        catch (Exception ex) { online = false; error = ex.Message; }
        if (closing) return;
        busy = false;
        nextProbe = DateTime.UtcNow.AddSeconds(12);
        SetStatus(online ? "허브 연결됨" : "허브 연결 끊김");
        if (!online && connect) Alert(error ?? "WSL 및 ORCA 실행 환경 확인 후 허브 다시 연결");
        else if (online && (running == Action.Desktop || running == Action.Browser)) OpenApp(running);
    }

    static bool Healthy()
    {
        try
        {
            var request = WebRequest.CreateHttp(Hub + "api/health");
            request.Proxy = null;
            request.AllowAutoRedirect = false;
            request.Timeout = request.ReadWriteTimeout = 1800;
            using (var response = request.GetResponse())
            using (var reader = new StreamReader(response.GetResponseStream()))
            {
                if (response.ContentLength > 4096) return false;
                string json = reader.ReadToEnd().Replace(" ", "");
                return json.Contains("\"app\":\"Orbit\"") && json.Contains("\"ok\":true");
            }
        }
        catch (WebException) { return false; }
        catch (IOException) { return false; }
    }

    static void StartHub()
    {
        string script = Path.Combine(DirectoryPath, "Start-Orbit.ps1");
        if (!File.Exists(script)) throw new FileNotFoundException("Start-Orbit.ps1 파일 없음");
        var start = new ProcessStartInfo {
            FileName = Path.Combine(Environment.SystemDirectory, @"WindowsPowerShell\v1.0\powershell.exe"),
            Arguments = "-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File \"" + script + "\" -NoBrowser",
            WorkingDirectory = DirectoryPath,
            UseShellExecute = false, CreateNoWindow = true, WindowStyle = ProcessWindowStyle.Hidden
        };
        using (var process = Process.Start(start))
        {
            if (!process.WaitForExit(60000)) throw new TimeoutException("허브 시작 지연 · 연결 상태 확인 필요");
        }
    }

    void OpenApp(Action action)
    {
        if (action == Action.Desktop)
        {
            foreach (var folder in new[] { Environment.SpecialFolder.ProgramFilesX86, Environment.SpecialFolder.ProgramFiles,
                                           Environment.SpecialFolder.LocalApplicationData })
            {
                string root = Environment.GetFolderPath(folder);
                if (String.IsNullOrEmpty(root)) continue;
                string edge = Path.Combine(root, @"Microsoft\Edge\Application\msedge.exe");
                if (!File.Exists(edge)) continue;
                try { Process.Start(edge, "--app=" + Hub); return; }
                catch (System.ComponentModel.Win32Exception) { /* Try the default browser. */ }
            }
        }
        try { Process.Start(new ProcessStartInfo(Hub) { UseShellExecute = true }); }
        catch (Exception ex) { Alert(ex.Message); }
    }

    void OpenFolder()
    {
        try
        {
            string windows = Environment.GetFolderPath(Environment.SpecialFolder.Windows);
            Process.Start(Path.Combine(windows,"explorer.exe"), "\"" + Folder + "\"");
        }
        catch (Exception ex) { Alert(ex.Message); }
    }

    void ReadLogin()
    {
        try
        {
            using (var key = Registry.CurrentUser.OpenSubKey(RunPath))
                login.Checked = key != null && String.Equals(key.GetValue(RunName) as string, LoginCommand, StringComparison.OrdinalIgnoreCase);
        }
        catch (Exception) { login.Enabled = false; }
    }

    // Startup is strictly opt-in. Neither opening the tray nor building the EXE writes the registry.
    void ToggleLogin()
    {
        try
        {
            using (var key = Registry.CurrentUser.CreateSubKey(RunPath))
            {
                if (login.Checked) key.DeleteValue(RunName, false);
                else key.SetValue(RunName, LoginCommand, RegistryValueKind.String);
            }
            ReadLogin();
        }
        catch (Exception ex) { Alert(ex.Message); }
    }

    void SetStatus(string text)
    {
        status.Text = Environment.MachineName + " · " + text;
        tray.Text = "Orbit · " + status.Text;
    }

    void Alert(string text) { tray.ShowBalloonTip(5000, "Orbit · " + Environment.MachineName, text, ToolTipIcon.Warning); }

    protected override void ExitThreadCore()
    {
        closing = true;
        timer.Stop();
        tray.Visible = false;
        base.ExitThreadCore();
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing) { timer.Dispose(); tray.Dispose(); menu.Dispose(); }
        base.Dispose(disposing);
    }
}
