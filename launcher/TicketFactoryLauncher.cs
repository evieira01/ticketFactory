using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

internal static class TicketFactoryLauncher
{
    private const string PayloadResource = "TicketFactory.Payload.zip";
    private const string DigestResource = "TicketFactory.Payload.sha256";
    private const string MarkerName = ".ticketfactory-installed";

    [DllImport("user32.dll")]
    private static extern bool AllowSetForegroundWindow(int dwProcessId);

    [STAThread]
    private static void Main()
    {
        try
        {
            string digest = ReadDigest();
            string cacheRoot = GetCacheRoot();
            string installed = FindReadyInstallation(cacheRoot, digest);
            bool firstRun = installed == null;

            if (firstRun)
            {
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                using (var form = new SetupForm(delegate { installed = Install(cacheRoot, digest); }))
                {
                    Application.Run(form);
                    if (form.Failure != null)
                        throw new InvalidOperationException("Could not prepare Ticket Factory.", form.Failure);
                }
            }

            if (String.IsNullOrEmpty(installed))
                throw new InvalidOperationException("Ticket Factory is not installed.");

            CopySiblingOcrZip();

            var start = new ProcessStartInfo();
            start.FileName = Path.Combine(installed, "TicketFactory.exe");
            start.Arguments = ForwardedArguments();
            start.WorkingDirectory = installed;
            start.UseShellExecute = false;
            Process child = Process.Start(start);
            if (child == null)
                throw new InvalidOperationException("Could not start Ticket Factory.");
            // Explorer keeps focus after double-click unless we hand it to the real app.
            try { AllowSetForegroundWindow(child.Id); }
            catch (InvalidOperationException) { }
        }
        catch (Exception ex)
        {
            Exception detail = ex;
            while (detail.InnerException != null)
                detail = detail.InnerException;
            MessageBox.Show(
                "Ticket Factory could not start.\n\n" + detail.Message,
                "Ticket Factory",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error);
        }
    }

    private static void CopySiblingOcrZip()
    {
        // The wiki file sits next to the launcher. The app itself looks in Documents\factory.
        string source = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "Tesseract-OCR.zip");
        if (!File.Exists(source))
            return;
        string bin = GetCacheRoot();
        DirectoryInfo parent = Directory.GetParent(bin);
        if (parent == null)
            return;
        Directory.CreateDirectory(parent.FullName);
        string dest = Path.Combine(parent.FullName, "Tesseract-OCR.zip");
        if (!File.Exists(dest) || File.GetLastWriteTimeUtc(source) > File.GetLastWriteTimeUtc(dest))
            File.Copy(source, dest, true);
    }

    private static string GetCacheRoot()
    {
        string root = Environment.GetEnvironmentVariable("TICKET_FACTORY_DIR");
        if (String.IsNullOrWhiteSpace(root))
        {
            string profile = Environment.GetEnvironmentVariable("USERPROFILE");
            if (String.IsNullOrWhiteSpace(profile))
                profile = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            if (String.IsNullOrWhiteSpace(profile))
                throw new InvalidOperationException("Could not find your Windows user folder.");
            root = Path.Combine(profile, "Documents", "factory");
        }
        return Path.GetFullPath(Path.Combine(root, "bin"));
    }

    private static Stream OpenResource(string name)
    {
        Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream(name);
        if (stream == null)
        {
            string available = String.Join(", ", Assembly.GetExecutingAssembly().GetManifestResourceNames());
            throw new InvalidOperationException(
                "The application package is missing (" + name + ")."
                + (String.IsNullOrEmpty(available) ? "" : " Found: " + available));
        }
        return stream;
    }

    private static string ReadDigest()
    {
        string value;
        using (Stream stream = OpenResource(DigestResource))
        using (var reader = new StreamReader(stream, Encoding.ASCII))
            value = reader.ReadToEnd().Trim().ToLowerInvariant();
        if (!Regex.IsMatch(value, "\\A[0-9a-f]{64}\\z"))
            throw new InvalidOperationException("The application package has an invalid identifier.");
        return value;
    }

    private static bool HasRuntimeFiles(string directory)
    {
        try
        {
            string exe = Path.Combine(directory, "TicketFactory.exe");
            string internalDir = Path.Combine(directory, "_internal");
            return File.Exists(exe) && new FileInfo(exe).Length > 0
                && Directory.Exists(internalDir)
                && Directory.GetFiles(internalDir, "*", SearchOption.AllDirectories).Length > 20;
        }
        catch (IOException) { return false; }
        catch (UnauthorizedAccessException) { return false; }
    }

    private static bool IsReady(string directory, string digest)
    {
        try
        {
            string marker = Path.Combine(directory, MarkerName);
            return File.Exists(marker)
                && File.ReadAllText(marker, Encoding.ASCII).Trim().Equals(digest, StringComparison.OrdinalIgnoreCase)
                && HasRuntimeFiles(directory);
        }
        catch (IOException) { return false; }
        catch (UnauthorizedAccessException) { return false; }
    }

    private static string FindReadyInstallation(string cacheRoot, string digest)
    {
        string exact = Path.Combine(cacheRoot, digest);
        if (IsReady(exact, digest))
            return exact;
        if (!Directory.Exists(cacheRoot))
            return null;
        try
        {
            foreach (string dir in Directory.GetDirectories(cacheRoot))
                if (IsReady(dir, digest))
                    return dir;
        }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
        return null;
    }

    private static void WipeDirectory(string path)
    {
        if (!Directory.Exists(path))
            return;
        try { Directory.Delete(path, true); }
        catch (IOException)
        {
            foreach (string file in Directory.GetFiles(path, "*", SearchOption.AllDirectories))
            {
                try { File.SetAttributes(file, FileAttributes.Normal); File.Delete(file); }
                catch (IOException) { }
            }
        }
    }

    private static string Install(string cacheRoot, string digest)
    {
        Directory.CreateDirectory(cacheRoot);
        string target = Path.Combine(cacheRoot, digest);
        string staging = Path.Combine(cacheRoot, "staging-" + digest + "-" + Guid.NewGuid().ToString("N"));
        WipeDirectory(staging);
        Directory.CreateDirectory(staging);

        try
        {
            using (Stream stream = OpenResource(PayloadResource))
            using (var archive = new ZipArchive(stream, ZipArchiveMode.Read))
                archive.ExtractToDirectory(staging);

            if (!HasRuntimeFiles(staging))
                throw new InvalidOperationException("The extracted application files look incomplete.");

            string marker = Path.Combine(staging, MarkerName);
            File.WriteAllText(marker, digest + Environment.NewLine, Encoding.ASCII);

            WipeDirectory(target);
            Directory.Move(staging, target);

            // Drop older build caches (keep the one we just installed).
            try
            {
                foreach (string dir in Directory.GetDirectories(cacheRoot))
                {
                    if (String.Equals(dir, target, StringComparison.OrdinalIgnoreCase))
                        continue;
                    string name = Path.GetFileName(dir);
                    if (name != null && (name.StartsWith("staging-", StringComparison.OrdinalIgnoreCase)
                        || Regex.IsMatch(name, "\\A[0-9a-f]{64}\\z")))
                        WipeDirectory(dir);
                }
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }

            return target;
        }
        catch
        {
            WipeDirectory(staging);
            throw;
        }
    }

    private static string ForwardedArguments()
    {
        string[] args = Environment.GetCommandLineArgs();
        if (args.Length <= 1)
            return "";
        var parts = new string[args.Length - 1];
        Array.Copy(args, 1, parts, 0, parts.Length);
        for (int i = 0; i < parts.Length; i++)
            if (parts[i].IndexOf(' ') >= 0)
                parts[i] = "\"" + parts[i].Replace("\"", "\\\"") + "\"";
        return String.Join(" ", parts);
    }

    private sealed class SetupForm : Form
    {
        private readonly ThreadStart _work;
        private readonly Label _title;
        private readonly Label _detail;
        private readonly ProgressBar _bar;
        public Exception Failure { get; private set; }

        public SetupForm(ThreadStart work)
        {
            _work = work;
            Text = "Ticket Factory";
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            MinimizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            ClientSize = new Size(420, 160);
            BackColor = Color.FromArgb(36, 36, 36);
            ForeColor = Color.FromArgb(220, 228, 238);
            TopMost = true;

            _title = new Label();
            _title.AutoSize = false;
            _title.Location = new Point(20, 22);
            _title.Size = new Size(380, 28);
            _title.Font = new Font("Segoe UI", 12f, FontStyle.Bold);
            _title.ForeColor = Color.White;
            _title.Text = "First time running Ticket Factory";
            Controls.Add(_title);

            _detail = new Label();
            _detail.AutoSize = false;
            _detail.Location = new Point(20, 56);
            _detail.Size = new Size(380, 40);
            _detail.Font = new Font("Segoe UI", 9.5f, FontStyle.Regular);
            _detail.ForeColor = Color.FromArgb(200, 200, 200);
            _detail.Text = "Setting up files for the first launch.\nNext time it will be much faster.";
            Controls.Add(_detail);

            _bar = new ProgressBar();
            _bar.Location = new Point(20, 110);
            _bar.Size = new Size(380, 18);
            _bar.Style = ProgressBarStyle.Marquee;
            _bar.MarqueeAnimationSpeed = 30;
            Controls.Add(_bar);

            Shown += OnShown;
        }

        private void OnShown(object sender, EventArgs e)
        {
            ThreadPool.QueueUserWorkItem(delegate
            {
                try { _work(); }
                catch (Exception ex) { Failure = ex; }
                BeginInvoke(new MethodInvoker(Close));
            });
        }
    }
}
