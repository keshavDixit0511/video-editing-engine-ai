// Build on Windows with the .NET Framework compiler via Build.ps1.
using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;

internal sealed class Install
{
    const string Uv = "https://github.com/astral-sh/uv/releases/download/0.13.14/uv-x86_64-pc-windows-msvc.zip";
    const string UvHash = "6590eab7ee7abf178b34ac8213e3b9ecff61c79c04a4f84cc381481cd0269113";
    const string Node = "https://nodejs.org/dist/v24.24.0/node-v24.24.0-win-x64.zip";
    const string NodeHash = "97cde0e6f2bfc44422cdb37ea507ca06f257b8bd70852ee532d44684e46561fc";
    const string FF = "https://github.com/GyanD/codexffmpeg/releases/download/9.0.2/ffmpeg-9.0.2-essentials_build.zip";
    const string FFHash = "60f467265b1e312373dbcd92200c2618a74850f98d3d078e94296bb3fa2047ba";
    const string VC = "https://download.visualstudio.microsoft.com/download/pr/c5d455ba-0384-409f-a5c4-c8faba4b0205/7ACA0477C32519E54D888102ECF02495C8C05F83D61858A73BF75958DDC29835/VC_redist.x64.exe";
    const string VCHash = "7aca0477c32519e54d888102ecf02495c8c05f83d61858a73bf75958ddc29835";

    internal readonly string Root;
    internal readonly string LogFile;
    internal volatile bool Stopping=false;
    readonly Action<int,string,string> report;
    readonly object guard = new object();
    StreamWriter log;
    int step;
    string title;
    internal const int Steps = 11;

    internal Install(string root, Action<int,string,string> update)
    {
        Root = Path.GetFullPath(root);
        LogFile = Path.Combine(Root, "setup.log");
        report = update;
    }

    string At(string name) { return Path.Combine(Root,name); }

    void Write(string message)
    {
        lock (guard) log.WriteLine(DateTime.Now.ToString("HH:mm:ss") + "  " + message);
    }

    void Check()
    {
        if (Stopping) throw new OperationCanceledException();
    }

    void Step(int number, string heading, string message)
    {
        Check();
        step = number;
        title = heading;
        Write(heading);
        report(step,title,message);
    }

    // Hash before using either an existing download or a new file.
    internal static string Digest(string file)
    {
        using (var input = File.OpenRead(file))
        using (var sha = SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(input)).Replace("-","").ToLowerInvariant();
    }

    string Fetch(string url, string expected)
    {
        string cache = At(@".tools\downloads");
        Directory.CreateDirectory(cache);
        string file = Path.Combine(cache,expected + Path.GetExtension(new Uri(url).AbsolutePath));
        if (File.Exists(file) && Digest(file)==expected) return file;
        string partial = file + ".partial";
        for (int attempt=1; ; attempt++)
        {
            Check();
            try
            {
                Write("Fetching " + url);
                var request = (HttpWebRequest)WebRequest.Create(url);
                request.UserAgent="ReelsStudioSetup/1.0";
                request.Timeout=60000;
                request.ReadWriteTimeout=120000;
                using (var response = (HttpWebResponse)request.GetResponse())
                using (var input = response.GetResponseStream())
                using (var output = File.Create(partial))
                {
                    if (response.ResponseUri.Scheme!="https") throw new InvalidDataException("HTTPS required.");
                    byte[] buffer = new byte[131072];
                    int count;
                    long received = 0;
                    var clock = Stopwatch.StartNew();
                    while ((count=input.Read(buffer,0,buffer.Length))>0)
                    {
                        Check();
                        output.Write(buffer,0,count);
                        received+=count;
                        if (clock.ElapsedMilliseconds>250)
                        {
                            report(step,title,String.Format("Downloaded {0:N1} MB",received/1048576.0));
                            clock.Restart();
                        }
                    }
                }
                if (Digest(partial)!=expected)
                    throw new InvalidDataException("Download integrity check failed. No unverified file was used.");
                if (File.Exists(file)) File.Delete(file);
                File.Move(partial,file);
                return file;
            }
            catch (WebException ex)
            {
                Write(ex.Message);
                if (attempt==3) throw;
                report(step,title,"Connection interrupted. Retrying the download...");
                Thread.Sleep(1800*attempt);
            }
        }
    }

    internal static string SafeTarget(string directory, string relative)
    {
        string prefix=Path.GetFullPath(directory).TrimEnd('\\')+"\\";
        if (String.IsNullOrWhiteSpace(relative) || Path.IsPathRooted(relative) || relative.Contains(":"))
            throw new InvalidDataException("Invalid package path.");
        string path = Path.GetFullPath(Path.Combine(prefix,relative));
        if (!path.StartsWith(prefix,StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Package entry outside installation folder.");
        return path;
    }

    // Only approved archives reach this function. The app package lists source files
    // explicitly and never includes the user's working media or export folders.
    internal static void Expand(Stream input,string directory,string prefix,string onlyFile)
    {
        int files=0;
        using (var archive=new ZipArchive(input,ZipArchiveMode.Read))
        {
            foreach (var entry in archive.Entries)
            {
                string relative=entry.FullName.Replace('\\','/');
                if (relative.EndsWith("/") || !relative.StartsWith(prefix,StringComparison.Ordinal)) continue;
                relative=relative.Substring(prefix.Length);
                if (onlyFile!=null && relative!=onlyFile) continue;
                string path=SafeTarget(directory,relative);
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                string temp=path+".setup-new";
                using (var src=entry.Open())
                using (var dest=File.Create(temp)) src.CopyTo(dest);
                if (!File.Exists(path)) File.Move(temp,path);
                else
                {
                    // ReplaceFile is unavailable on some virtual and non-NTFS volumes.
                    // Leave identical files untouched, including any running tools.
                    if (new FileInfo(path).Length!=entry.Length || Digest(temp)!=Digest(path))
                        File.Copy(temp,path,true);
                    File.Delete(temp);
                }
                files++;
            }
        }
        if (files==0) throw new InvalidDataException("The package contains no expected files.");
    }

    void Tool(string url,string hash,string directory,string prefix,string onlyFile)
    {
        using (var stream=File.OpenRead(Fetch(url,hash)))
            Expand(stream,At(directory),prefix,onlyFile);
    }

    // No shell command construction. Program paths are absolute, arguments below
    // are constant and relative to the install directory (including paths with spaces).
    void Run(string exe,string arguments)
    {
        Check();
        Write(exe + " " + arguments);
        var config=new ProcessStartInfo(At(exe),arguments) {
            WorkingDirectory=Root, UseShellExecute=false, CreateNoWindow=true,
            RedirectStandardOutput=true, RedirectStandardError=true,
            StandardOutputEncoding=Encoding.UTF8, StandardErrorEncoding=Encoding.UTF8
        };
        var env=config.EnvironmentVariables;
        env["PATH"]=At(@".venv\Scripts")+";"+At(@".tools\node")+";"+At(@".tools\ffmpeg\bin")+";"+At(@"node_modules\.bin")+";"+env["PATH"];
        env["HYPERFRAMES_NO_TELEMETRY"]="1";
        env["UV_PYTHON_INSTALL_DIR"]=At(@".tools\python");
        env["UV_NO_CONFIG"]="1";
        env["UV_NO_PROGRESS"]="1";
        env["UV_HTTP_TIMEOUT"]="180";
        env["UV_HTTP_RETRIES"]="4";
        env["HF_HOME"]=At(@".cache\huggingface");
        env["HF_HUB_DISABLE_XET"]="1";
        env["HF_HUB_DISABLE_IMPLICIT_TOKEN"]="1";
        env["HF_HUB_DOWNLOAD_TIMEOUT"]="180";
        env["HF_HUB_DISABLE_PROGRESS_BARS"]="1";
        env["PYTHONUTF8"]="1";
        env["PYTHONNOUSERSITE"]="1";
        env.Remove("HF_HUB_OFFLINE");
        env.Remove("PYTHONHOME");
        env.Remove("PYTHONPATH");
        env.Remove("VIRTUAL_ENV");
        using (var process = new Process { StartInfo=config })
        {
            DataReceivedEventHandler output = (sender,e) => {
                if (!String.IsNullOrWhiteSpace(e.Data)) Write(e.Data);
            };
            process.OutputDataReceived+=output;
            process.ErrorDataReceived+=output;
            process.Start();
            process.BeginOutputReadLine();
            process.BeginErrorReadLine();
            // Let a package manager finish its current operation before stopping.
            process.WaitForExit();
            Check();
            if (process.ExitCode!=0)
                throw new InvalidOperationException(title+" failed (exit "+process.ExitCode+"). See the setup log for details.");
        }
    }

    void Runtime()
    {
        string system=Environment.SystemDirectory;
        if (File.Exists(Path.Combine(system,"msvcp140.dll")) &&
            File.Exists(Path.Combine(system,"vcruntime140_1.dll"))) return;
        string vc=Fetch(VC,VCHash);
        report(step,title,"Approve Microsoft's Visual C++ installer if Windows asks.");
        using (var p=Process.Start(new ProcessStartInfo(vc,"/install /passive /norestart") {
            UseShellExecute=true, WorkingDirectory=Path.GetDirectoryName(vc) }))
        {
            p.WaitForExit();
            if (p.ExitCode==3010) throw new InvalidOperationException("Restart Windows, then run Setup again.");
            if (p.ExitCode!=0 && p.ExitCode!=1638)
                throw new InvalidOperationException("Visual C++ runtime installation failed. Please retry.");
        }
    }

    internal void Execute()
    {
        if (!Environment.Is64BitOperatingSystem ||
            Environment.GetEnvironmentVariable("PROCESSOR_ARCHITECTURE")!="AMD64")
            throw new PlatformNotSupportedException("This installer requires Windows x64.");
        string marker=At(".reels-studio-install");
        if (Directory.Exists(Root) && !File.Exists(marker) &&
            Directory.GetFileSystemEntries(Root).Length!=0)
            throw new IOException("Setup found an unrelated folder at "+Root+". Move it aside before retrying.");
        Directory.CreateDirectory(Root);
        bool prior=File.Exists(marker) && File.Exists(At(@".venv\Scripts\python.exe")) &&
            File.Exists(At(@".tools\node\node.exe")) && File.Exists(At(@".tools\ffmpeg\bin\ffmpeg.exe")) &&
            File.Exists(At(@"node_modules\hyperframes\bin\hyperframes.mjs")) &&
            File.Exists(At(@".cache\whisper\base.pt")) && File.Exists(At("studio.py"));
        File.WriteAllText(marker,"Reels Studio for Windows x64");
        using (var gate=new FileStream(At(".setup.lock"),FileMode.OpenOrCreate,FileAccess.Write,FileShare.None))
        using (log=new StreamWriter(LogFile,true,new UTF8Encoding(false)) {AutoFlush=true})
        {
            try
            {
                Write("Starting Reels Studio Setup");
                ServicePointManager.SecurityProtocol=SecurityProtocolType.Tls12;
                if (prior && File.Exists(At(@".updates\installed.json")) && File.Exists(At("studio_update.py")))
                {
                    Step(9,"Checking for updates","Keeping your installation and checking GitHub for changes.");
                    Run(@".venv\Scripts\python.exe","studio_update.py --check-update");
                    Step(11,"Ready to open Studio","Any updates will be applied when Studio starts.");
                    return;
                }
                if (prior && !File.Exists(At(@".updates\installed.json")) &&
                    (!File.Exists(At("studio_update.py")) || Directory.Exists(At(@".updates\enable"))))
                {
                    Step(1,"Enabling automatic updates","Keeping the existing tools, AI models, and projects.");
                    using (var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("Studio.zip"))
                        Expand(stream,At(@".updates\enable"),"",null);
                    Step(10,"Connecting your existing copy","Installing the updater and checking the Studio launcher.");
                    Run(@".venv\Scripts\python.exe",@".updates\enable\studio_update.py --enable");
                    Step(11,"Checking your installation","Verifying the updated editor.");
                    Run(@".venv\Scripts\python.exe","studio.py --check");
                    Write("Automatic updates enabled without reinstalling dependencies.");
                    return;
                }
                Step(1,"Preparing Studio","Installing the editor, templates and quick-start guide.");
                using (var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("Studio.zip"))
                    Expand(stream,Root,"",null);
                Step(2,"Checking Windows components","Checking Microsoft Visual C++ runtime support.");
                Runtime();
                Step(3,"Installing private Python","Setting up Python 3.11 with desktop support.");
                Tool(Uv,UvHash,".tools","","uv.exe");
                const string python=@".venv\Scripts\python.exe";
                const string uv=@".tools\uv.exe";
                if (!File.Exists(At(python)))
                    Run(uv,@"venv --managed-python --python 3.11.18 .venv");
                Run(python,"-c \"import tkinter; print(tkinter.Tcl().eval('info patchlevel'))\"");
                Step(4,"Installing editing libraries","The first installation downloads large packages. Keep this window open.");
                Run(uv,@"pip install --python .venv\Scripts\python.exe -r requirements.txt");
                Step(5,"Installing FFmpeg","Adding the local video and audio tools.");
                Tool(FF,FFHash,@".tools\ffmpeg","ffmpeg-9.0.2-essentials_build/",null);
                Run(@".tools\ffmpeg\bin\ffmpeg.exe","-version");
                Step(6,"Installing Node.js","Preparing a private Node.js runtime.");
                Tool(Node,NodeHash,@".tools\node","node-v24.24.0-win-x64/",null);
                Step(7,"Installing Hyperframes","Preparing motion graphics and the rendering browser.");
                const string node=@".tools\node\node.exe";
                Run(node,@".tools\node\node_modules\npm\bin\npm-cli.js ci --no-audit --no-fund");
                Run(node,@"node_modules\hyperframes\bin\hyperframes.mjs browser ensure");
                Step(8,"Downloading vision models","Preparing face tracking, background masks and image matching.");
                Run(python,"vision_setup.py");
                Step(9,"Downloading Faster Whisper","Setting up local speech recognition. This is a large download.");
                Run(python,"-c \"from faster_whisper import WhisperModel; WhisperModel('small', device='cpu', compute_type='int8')\"");
                Step(10,"Downloading Whisper base","Preparing backup transcription and narration captions.");
                Run(python,"-c \"import whisper; whisper.load_model('base', device='cpu', download_root='.cache/whisper')\"");
                Step(11,"Checking your installation","Testing Studio, the video tools and the downloaded models.");
                Run(python,"engine.py doctor");
                Run(python,"studio.py --check");
                Run(python,"studio_update.py --init");
                Write("Installation checks passed.");
            }
            catch (Exception ex)
            {
                Write(ex.ToString());
                throw;
            }
        }
    }

    internal void Shortcut(string directory)
    {
        Directory.CreateDirectory(directory);
        dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        string path=Path.Combine(directory,"Reels Studio.lnk");
        dynamic link=shell.CreateShortcut(path);
        if (File.Exists(path) && !String.Equals((string)link.TargetPath,At("Open Studio.cmd"),StringComparison.OrdinalIgnoreCase))
            throw new IOException("An unrelated shortcut already uses this name.");
        link.TargetPath=At("Open Studio.cmd");
        link.WorkingDirectory=Root;
        link.Description="Edit your recordings in Reels Studio";
        link.IconLocation=At("Studio.ico");
        link.WindowStyle=7;
        link.Save();
    }
}
