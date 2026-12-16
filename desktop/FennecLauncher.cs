using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Text.RegularExpressions;
using System.Windows.Forms;

[assembly: AssemblyTitle("Fennec Desktop")]
[assembly: AssemblyDescription("Fennec Harness Research & Operator Control Plane")]
[assembly: AssemblyProduct("Fennec Harness")]
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]

class FennecLauncher
{
    static string ReadJsonString(string json, string key)
    {
        if (string.IsNullOrEmpty(json)) return "";
        Match m = Regex.Match(json, "\"" + Regex.Escape(key) + "\"\\s*:\\s*\"((?:\\\\.|[^\"])*)\"");
        if (!m.Success) return "";
        return m.Groups[1].Value.Replace("\\\\", "\\").Replace("\\\"", "\"");
    }

    static string ResolvePath(string baseDir, string raw)
    {
        if (string.IsNullOrEmpty(raw)) return "";
        if (Path.IsPathRooted(raw)) return Path.GetFullPath(raw);
        return Path.GetFullPath(Path.Combine(baseDir, raw));
    }

    static string QuoteArg(string arg)
    {
        if (string.IsNullOrEmpty(arg)) return "\"\"";
        if (arg.IndexOfAny(new char[] { ' ', '\t', '"' }) < 0) return arg;
        return "\"" + arg.Replace("\"", "\\\"") + "\"";
    }

    [STAThread]
    static int Main(string[] args)
    {
        string folder = AppDomain.CurrentDomain.BaseDirectory;
        bool quiet = Environment.GetEnvironmentVariable("FENNEC_QUIET_LAUNCHER") == "1";
        foreach (string a in args)
        {
            if (a == "--smoke-exit-ms") quiet = true;
        }

        string cfgPath = Path.Combine(folder, "runtime_config.json");
        string cfgText = File.Exists(cfgPath) ? File.ReadAllText(cfgPath) : "";

        string guiPython = Environment.GetEnvironmentVariable("FENNEC_GUI_PYTHON");
        if (string.IsNullOrEmpty(guiPython))
            guiPython = ResolvePath(folder, ReadJsonString(cfgText, "gui_python"));
        if (string.IsNullOrEmpty(guiPython) || !File.Exists(guiPython))
        {
            string fallback = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), @"Codex\2026-12-14\bu\work\neon-env\Scripts\pythonw.exe");
            if (File.Exists(fallback)) guiPython = fallback;
        }

        string fennecPython = Environment.GetEnvironmentVariable("FENNEC_PYTHON");
        if (string.IsNullOrEmpty(fennecPython))
            fennecPython = ResolvePath(folder, ReadJsonString(cfgText, "fennec_python"));

        string fennecRoot = Environment.GetEnvironmentVariable("FENNEC_PROJECT_ROOT");
        if (string.IsNullOrEmpty(fennecRoot))
        {
            string cfgRoot = ReadJsonString(cfgText, "fennec_root");
            fennecRoot = string.IsNullOrEmpty(cfgRoot) ? Path.GetFullPath(Path.Combine(folder, @"..\..")) : ResolvePath(folder, cfgRoot);
        }

        string neonSource = Environment.GetEnvironmentVariable("FENNEC_NEON_SOURCE_DIR");
        if (string.IsNullOrEmpty(neonSource))
            neonSource = ResolvePath(folder, ReadJsonString(cfgText, "neon_source"));

        string srcDir = Path.Combine(fennecRoot, "src");
        string appEntry = Path.Combine(srcDir, @"fennec_desktop\app.py");
        string tutorialPath = Path.Combine(folder, "Fennec-Tutorial.html");

        try
        {
            if (string.IsNullOrEmpty(guiPython) || !File.Exists(guiPython))
            {
                throw new IOException(
                    "Could not locate the PySide6 GUI Python runtime (pythonw.exe).\n\n" +
                    "Check runtime_config.json beside Fennec.exe or set FENNEC_GUI_PYTHON.\n" +
                    "See USER_GUIDE.md for recovery and build instructions."
                );
            }
            if (!File.Exists(appEntry))
            {
                throw new IOException(
                    "Could not find src\\fennec_desktop\\app.py under:\n" + fennecRoot + "\n\n" +
                    "Keep dist\\Fennec-Desktop\\Fennec.exe with the Fennec repository or update fennec_root in runtime_config.json."
                );
            }

            List<string> argParts = new List<string>();
            argParts.Add("-I");
            argParts.Add("-B");
            argParts.Add(QuoteArg(appEntry));
            foreach (string a in args) argParts.Add(QuoteArg(a));

            ProcessStartInfo start = new ProcessStartInfo(guiPython, string.Join(" ", argParts.ToArray()));
            start.WorkingDirectory = fennecRoot;
            start.UseShellExecute = false;
            start.CreateNoWindow = true;
            start.RedirectStandardError = true;
            start.EnvironmentVariables["PYTHONPATH"] = srcDir;
            start.EnvironmentVariables["FENNEC_PROJECT_ROOT"] = fennecRoot;
            start.EnvironmentVariables["FENNEC_LAUNCHER"] = "1";
            start.EnvironmentVariables["PYTHONUTF8"] = "1";
            if (!string.IsNullOrEmpty(fennecPython) && File.Exists(fennecPython))
                start.EnvironmentVariables["FENNEC_PYTHON"] = fennecPython;
            if (!string.IsNullOrEmpty(neonSource) && Directory.Exists(neonSource))
                start.EnvironmentVariables["FENNEC_NEON_SOURCE_DIR"] = neonSource;
            if (File.Exists(tutorialPath))
                start.EnvironmentVariables["FENNEC_TUTORIAL_PATH"] = tutorialPath;

            using (Process p = Process.Start(start))
            {
                string errText = p.StandardError.ReadToEnd();
                p.WaitForExit();
                if (p.ExitCode != 0 && !quiet)
                {
                    string detail = string.IsNullOrWhiteSpace(errText) ? "" : ("\n\nDetails:\n" + errText.Trim());
                    if (detail.Length > 900) detail = detail.Substring(0, 900) + "...";
                    MessageBox.Show(
                        "Fennec Desktop stopped unexpectedly (exit code " + p.ExitCode + ").\n" +
                        "Run \"" + Path.Combine(folder, "Fennec.cmd") + "\" from a terminal to inspect full output." + detail,
                        "Fennec Desktop",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Warning
                    );
                }
                return p.ExitCode;
            }
        }
        catch (Exception ex)
        {
            if (!quiet)
            {
                MessageBox.Show(ex.Message, "Fennec Desktop", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            return 1;
        }
    }
}
