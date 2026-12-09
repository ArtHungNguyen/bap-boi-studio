using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;

namespace BapBoiStudioLauncher
{
    internal static class Program
    {
        private static int Main(string[] args)
        {
            Console.OutputEncoding = Encoding.UTF8;
            Console.Title = "Bap Boi Studio";

            bool noBrowser = false;
            int requestedPort = 8501;

            for (int i = 0; i < args.Length; i++)
            {
                if (string.Equals(args[i], "--no-browser", StringComparison.OrdinalIgnoreCase))
                {
                    noBrowser = true;
                }
                else if (string.Equals(args[i], "--port", StringComparison.OrdinalIgnoreCase) && i + 1 < args.Length)
                {
                    int parsed;
                    if (int.TryParse(args[i + 1], out parsed) && parsed > 0 && parsed < 65535)
                    {
                        requestedPort = parsed;
                    }
                    i++;
                }
            }

            string appDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
            string pythonExe = Path.Combine(appDir, "runtime", "python.exe");
            string appPy = Path.Combine(appDir, "app.py");
            string binDir = Path.Combine(appDir, "bin");
            string runtimeDir = Path.Combine(appDir, "runtime");

            if (!File.Exists(pythonExe))
            {
                Console.WriteLine("[Loi] Khong tim thay Python runtime tai: " + pythonExe);
                PauseIfInteractive(noBrowser);
                return 1;
            }
            if (!File.Exists(appPy))
            {
                Console.WriteLine("[Loi] Khong tim thay app.py tai: " + appPy);
                PauseIfInteractive(noBrowser);
                return 1;
            }

            EnsureStreamlitCredentials();
            int port = FindAvailablePort(requestedPort);

            Console.WriteLine("==================================================");
            Console.WriteLine("  Bap Boi Studio - YouTube Shorts 60s");
            Console.WriteLine("  Dang khoi dong tai: http://localhost:" + port);
            Console.WriteLine("  (Giu cua so nay mo trong luc su dung ung dung)");
            Console.WriteLine("==================================================");

            ProcessStartInfo psi = new ProcessStartInfo();
            psi.FileName = pythonExe;
            psi.Arguments = string.Format(
                "-m streamlit run \"{0}\" --server.port {1} --server.headless true --browser.gatherUsageStats false",
                appPy,
                port
            );
            psi.WorkingDirectory = appDir;
            psi.UseShellExecute = false;

            string existingPath = Environment.GetEnvironmentVariable("PATH") ?? "";
            psi.EnvironmentVariables["PATH"] = binDir + ";" + runtimeDir + ";" + existingPath;
            psi.EnvironmentVariables["PYTHONUTF8"] = "1";
            psi.EnvironmentVariables["PYTHONNOUSERSITE"] = "1";

            Process child = null;
            try
            {
                child = Process.Start(psi);
            }
            catch (Exception ex)
            {
                Console.WriteLine("[Loi] Khong khoi chay duoc ung dung: " + ex.Message);
                PauseIfInteractive(noBrowser);
                return 1;
            }

            if (child == null)
            {
                Console.WriteLine("[Loi] Khong tao duoc tien trinh Python.");
                PauseIfInteractive(noBrowser);
                return 1;
            }

            Console.CancelKeyPress += delegate(object sender, ConsoleCancelEventArgs e)
            {
                e.Cancel = true;
                try
                {
                    if (!child.HasExited)
                    {
                        child.Kill();
                    }
                }
                catch
                {
                }
            };

            Thread watcher = new Thread(delegate()
            {
                WaitAndOpenBrowser(port, noBrowser, child);
            });
            watcher.IsBackground = true;
            watcher.Start();

            child.WaitForExit();
            int code = child.ExitCode;
            if (code != 0)
            {
                Console.WriteLine("[Thong bao] Ung dung da dung voi ma loi: " + code);
                PauseIfInteractive(noBrowser);
            }
            return code;
        }

        private static void EnsureStreamlitCredentials()
        {
            try
            {
                string userProfile = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
                if (string.IsNullOrEmpty(userProfile)) return;
                string stDir = Path.Combine(userProfile, ".streamlit");
                string credFile = Path.Combine(stDir, "credentials.toml");
                if (!File.Exists(credFile))
                {
                    Directory.CreateDirectory(stDir);
                    File.WriteAllText(credFile, "[general]\r\nemail = \"\"\r\n", new UTF8Encoding(false));
                }
            }
            catch
            {
            }
        }

        private static int FindAvailablePort(int startPort)
        {
            for (int p = startPort; p < startPort + 50; p++)
            {
                TcpListener listener = null;
                try
                {
                    listener = new TcpListener(IPAddress.Loopback, p);
                    listener.Start();
                    return p;
                }
                catch
                {
                }
                finally
                {
                    if (listener != null)
                    {
                        try { listener.Stop(); } catch { }
                    }
                }
            }
            return startPort;
        }

        private static void WaitAndOpenBrowser(int port, bool noBrowser, Process child)
        {
            string healthUrl = "http://127.0.0.1:" + port + "/_stcore/health";
            string appUrl = "http://localhost:" + port;

            for (int i = 0; i < 90; i++)
            {
                if (child.HasExited) return;
                try
                {
                    HttpWebRequest req = (HttpWebRequest)WebRequest.Create(healthUrl);
                    req.Method = "GET";
                    req.Timeout = 1000;
                    using (HttpWebResponse resp = (HttpWebResponse)req.GetResponse())
                    {
                        if (resp.StatusCode == HttpStatusCode.OK)
                        {
                            Console.WriteLine("San sang! Dang mo trinh duyet: " + appUrl);
                            if (!noBrowser)
                            {
                                try
                                {
                                    Process.Start(new ProcessStartInfo(appUrl) { UseShellExecute = true });
                                }
                                catch (Exception ex)
                                {
                                    Console.WriteLine("Hay mo thu cong link nay tren trinh duyet: " + appUrl + " (" + ex.Message + ")");
                                }
                            }
                            return;
                        }
                    }
                }
                catch
                {
                }
                Thread.Sleep(500);
            }
        }

        private static void PauseIfInteractive(bool noBrowser)
        {
            if (!noBrowser)
            {
                Console.WriteLine("Nhan phim bat ky de dong cua so...");
                try { Console.ReadKey(true); } catch { }
            }
        }
    }
}
