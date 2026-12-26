// The one-file installer of Angelic Celestial Planetary AI (Windows 10/11, 64 bit; needs no administrator).
// It unpacks the program (a zip inside this file), fetches Python and the libraries with uv (checked against its SHA-256), and starts the setup.
//   Angelic-AI-Setup.exe [/dir:"folder"] [/quiet] [/nolaunch] [/portable]     /portable: no shortcuts and no entry in Windows' list of apps
//   Angelic-AI-Setup.exe /uninstall
// Built with the C# compiler that is part of Windows: installer\build.ps1
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Text;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Reflection;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("Angelic Celestial Planetary AI Setup")]
[assembly: AssemblyProduct("Angelic Celestial Planetary AI")]
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]

static class Work
{
    public const string Product = "Angelic Celestial Planetary AI", Version = "1.0.0", Mark = "angelic.installed";
    const string Uv = "https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-pc-windows-msvc.zip";
    const string UvSha = "4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f";
    const string ListKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\AngelicAI";
    public static Action<string, double> Tell = delegate { };
    public static string Log = Path.Combine(Path.GetTempPath(), "Angelic-AI-Setup.log");

    public static string DefaultDir { get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "Angelic AI"); } }

    public static void Write(string line) { try { File.AppendAllText(Log, DateTime.Now.ToString("HH:mm:ss ") + line + Environment.NewLine); } catch (IOException) { } }

    public static void Install(string dir, bool portable)
    {
        Write("install " + Version + " to " + dir);
        if (!Environment.Is64BitOperatingSystem) throw new Exception("This needs a 64-bit Windows.");
        ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072;                  // TLS 1.2
        Directory.CreateDirectory(dir);
        var drive = new DriveInfo(Path.GetPathRoot(Path.GetFullPath(dir)));
        if (drive.AvailableFreeSpace < 4L << 30) throw new Exception("About 4 GB of free space is needed on " + drive.Name + " and there is less. Free some, then press Install again.");
        string python = Path.Combine(dir, ".venv", "Scripts", "python.exe");
        if (File.Exists(python) && File.Exists(Path.Combine(dir, "scripts", "control.py")))   // an update: he closes first
        {
            Tell("Closing the running assistant", 0.01);
            try { Run(python, "scripts\\control.py quit", dir, null, 20000, false); } catch (Exception) { }
            Thread.Sleep(3000);
        }
        Tell("Unpacking", 0.02);
        Unpack(dir);
        Runtime();
        string tools = Path.Combine(dir, "tools"), uv = Path.Combine(tools, "uv.exe");
        if (!File.Exists(uv))
        {
            string zip = Path.Combine(tools, "uv.zip");
            Fetch(Uv, zip, UvSha, "Getting the installer's tools", 0.05, 0.12);
            using (var z = ZipFile.OpenRead(zip)) foreach (var e in z.Entries) if (e.Name == "uv.exe") e.ExtractToFile(uv, true);
            File.Delete(zip);
        }
        var env = new Dictionary<string, string> { { "UV_PYTHON_INSTALL_DIR", Path.Combine(dir, "python") }, { "UV_CACHE_DIR", Path.Combine(dir, "tools", "cache") }, { "UV_PYTHON_PREFERENCE", "only-managed" },
            { "UV_NO_CONFIG", "1" }, { "UV_LINK_MODE", "copy" }, { "VIRTUAL_ENV", "" }, { "PYTHONHOME", "" }, { "PYTHONPATH", "" }, { "UV_HTTP_TIMEOUT", "300" }, { "UV_HTTP_CONNECT_TIMEOUT", "60" }, { "UV_HTTP_RETRIES", "8" }, { "UV_CONCURRENT_DOWNLOADS", "4" }, { "UV_PYTHON_INSTALL_BIN", "0" }, { "UV_PYTHON_INSTALL_REGISTRY", "0" } };
        Tell("Getting Python", 0.13);
        Again(uv, "python install 3.12", dir, env);
        if (!File.Exists(python)) Again(uv, "venv --python 3.12 .venv", dir, env);
        Tell("Getting the libraries (the largest part: about 400 MB)", 0.2);
        var clock = Stopwatch.StartNew();
        bool done = false;
        var creep = new Thread(delegate () { while (!done) { Thread.Sleep(700); double s = clock.Elapsed.TotalSeconds; Tell(null, 0.2 + 0.72 * (1 - Math.Exp(-s / 240))); } }) { IsBackground = true };
        creep.Start();
        try { Again(uv, "pip install --python .venv\\Scripts\\python.exe -r requirements.lock.txt", dir, env); } finally { done = true; creep.Join(); }
        Tell("Checking that everything is there", 0.94);
        Run(python, "-X utf8 -c \"import webview, numpy, onnxruntime, sherpa_onnx, faster_whisper, openai, cv2, sounddevice, win32api; import angelic.config, angelic.wizard, angelic.hud.app\"", dir, null, 240000, true);
        try { Directory.Delete(Path.Combine(tools, "cache"), true); } catch (IOException) { } catch (UnauthorizedAccessException) { }
        File.WriteAllText(Path.Combine(dir, Mark), Version);
        if (!portable) Register(dir);
        Tell("Installed", 1);
        Write("installed");
    }

    static void Again(string exe, string args, string dir, Dictionary<string, string> env)      // a line that breaks for a moment is no reason to give up
    {
        for (int i = 0; ; i++)
        {
            try { Run(exe, args, dir, env, 7200000, true); return; }
            catch (Exception e)
            {
                bool line = Regex.IsMatch(e.Message, "timed out|error sending request|Failed to (fetch|download)|dns|connect", RegexOptions.IgnoreCase);
                if (i >= (line ? 7 : 2)) throw line ? new Exception("The internet connection keeps breaking off. What is already here is kept: press Try again, and it goes on from there.", e) : e;
                if (line) Tell("The connection broke off: trying again", 0);
                Thread.Sleep(4000 * (i + 1));
            }
        }
    }

    static void Unpack(string dir)
    {
        string root = Path.GetFullPath(dir).TrimEnd('\\') + "\\", old = Path.Combine(dir, "angelic");
        if (File.Exists(Path.Combine(dir, Mark)) && Directory.Exists(old)) Directory.Delete(old, true);      // the program of an older version; data, keys and skills stay
        using (var s = Assembly.GetExecutingAssembly().GetManifestResourceStream("app.zip"))
        using (var z = new ZipArchive(s, ZipArchiveMode.Read))
            foreach (var e in z.Entries)
            {
                string to = Path.GetFullPath(Path.Combine(root, e.FullName));
                if (!to.StartsWith(root, StringComparison.OrdinalIgnoreCase)) throw new Exception("damaged file");
                if (e.Name == "") { Directory.CreateDirectory(to); continue; }
                Directory.CreateDirectory(Path.GetDirectoryName(to));
                e.ExtractToFile(to, true);
            }
    }

    static bool HasWebView()
    {
        const string id = @"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}";
        foreach (var k in new[] { Registry.LocalMachine.OpenSubKey(@"SOFTWARE\WOW6432Node\" + id), Registry.LocalMachine.OpenSubKey(@"SOFTWARE\" + id), Registry.CurrentUser.OpenSubKey(@"Software\" + id) })
            if (k != null) { var v = k.GetValue("pv") as string; if (!string.IsNullOrEmpty(v) && v != "0.0.0.0") return true; }
        return false;
    }

    static void Runtime()      // two parts of Windows that some computers lack; both from Microsoft, and only run when Microsoft signed them
    {
        string sys = Environment.GetFolderPath(Environment.SpecialFolder.System);
        if (!File.Exists(Path.Combine(sys, "msvcp140.dll")) || !File.Exists(Path.Combine(sys, "vcruntime140_1.dll")))
            Microsoft("https://aka.ms/vs/17/release/vc_redist.x64.exe", "vc_redist.x64.exe", "/install /quiet /norestart", "Getting a part of Windows (Visual C++)");
        if (!HasWebView()) Microsoft("https://go.microsoft.com/fwlink/p/?LinkId=2124703", "MicrosoftEdgeWebview2Setup.exe", "/silent /install", "Getting a part of Windows (WebView2)");
    }

    static void Microsoft(string url, string name, string args, string label)
    {
        string f = Path.Combine(Path.GetTempPath(), name);
        Fetch(url, f, null, label, 0.03, 0.05);
        var p = new ProcessStartInfo("powershell", "-NoProfile -Command \"$s=Get-AuthenticodeSignature -LiteralPath $env:ANGELIC_FILE; if($s.Status -eq 'Valid' -and $s.SignerCertificate.Subject -match 'O=Microsoft Corporation'){exit 0}; exit 1\"") { UseShellExecute = false, CreateNoWindow = true };
        p.EnvironmentVariables["ANGELIC_FILE"] = f;
        using (var q = Process.Start(p)) { q.WaitForExit(); if (q.ExitCode != 0) { File.Delete(f); throw new Exception(name + " isn't signed by Microsoft: not used."); } }
        using (var q = Process.Start(new ProcessStartInfo(f, args) { UseShellExecute = true })) { q.WaitForExit(); Write(name + " ended with " + q.ExitCode); }
    }

    static void Fetch(string url, string to, string sha, string label, double from, double till)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(to));
        for (int i = 0; ; i++)
        {
            try
            {
                Tell(label, from);
                var q = (HttpWebRequest)WebRequest.Create(url);
                q.UserAgent = "Angelic-AI-Setup"; q.Timeout = 60000; q.ReadWriteTimeout = 60000;
                using (var r = q.GetResponse())
                using (var s = r.GetResponseStream())
                using (var f = File.Create(to))
                {
                    var b = new byte[1 << 16]; long got = 0; int n;
                    while ((n = s.Read(b, 0, b.Length)) > 0) { f.Write(b, 0, n); got += n; if (r.ContentLength > 0) Tell(null, from + (till - from) * got / r.ContentLength); }
                }
                if (sha != null)
                    using (var h = SHA256.Create()) using (var f = File.OpenRead(to))
                        if (BitConverter.ToString(h.ComputeHash(f)).Replace("-", "").ToLowerInvariant() != sha) throw new Exception("The download of " + Path.GetFileName(to) + " isn't the right file.");
                return;
            }
            catch (Exception e) { Write(url + ": " + e.Message); if (i == 4) throw new Exception("Couldn't download a part. Is the internet on? (" + e.Message + ")"); Thread.Sleep(3000 * (i + 1)); }
        }
    }

    static void Run(string exe, string args, string dir, Dictionary<string, string> env, int most, bool must)
    {
        var p = new ProcessStartInfo(exe, args) { UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = dir, RedirectStandardError = true, RedirectStandardOutput = true };
        if (env != null) foreach (var k in env) if (k.Value == "") p.EnvironmentVariables.Remove(k.Key); else p.EnvironmentVariables[k.Key] = k.Value;
        var tail = new Queue<string>();
        DataReceivedEventHandler hear = delegate (object o, DataReceivedEventArgs e) { if (string.IsNullOrWhiteSpace(e.Data)) return; Write("  " + e.Data); lock (tail) { tail.Enqueue(e.Data); if (tail.Count > 4) tail.Dequeue(); } };
        Write(Path.GetFileName(exe) + " " + args);
        using (var q = new Process { StartInfo = p })
        {
            q.OutputDataReceived += hear; q.ErrorDataReceived += hear;
            q.Start(); q.BeginOutputReadLine(); q.BeginErrorReadLine();
            if (!q.WaitForExit(most)) { q.Kill(); throw new Exception("It took too long: " + Path.GetFileName(exe)); }
            q.WaitForExit();
            if (must && q.ExitCode != 0) { string why; lock (tail) why = string.Join(" ", tail.ToArray()); throw new Exception(why.Length > 400 ? why.Substring(why.Length - 400) : why); }
        }
    }

    static void Register(string dir)
    {
        string un = Path.Combine(dir, "Uninstall.exe"), me = Assembly.GetExecutingAssembly().Location;
        if (!string.Equals(me, un, StringComparison.OrdinalIgnoreCase)) File.Copy(me, un, true);
        using (var k = Registry.CurrentUser.CreateSubKey(ListKey))
        {
            k.SetValue("DisplayName", Product); k.SetValue("DisplayVersion", Version); k.SetValue("InstallLocation", dir); k.SetValue("Publisher", "Angelic Celestial Planetary AI");
            k.SetValue("DisplayIcon", Path.Combine(dir, @"angelic\hud\web\angelic.ico")); k.SetValue("UninstallString", "\"" + un + "\" /uninstall"); k.SetValue("NoModify", 1); k.SetValue("NoRepair", 1);
        }
    }

    public static void Launch(string dir)
    {
        Process.Start(new ProcessStartInfo(Path.Combine(dir, @".venv\Scripts\pythonw.exe"), "-m angelic.hud") { UseShellExecute = false, WorkingDirectory = dir });
    }

    public static void Uninstall()
    {
        string dir = null;
        using (var k = Registry.CurrentUser.OpenSubKey(ListKey)) if (k != null) dir = k.GetValue("InstallLocation") as string;
        if (dir == null || !File.Exists(Path.Combine(dir, Mark))) { MessageBox.Show("It isn't installed for this user.", Product); return; }
        string me = Assembly.GetExecutingAssembly().Location;
        if (me.StartsWith(dir, StringComparison.OrdinalIgnoreCase))      // a program can't delete itself: a copy does it
        {
            string copy = Path.Combine(Path.GetTempPath(), "Angelic-AI-Uninstall.exe");
            File.Copy(me, copy, true); Process.Start(copy, "/uninstall"); return;
        }
        var a = MessageBox.Show("Remove " + Product + " from this computer?\n\nYes: remove it, but keep its memory, keys and songs, for if you come back.\nNo: remove everything, its memory too. That can't be undone.", Product, MessageBoxButtons.YesNoCancel, MessageBoxIcon.Question);
        if (a == DialogResult.Cancel) return;
        if (a == DialogResult.No && MessageBox.Show("Really delete its memory, your keys and everything it kept?", Product, MessageBoxButtons.YesNo, MessageBoxIcon.Warning) != DialogResult.Yes) return;
        string python = Path.Combine(dir, ".venv", "Scripts", "python.exe");
        try { Run(python, "scripts\\control.py quit", dir, null, 20000, false); Thread.Sleep(3500); } catch (Exception) { }
        foreach (var f in new[] { Environment.SpecialFolder.Programs, Environment.SpecialFolder.DesktopDirectory, Environment.SpecialFolder.Startup })
        { string s = Path.Combine(Environment.GetFolderPath(f), "Angelic AI.lnk"); if (File.Exists(s)) File.Delete(s); }
        // only what the installer put there; "data" and "skills" are the owner's
        foreach (var d in a == DialogResult.No ? new[] { "angelic", "scripts", ".venv", "python", "tools", "data", "skills" } : new[] { "angelic", "scripts", ".venv", "python", "tools" })
        { string p = Path.Combine(dir, d); for (int i = 0; Directory.Exists(p) && i < 5; i++) try { Directory.Delete(p, true); } catch (Exception e) { Write(e.Message); Thread.Sleep(1500); } }
        foreach (var f in new[] { "config.yaml", "README.md", "requirements.lock.txt", "requirements.txt", "start.bat", "Uninstall.exe", Mark }) { string p = Path.Combine(dir, f); try { if (File.Exists(p)) File.Delete(p); } catch (Exception e) { Write(e.Message); } }
        try { if (Directory.Exists(dir) && Directory.GetFileSystemEntries(dir).Length == 0) Directory.Delete(dir); } catch (IOException) { }
        Registry.CurrentUser.DeleteSubKeyTree(ListKey, false);
        MessageBox.Show("It is removed.", Product);
    }
}

// the window: a slowly turning galaxy, the name, one button
class Sky : Form
{
    struct Star { public double R, A, H, S; public int C; }
    readonly Star[] stars = new Star[1500];
    readonly PointF[] far = new PointF[260];
    readonly System.Windows.Forms.Timer tick = new System.Windows.Forms.Timer { Interval = 33 };
    readonly Stopwatch clock = Stopwatch.StartNew();
    readonly SolidBrush[] ink = new SolidBrush[24];
    readonly Button go = new Button(), browse = new Button();
    readonly string dirGiven;
    string dir, say = "", trouble = "";
    double part = -1, shown;
    bool finished;

    public Sky(string where)
    {
        dirGiven = where; dir = where ?? Work.DefaultDir;
        Text = Work.Product; ClientSize = new Size(900, 620); StartPosition = FormStartPosition.CenterScreen; FormBorderStyle = FormBorderStyle.FixedSingle; MaximizeBox = false;
        BackColor = Color.FromArgb(3, 7, 13); DoubleBuffered = true; Icon = Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location);
        var r = new Random(7);
        for (int i = 0; i < stars.Length; i++)
        {
            double q = Math.Pow(r.NextDouble(), 0.62); int arm = i % 3;
            stars[i] = new Star { R = 0.05 + q, A = arm * 2.094 + q * 3.4 + (r.NextDouble() - .5) * (0.9 - q * .4), H = (r.NextDouble() - .5) * 0.16 * (1.2 - q), S = 0.8 + r.NextDouble() * 1.7, C = q < 0.22 ? 1 : 0 };
        }
        for (int i = 0; i < far.Length; i++) far[i] = new PointF((float)r.NextDouble(), (float)r.NextDouble());
        for (int i = 0; i < 12; i++) { ink[i] = new SolidBrush(Color.FromArgb(18 + i * 21, 127, 214, 245)); ink[12 + i] = new SolidBrush(Color.FromArgb(18 + i * 21, 240, 216, 165)); }
        Style(go, "Install", true); go.SetBounds(365, 500, 170, 46); go.Click += delegate { Go(); }; Controls.Add(go); AcceptButton = go;
        Style(browse, "Change folder", false); browse.SetBounds(385, 556, 130, 30); browse.Click += delegate { Pick(); }; Controls.Add(browse);
        go.Visible = browse.Visible = false;
        tick.Tick += delegate { if (!go.Visible && part < 0 && clock.Elapsed.TotalSeconds > 3.2) { go.Visible = browse.Visible = true; go.Focus(); } Invalidate(); }; tick.Start();
        Work.Tell = delegate (string s, double p) { if (s != null) say = s; if (p > part) part = p; };
    }

    static void Style(Button b, string t, bool main)
    {
        b.Text = t; b.FlatStyle = FlatStyle.Flat; b.Cursor = Cursors.Hand; b.Font = new Font("Segoe UI", main ? 12 : 9, main ? FontStyle.Bold : FontStyle.Regular);
        b.BackColor = main ? Color.FromArgb(127, 214, 245) : Color.FromArgb(8, 18, 28); b.ForeColor = main ? Color.FromArgb(4, 32, 45) : Color.FromArgb(157, 180, 194);
        b.FlatAppearance.BorderSize = main ? 0 : 1; b.FlatAppearance.BorderColor = Color.FromArgb(43, 70, 89);
    }

    void Pick()
    {
        using (var d = new FolderBrowserDialog { Description = "Where should it be installed? A folder \"Angelic AI\" is made there.", SelectedPath = Path.GetDirectoryName(dir) })
            if (d.ShowDialog(this) == DialogResult.OK) dir = Path.Combine(d.SelectedPath, "Angelic AI");
    }

    void Go()
    {
        if (finished) { Work.Launch(dir); Close(); return; }
        go.Visible = browse.Visible = false; part = 0; shown = 0; trouble = ""; say = "Starting";
        new Thread(delegate ()
        {
            try { Work.Install(dir, false); finished = true; BeginInvoke((Action)delegate { Work.Launch(dir); say = "Opening the setup"; var t = new System.Windows.Forms.Timer { Interval = 6000 }; t.Tick += delegate { Close(); }; t.Start(); }); }
            catch (Exception e)
            {
                Work.Write(e.ToString());
                BeginInvoke((Action)delegate { trouble = e.Message; part = -1; go.Text = "Try again"; go.Visible = true; go.Focus(); });
            }
        }) { IsBackground = true }.Start();
    }

    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        if (part >= 0 && !finished && e.CloseReason == CloseReason.UserClosing && MessageBox.Show("Stop installing? You can start it again later; it goes on where it stopped.", Work.Product, MessageBoxButtons.YesNo) != DialogResult.Yes) e.Cancel = true;
        base.OnFormClosing(e);
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        var g = e.Graphics; double t = clock.Elapsed.TotalSeconds, open = Math.Min(1, t / 2.6); open = 1 - Math.Pow(1 - open, 3);
        g.SmoothingMode = SmoothingMode.AntiAlias; g.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
        int w = ClientSize.Width, h = ClientSize.Height; float cx = w / 2f, cy = 205;
        for (int i = 0; i < far.Length; i++) g.FillRectangle(ink[2 + (int)(3 + 3 * Math.Sin(t * .8 + i))], far[i].X * w, far[i].Y * h, 1.3f, 1.3f);
        using (var p = new GraphicsPath())
        {
            float R = (float)(190 * open + 10); p.AddEllipse(cx - R, cy - R * .62f, R * 2, R * 1.24f);
            using (var b = new PathGradientBrush(p) { CenterColor = Color.FromArgb((int)(95 * open), 232, 201, 138), SurroundColors = new[] { Color.Transparent } }) g.FillPath(b, p);
        }
        double size = 235 * open;
        foreach (var s in stars)
        {
            double a = s.A + t * 0.16 / (0.25 + s.R), x = Math.Cos(a) * s.R, y = Math.Sin(a) * s.R, z = y * .46 + s.H, lit = .45 + .55 * (y + 1) / 2;
            int c = (int)Math.Max(0, Math.Min(11, 11 * lit * open * (1.15 - s.R * .55))); float q = (float)(s.S * (0.75 + .4 * (y + 1) / 2));
            g.FillEllipse(ink[c + 12 * s.C], cx + (float)(x * size), cy + (float)(z * size), q, q);
        }
        using (var pen = new Pen(Color.FromArgb((int)(70 * open), 127, 214, 245), 1))
            for (int i = 0; i < 2; i++) { var st = g.Save(); g.TranslateTransform(cx, cy); g.RotateTransform((float)(i == 0 ? -14 + Math.Sin(t * .3) * 3 : 11)); float rx = (float)(size * (1.12 + i * .14)); g.DrawEllipse(pen, -rx, -rx * .33f, rx * 2, rx * .66f); double b = t * (.5 - i * .8); using (var o = new SolidBrush(Color.FromArgb((int)(255 * open), i == 0 ? Color.FromArgb(232, 201, 138) : Color.FromArgb(200, 236, 250)))) g.FillEllipse(o, (float)(Math.Cos(b) * rx) - 4, (float)(Math.Sin(b) * rx * .33) - 4, 8, 8); g.Restore(st); }
        double word = Math.Max(0, Math.Min(1, (t - 1.4) / 1.4));
        using (var f = new Font("Segoe UI Light", 27)) Centre(g, Work.Product, f, Color.FromArgb((int)(255 * word), 233, 243, 248), cx, 385 + (float)(12 * (1 - word)));
        double line = Math.Max(0, Math.Min(1, (t - 2.4) / 1));
        using (var f = new Font("Segoe UI", 10.5f))
        {
            var grey = Color.FromArgb((int)(255 * line), 157, 180, 194);
            if (part >= 0)
            {
                shown += (part - shown) * .08;
                Centre(g, say + "  \u00b7  " + (int)(shown * 100) + "%", f, Color.FromArgb(233, 243, 248), cx, 478);
                using (var b = new SolidBrush(Color.FromArgb(33, 56, 74))) g.FillRectangle(b, cx - 220, 512, 440, 4);
                using (var b = new SolidBrush(Color.FromArgb(127, 214, 245))) g.FillRectangle(b, cx - 220, 512, (float)(440 * shown), 4);
                using (var s = new Font("Segoe UI", 9)) Centre(g, "This takes 5 to 20 minutes, depending on your internet. You can use your computer meanwhile.", s, Color.FromArgb(157, 180, 194), cx, 532);
            }
            else if (trouble != "")
                using (var b = new SolidBrush(Color.FromArgb(255, 157, 138))) using (var s = new StringFormat { Alignment = StringAlignment.Center }) g.DrawString(trouble, f, b, new RectangleF(90, 436, w - 180, 60), s);
            else { Centre(g, "An intelligence of your own, on your own computer.", f, grey, cx, 440); using (var s = new Font("Segoe UI", 8.5f)) Centre(g, dir, s, Color.FromArgb((int)(150 * line), 157, 180, 194), cx, 594); }
        }
    }

    static void Centre(Graphics g, string s, Font f, Color c, float x, float y) { var z = g.MeasureString(s, f); using (var b = new SolidBrush(c)) g.DrawString(s, f, b, x - z.Width / 2, y); }
}

static class Program
{
    [STAThread]
    static int Main(string[] args)
    {
        Application.EnableVisualStyles(); Application.SetCompatibleTextRenderingDefault(false);
        string all = " " + string.Join(" ", args) + " ", dir = null;
        foreach (var a in args) if (a.StartsWith("/dir:", StringComparison.OrdinalIgnoreCase)) dir = Path.GetFullPath(a.Substring(5).Trim('"'));
        Func<string, bool> has = delegate (string s) { return Regex.IsMatch(all, " /" + s + " ", RegexOptions.IgnoreCase); };
        if (has("uninstall")) { Work.Uninstall(); return 0; }
        if (has("quiet"))
        {
            string last = "";
            Work.Tell = delegate (string s, double p) { if (s != null && s != last) { last = s; Work.Write("[" + (int)(p * 100) + "%] " + s); } };
            try { Work.Install(dir ?? Work.DefaultDir, has("portable")); if (!has("nolaunch")) Work.Launch(dir ?? Work.DefaultDir); return 0; }
            catch (Exception e) { Work.Write("FAILED " + e); return 1; }
        }
        using (new Mutex(true, "Local\\AngelicAISetup")) Application.Run(new Sky(dir));
        return 0;
    }
}
