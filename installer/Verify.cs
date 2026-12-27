// Test-only entry point. Build.ps1 never includes this in the downloadable installer.
using System;
using System.IO;
using System.Reflection;

internal static class Verify
{
    [STAThread]
    static int Main()
    {
        try
        {
            string here = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
            string folder = Path.Combine(here,"Test Install");
            foreach (string unsafeName in new [] { "../escape", "C:\\absolute", "\\\\host\\shared", "name:stream" })
            {
                try { Install.SafeTarget(folder,unsafeName); throw new Exception("Unsafe entry accepted."); }
                catch (InvalidDataException) { }
            }
            var setup = new Install(folder,(step,title,note) => Console.WriteLine("{0} {1} / {2}",step,title,note));
            setup.Execute();
            setup.Shortcut(here);
            if (!File.Exists(Path.Combine(here,"Reels Studio.lnk"))) throw new Exception("Shortcut missing.");
            Console.WriteLine("Installation and shortcut verified.");
            return 0;
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine(ex);
            return 1;
        }
    }
}
