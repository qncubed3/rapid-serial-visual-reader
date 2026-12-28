// Quick launcher for rsvp: with no arguments it reads the clipboard (`rsvp.py play --clip`);
// with arguments it passes them on (e.g. `rsvp-quick.exe play --file notes.md`).
// Runs pythonw, so no console window appears. Build with build-launcher.cmd.
using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows.Forms;

static class RsvpQuick
{
    [STAThread]
    static int Main(string[] args)
    {
        string script = Path.GetFullPath(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "..", "rsvp.py"));
        if (args.Length == 0) args = new[] { "play", "--clip" };
        string commandLine = Quote(script) + " " + string.Join(" ", args.Select(Quote));
        try
        {
            Process.Start(new ProcessStartInfo("pythonw.exe", commandLine) { UseShellExecute = false, CreateNoWindow = true });
            return 0;
        }
        catch (Exception e)
        {
            MessageBox.Show("Could not start pythonw.exe (is Python on PATH?)\n\n" + e.Message, "rsvp");
            return 1;
        }
    }

    // Windows command-line quoting, so phrases with spaces or quotes arrive intact.
    static string Quote(string arg)
    {
        if (arg.Length > 0 && arg.IndexOfAny(new[] { ' ', '\t', '"' }) < 0) return arg;
        var sb = new StringBuilder("\"");
        int slashes = 0;
        foreach (char c in arg)
        {
            if (c == '\\') { slashes++; continue; }
            sb.Append('\\', c == '"' ? slashes * 2 + 1 : slashes);
            slashes = 0;
            sb.Append(c);
        }
        sb.Append('\\', slashes * 2).Append('"');
        return sb.ToString();
    }
}
