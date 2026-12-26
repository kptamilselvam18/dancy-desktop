using System;
using System.IO;
using System.Reflection;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Threading;
using System.Windows.Forms;
using System.Diagnostics;
using System.Net;
using System.Threading.Tasks;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

static class Boot {
    static bool HasBackend(string root){
        return File.Exists(Path.Combine(root,"backend","desktop.py")) &&
               File.Exists(Path.Combine(root,"backend","dancy","settings.py"));
    }
    static string Locate([System.Runtime.CompilerServices.CallerFilePath] string source=""){
        string local=AppDomain.CurrentDomain.BaseDirectory;
        if(HasBackend(local))return local;
        string installed=Path.GetDirectoryName(source);
        if(!String.IsNullOrEmpty(installed) && HasBackend(installed))return installed;
        return local;
    }
    public static readonly string Dir=Locate();
    public static readonly string Lib=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), @"Microsoft Office\root\Office16\ADDINS\Microsoft Power Query for Excel Integrated\bin");
    public static bool test;
    public static void Report(string msg){
        File.AppendAllText(Path.Combine(Dir,"DancY.log"),DateTime.Now+" "+msg+Environment.NewLine);
    }
    [STAThread] static void Main(string[] args){
        test=Array.IndexOf(args,"--check")>=0;
        if(!HasBackend(Dir)){
            Environment.ExitCode=2;
            if(!test)MessageBox.Show("DancY needs the backend folder. Open DancY.exe from the complete installation folder or rebuild it there.","DancY");
            return;
        }
        AppDomain.CurrentDomain.AssemblyResolve+=(s,e)=>{
            string name=new AssemblyName(e.Name).Name;
            if(name!="Microsoft.Web.WebView2.Core" && name!="Microsoft.Web.WebView2.WinForms")return null;
            return Assembly.LoadFrom(Path.Combine(Lib,name+".dll"));
        };
        try{
            bool first;
            using(var mutex=new Mutex(true,@"Local\DancYWorkPC",out first))
            using(var signal=new EventWaitHandle(false,EventResetMode.AutoReset,@"Local\DancYWorkShow")){
                if(!first){ if(!test)signal.Set();return; }
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Run(signal);
            }
        } catch(Exception ex){ Report(ex.ToString()); Environment.ExitCode=1; if(!test)MessageBox.Show(ex.Message,"DancY"); }
    }
    [System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)]
    static void Run(EventWaitHandle signal){Application.Run(new Desk(signal));}
}
class Desk:Form {
    const string Home="http://127.0.0.1:8076/";
    WebView2 web;
    Process server;
    NotifyIcon tray;
    Label loading;
    System.Windows.Forms.Timer timer;
    bool ready=false, closing=false;
    public Desk(EventWaitHandle signal){
        Text="DancY  |  NSE stock research";
        Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        MinimumSize=new Size(960,640);Size=new Size(1320,840);
        StartPosition=FormStartPosition.CenterScreen;WindowState=FormWindowState.Maximized;
        BackColor=Color.FromArgb(246,247,251);
        if(Boot.test){Opacity=0;ShowInTaskbar=false;}
        loading=new Label{Text="DancY\n\nOpening your stock database…",Dock=DockStyle.Fill,TextAlign=ContentAlignment.MiddleCenter,Font=new Font("Segoe UI",15,FontStyle.Bold),ForeColor=Color.FromArgb(65,62,180)};
        Controls.Add(loading);
        var bar=new FlowLayoutPanel{Dock=DockStyle.Top,Height=44,BackColor=Color.FromArgb(25,30,55),Padding=new Padding(6,3,0,0),WrapContents=false};
        Controls.Add(bar);
        Btn(bar,"‹  Back",()=>{if(web.CanGoBack)web.GoBack();});
        Btn(bar,"Forward  ›",()=>{if(web.CanGoForward)web.GoForward();});
        Btn(bar,"Reload",()=>web.Reload());
        Btn(bar,"Home",()=>Go(""));
        Btn(bar,"All NSE",()=>Go("stocks/"));
        Btn(bar,"Screens",()=>Go("screens/"));
        Btn(bar,"Research",()=>Go("research/"));
        Btn(bar,"Updates",()=>Go("#updates"));
        Btn(bar,"Hide to tray",()=>Hide());
        var menu=new ContextMenuStrip();
        menu.Items.Add("Open DancY",null,(s,e)=>Restore());
        menu.Items.Add("Market data updates",null,(s,e)=>{Restore();if(ready)Go("#updates");});
        menu.Items.Add("Exit DancY",null,(s,e)=>Close());
        tray=new NotifyIcon{Text="DancY • NSE stock research",Icon=Icon,Visible=!Boot.test,ContextMenuStrip=menu};
        tray.DoubleClick+=(s,e)=>Restore();
        timer=new System.Windows.Forms.Timer{Interval=600};
        timer.Tick+=(s,e)=>{if(signal.WaitOne(0))Restore();if(ready && server!=null && server.HasExited)Fail("The local server stopped. Reopen DancY.");};
        timer.Start();
        Shown+=async(s,e)=>await OpenApp();
    }
    void Btn(Control bar,string text,Action run){
        var b=new Button{AutoSize=true,Height=32,Text=text,ForeColor=Color.White,FlatStyle=FlatStyle.Flat,Font=new Font("Segoe UI",9),Cursor=Cursors.Hand};
        b.FlatAppearance.BorderSize=0;b.FlatAppearance.MouseOverBackColor=Color.FromArgb(66,64,156);
        b.Click+=(s,e)=>{if(ready)run();};bar.Controls.Add(b);
    }
    void Go(string path){web.CoreWebView2.Navigate(Home+path);}
    void Restore(){Show();if(WindowState==FormWindowState.Minimized)WindowState=FormWindowState.Normal;Activate();}
    void Fail(string error){
        if(closing)return;
        ready=false;Boot.Report(error);Environment.ExitCode=1;
        if(!Boot.test)MessageBox.Show(error,"DancY",MessageBoxButtons.OK,MessageBoxIcon.Error);
        Close();
    }
    static bool Online(){
        try{
            var req=(HttpWebRequest)WebRequest.Create(Home+"healthz");req.Proxy=null;req.Timeout=650;req.AllowAutoRedirect=false;
            using(var resp=req.GetResponse())using(var r=new StreamReader(resp.GetResponseStream()))return r.ReadToEnd()=="ok";
        }catch{return false;}
    }
    static void External(string url){
        Uri u;if(Uri.TryCreate(url,UriKind.Absolute,out u)&&(u.Scheme=="https" || u.Scheme=="http"))
            Process.Start(new ProcessStartInfo(u.AbsoluteUri){UseShellExecute=true});
    }
    async Task OpenApp(){
        try{
            Boot.Report("Starting desktop");
            string backend=Path.Combine(Boot.Dir,"backend");
            if(!await Task.Run(()=>Online())){
                if(closing)return;
                var psi=new ProcessStartInfo(@"C:\Python314\python.exe","desktop.py --window"){
                    WorkingDirectory=backend,CreateNoWindow=true,UseShellExecute=false,RedirectStandardInput=true,RedirectStandardOutput=true};
                if(Boot.test)psi.EnvironmentVariables["DANCY_TEST"]="1";
                Boot.Report("Opening database");
                server=Process.Start(psi);
                var hello=server.StandardOutput.ReadLineAsync();
                if(await Task.WhenAny(hello,Task.Delay(90000))!=hello || await hello!="DANCY_READY")
                    throw new Exception("Server startup failed. Check backend\\window.log.");
                
            }
            if(closing)return;
            Boot.Report("Server ready");
            CoreWebView2Environment.SetLoaderDllFolderPath(Boot.Lib);
            web=new WebView2{Dock=DockStyle.Fill};
            Controls.Add(web);web.BringToFront();
            Boot.Report("Loading WebView2");
            var env=await CoreWebView2Environment.CreateAsync(null,Path.Combine(Boot.Dir,".window-profile"));
            await web.EnsureCoreWebView2Async(env);
            if(closing)return;
            web.CoreWebView2.NewWindowRequested+=(s,e)=>{e.Handled=true; External(e.Uri);};
            web.CoreWebView2.NavigationStarting+=(s,e)=>{if(Boot.test)Boot.Report("Navigation "+e.Uri);if(!e.Uri.StartsWith(Home,StringComparison.OrdinalIgnoreCase)){e.Cancel=true;External(e.Uri);}};
            web.CoreWebView2.ProcessFailed+=(s,e)=>Boot.Report("WebView failed "+e.ProcessFailedKind);web.CoreWebView2.DOMContentLoaded+=(s,e)=>Boot.Report("DOM loaded");web.CoreWebView2.NavigationCompleted+=async(s,e)=>{
                if(closing)return;
                if(Boot.test)Boot.Report("Navigation result "+e.WebErrorStatus);if(!e.IsSuccess){if(!ready)Fail("Page unavailable: "+e.WebErrorStatus);return;}
                loading.Hide();ready=true;
                if(Boot.test){
                    var ok=await web.ExecuteScriptAsync("!!document.querySelector('.hero [data-search]')");
                    Boot.Report("Rendered home: "+ok);
                    await web.ExecuteScriptAsync("var field=document.querySelector('.hero input'); field.value='TCS';field.dispatchEvent(new Event('input'));");
                    string match="false";
                    for(int i=0;i<25 && match!="true";i++){
                        await Task.Delay(200);
                        match=await web.ExecuteScriptAsync("!!document.querySelector('.hero .suggest a[href*=TCS]')");
                    }
                    Boot.Report("TCS found: "+match);
                    if(ok!="true" || match!="true")Environment.ExitCode=1;
                    Close();
                }
            };
            Boot.Report("Opening home");Go("");
        }catch(Exception ex){Boot.Report(ex.ToString());Fail(ex.Message);}
    }
    protected override void OnFormClosing(FormClosingEventArgs e){
        closing=true;timer.Stop();tray.Visible=false;tray.Dispose();
        if(web!=null)web.Dispose();
        if(server!=null){try{server.StandardInput.Close();}catch{}server.Dispose();}
        base.OnFormClosing(e);
    }
}

