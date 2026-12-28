using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("Reels Studio Setup")]
[assembly: AssemblyProduct("Reels Studio")]
[assembly: AssemblyDescription("Per-user Windows x64 installation for Reels Studio")]
[assembly: AssemblyVersion("2.0.0.0")]
[assembly: AssemblyInformationalVersion("2.0.0-beta")]

internal sealed class Setup : Form
{
    readonly Color mint=Color.FromArgb(157,228,203);
    readonly Color muted=Color.FromArgb(177,191,210);
    readonly Color panel=Color.FromArgb(36,46,61);
    readonly Label stage, heading, message, status;
    readonly Panel fill;
    readonly Button action, log, folder;
    readonly Install install;
    readonly Stopwatch elapsed=new Stopwatch();
    readonly System.Windows.Forms.Timer timer=new System.Windows.Forms.Timer { Interval=1000 };
    bool running, complete;

    [STAThread]
    static void Main()
    {
        using (var singleton=new Mutex(false,@"Local\ReelsStudioSetup.v1"))
        {
            bool acquired;
            try { acquired=singleton.WaitOne(0); } catch (AbandonedMutexException) { acquired=true; }
            if (!acquired) { MessageBox.Show("Reels Studio Setup is already running."); return; }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            var form=new Setup();
            form.Shown+=(s,e) => form.StartSetup();
            Application.Run(form);
            singleton.ReleaseMutex();
        }
    }

    Label Copy(string text,int x,int y,int w,int h,float size,Color ink,bool bold)
    {
        var label=new Label { Text=text, AutoSize=false, Left=x, Top=y, Width=w, Height=h,
            UseMnemonic=false, ForeColor=ink, Font=new Font("Segoe UI",size,bold ? FontStyle.Bold : FontStyle.Regular) };
        Controls.Add(label);
        return label;
    }

    Button ControlButton(string text,int x,int w,bool primary)
    {
        var button=new Button { Text=text, Left=x, Top=322, Width=w, Height=42,
            BackColor=primary ? mint : panel, ForeColor=primary ? BackColor : ForeColor,
            Cursor=Cursors.Hand, FlatStyle=FlatStyle.Flat, Font=new Font("Segoe UI",10,FontStyle.Bold) };
        button.FlatAppearance.BorderSize=0;
        Controls.Add(button);
        return button;
    }

    Setup()
    {
        Text="Reels Studio Setup";
        Icon=Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location);
        StartPosition=FormStartPosition.CenterScreen;
        MaximizeBox=false;
        FormBorderStyle=FormBorderStyle.FixedSingle;
        AutoScaleDimensions=new SizeF(96,96);
        AutoScaleMode=AutoScaleMode.Dpi;
        ClientSize=new Size(600,394);
        BackColor=Color.FromArgb(18,22,28);
        ForeColor=Color.FromArgb(244,246,251);
        var path=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"ReelsStudio");
        install=new Install(path,(n,t,m) => BeginInvoke((Action)(() => Progress(n,t,m))));
        Controls.Add(new PictureBox { Left=26,Top=19,Height=48,Width=48,Image=Icon.ToBitmap(),
            SizeMode=PictureBoxSizeMode.Zoom });
        Copy("Reels Studio",81,24,270,42,18,ForeColor,true);
        Copy("WINDOWS   /   X64",433,34,150,26,9,muted,true);
        stage=Copy("INSTALLING",30,96,540,25,10,mint,true);
        heading=Copy("Setting up your editor",28,123,550,45,20,ForeColor,true);
        message=Copy("",30,178,540,54,11,muted,false);
        var bar=new Panel { Left=32, Top=238, Width=536, Height=6, BackColor=panel };
        fill=new Panel { Left=0,Top=0,Height=6,Width=1,BackColor=mint };
        bar.Controls.Add(fill);
        Controls.Add(bar);
        status=Copy("Keep your PC online. Setup will create a Reels Studio shortcut.",30,262,542,50,10,muted,false);
        log=ControlButton("View log",32,110,false);
        log.Click+=(s,e) => {
            if (File.Exists(install.LogFile))
                Open(Path.Combine(Environment.SystemDirectory,"notepad.exe"),"\""+install.LogFile+"\"");
            else MessageBox.Show("The setup log is not available yet.");
        };
        folder=ControlButton("Open folder",154,125,false);
        folder.Visible=false;
        folder.Click+=(s,e) => Open(install.Root,"");
        action=ControlButton("Cancel",394,174,true);
        timer.Tick+=(s,e) => {
            status.Text=String.Format("{0:00}:{1:00} elapsed    /    Keep your PC online until installation finishes.",
                (int)elapsed.Elapsed.TotalMinutes,elapsed.Elapsed.Seconds);
        };
        FormClosed+=(s,e) => timer.Dispose();
        action.Click+=(s,e) => {
            if (running) Stop();
            else if (!complete) StartSetup();
            else if (Open(Path.Combine(install.Root,"Open Studio.cmd"),"")) Close();
        };
        FormClosing+=(s,e) => {
            if (running && e.CloseReason==CloseReason.UserClosing) { e.Cancel=true; Stop(); }
        };
    }

    bool Open(string path,string args)
    {
        try
        {
            Process.Start(new ProcessStartInfo(path,args) { UseShellExecute=true, WorkingDirectory=install.Root });
            return true;
        }
        catch (Exception ex) { MessageBox.Show(ex.Message,Text); return false; }
    }

    void Progress(int n,string title,string note)
    {
        if (!running || install.Stopping) return;
        stage.Text="STEP  "+n+"  OF  "+Install.Steps;
        heading.Text=title;
        message.Text=note;
        fill.Width=Math.Max(6,fill.Parent.ClientSize.Width*(n-1)/Install.Steps);
    }

    void Stop()
    {
        if (install.Stopping) return;
        install.Stopping=true;
        action.Enabled=false;
        message.Text="Stopping safely after the current operation. Run Setup again to finish.";
    }

    void StartSetup()
    {
        running=true;
        elapsed.Restart();
        timer.Start();
        install.Stopping=false;
        action.Enabled=true;
        action.Text="Cancel";
        status.Text="Keep your PC online. Setup will create a Reels Studio shortcut.";
        Progress(1,"Preparing Studio","Checking your installation.");
        var worker=new Thread(() => {
            string error=null;
            bool shortcut=true;
            try
            {
                install.Execute();
                try { install.Shortcut(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory)); }
                catch (Exception) { shortcut=false; }
            }
            catch (Exception ex) { error=ex.Message; }
            BeginInvoke((Action)(() => Finish(error,shortcut)));
        });
        worker.IsBackground=true;
        worker.SetApartmentState(ApartmentState.STA);
        worker.Start();
    }

    void Finish(string error,bool shortcut)
    {
        running=false;
        timer.Stop();
        action.Enabled=true;
        complete=error==null;
        if (complete)
        {
            fill.Width=fill.Parent.ClientSize.Width;
            stage.Text="INSTALLATION COMPLETE";
            heading.Text="Ready for your first reel";
            message.Text=shortcut ? "Open Studio to get started. It checks GitHub for updates and applies them the next time it opens."
                : "Studio is installed. Windows could not create the shortcut. Use Open Studio.cmd in the install folder.";
            status.Text=install.Root;
            folder.Visible=true;
            action.Text="Open Studio";
        }
        else
        {
            stage.Text=install.Stopping ? "PAUSED" : "SETUP NEEDS ATTENTION";
            heading.Text=install.Stopping ? "Installation stopped" : "Setup could not finish";
            message.Text=install.Stopping ? "You can resume later by opening this installer again." : error;
            status.Text="Close any running Studio windows and check your connection. See View log for details.";
            action.Text="Retry";
        }
    }
}
