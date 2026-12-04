#requires -Version 5.0
<#
.SYNOPSIS
Download the Windows Hearthstone client from Blizzard, or check its availability.
.EXAMPLE
.\download_hearthstone.ps1 -Languages enUS,frFR -Check
.EXAMPLE
.\download_hearthstone.ps1 -OutputFolder D:\HearthstoneClients\37.0.0.254477
#>
[CmdletBinding(DefaultParameterSetName='Download')]
param(
    [ValidatePattern('^\d+(\.\d+){3,4}$')][string]$Version = '37.0.0.254477',
    [string[]]$Languages,
    [Parameter(ParameterSetName='Check')][switch]$Check,
    [Parameter(ParameterSetName='List')][switch]$List,
    [Parameter(ParameterSetName='Download',Position=0)][string]$OutputFolder,
    [Parameter(ParameterSetName='Download')][string]$Reuse,
    [ValidateRange(1,16)][int]$Jobs = 8
)
$ErrorActionPreference = 'Stop'
# Windows PowerShell uses .NET Framework. Enable TLS 1.2 for older defaults.
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

# Use the built-in .NET compiler for binary parsing, chunk decoding and parallel I/O.
if (-not ('HearthstoneRecovery.Client' -as [type])) {
Add-Type -IgnoreWarnings -WarningAction SilentlyContinue -TypeDefinition @'
#pragma warning disable 0618

using System;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Text;
using System.Linq;
using System.Collections.Generic;
using System.Collections.Concurrent;
using System.Security.Cryptography;
using System.Threading;
using System.Threading.Tasks;
using System.Text.RegularExpressions;

namespace HearthstoneRecovery {
public class Entry {
    public string Name, Hash, Encoded;
    public long Size;
}
public class Route {
    public string Key;
    public long Offset, Size;
}
public class Missing : IOException {
    public Missing(string message) : base(message) {}
}

public class Client {
    static readonly string[] Hosts = {"us.cdn.blizzard.com","eu.cdn.blizzard.com","level3.ssl.blizzard.com"};
    readonly ParallelOptions parallel;
    readonly Dictionary<string,byte[]> masks = new Dictionary<string,byte[]>();
    readonly byte[] manifest;
    readonly int count, first;
    public Client(string buildKey, int jobs) {
        parallel = new ParallelOptions {MaxDegreeOfParallelism=jobs};
        ServicePointManager.DefaultConnectionLimit = Math.Max(ServicePointManager.DefaultConnectionLimit, jobs);
        var config = Config(buildKey);
        EncodingPair = config["encoding"];
        manifest = Metadata(config["install"]);
        Require(Hex(manifest,0,4)=="494e0110", "Unsupported install manifest");
        count = Number(manifest,6,4);
        int p=10, width=(count+7)/8;
        for (int i=0;i<Number(manifest,4,2);i++) {
            string tag=ReadName(manifest, ref p);
            p+=2;
            var mask=new byte[width];
            Buffer.BlockCopy(manifest,p,mask,0,width);
            masks[tag]=mask;
            p+=width;
        }
        first=p;
    }
    readonly string EncodingPair;
    public bool HasTag(string tag) { return masks.ContainsKey(tag); }

    static void Require(bool good,string message) {
        if (!good) throw new InvalidDataException(message);
    }
    static long UInt(byte[] b,int p,int n) {
        long value=0;
        for(int i=0;i<n;i++) value=value*256+b[p+i];
        return value;
    }
    static int Number(byte[] b,int p,int n) { return checked((int)UInt(b,p,n)); }
    static string Hex(byte[] b,int p,int n) {
        return BitConverter.ToString(b,p,n).Replace("-","").ToLowerInvariant();
    }
    static string ReadName(byte[] b,ref int p) {
        int end=Array.IndexOf(b,(byte)0,p);
        Require(end>=p,"Invalid manifest string");
        string result=Encoding.UTF8.GetString(b,p,end-p);
        p=end+1;
        return result;
    }
    static void Hash(byte[] b,int p,int n,string expected) {
        using (var md5=MD5.Create())
            Require(Hex(md5.ComputeHash(b,p,n),0,16)==expected,"Checksum mismatch for "+expected);
    }
    static byte[] Fetch(string kind,string key,long offset=-1,long length=0,long minimum=0) {
        Require(Regex.IsMatch(key,@"\A[a-f0-9]{32}(\.index)?\z"),"Invalid CDN key");
        var absent=new HashSet<string>();
        var reasons=new List<string>();
        for(int attempt=0;attempt<2;attempt++) {
            foreach(string host in Hosts) {
                if(absent.Contains(host)) continue;
                string url="https://"+host+"/tpr/hs/"+kind+"/"+key.Substring(0,2)+"/"+key.Substring(2,2)+"/"+key;
                var req=(HttpWebRequest)WebRequest.Create(url);
                req.Timeout=30000;
                req.ReadWriteTimeout=60000;
                if(offset>=0) req.AddRange(offset,offset+length-1);
                try {
                    using(var response=(HttpWebResponse)req.GetResponse()) {
                        if(offset>=0) {
                            string prefix="bytes "+offset+"-"+(offset+length-1)+"/";
                            string range=response.Headers["Content-Range"] ?? "";
                            long total;
                            Require((int)response.StatusCode==206 && range.StartsWith(prefix,StringComparison.Ordinal)
                                && long.TryParse(range.Substring(prefix.Length),out total) && total>=Math.Max(offset+length,minimum),
                                "Invalid range returned by "+host);
                        }
                        using(var stream=response.GetResponseStream())
                        using(var buffer=new MemoryStream()) {
                            stream.CopyTo(buffer);
                            if(offset>=0) Require(buffer.Length==length,"Truncated range from "+host);
                            return buffer.ToArray();
                        }
                    }
                } catch(WebException ex) {
                    using(var response=ex.Response as HttpWebResponse) {
                        if(response!=null && ((int)response.StatusCode==404 || (int)response.StatusCode==410)) absent.Add(host);
                        reasons.Add(host+": "+ex.Message);
                    }
                } catch(IOException ex) { reasons.Add(host+": "+ex.Message); }
            }
            if(absent.Contains(Hosts[0]) && absent.Contains(Hosts[1]))
                throw new Missing("Unavailable on the checked Blizzard CDNs: "+kind+"/"+key);
            if(attempt==0) Thread.Sleep(500);
        }
        throw new IOException("Availability undetermined for "+key+". "+String.Join("; ",reasons.Distinct()));
    }
    static Dictionary<string,string> Config(string key) {
        byte[] b=Fetch("config",key);
        Hash(b,0,b.Length,key);
        var result=new Dictionary<string,string>();
        foreach(string line in Encoding.UTF8.GetString(b).Split('\n')) {
            int pos=line.IndexOf(" = ",StringComparison.Ordinal);
            if(pos>=0) result[line.Substring(0,pos)]=line.Substring(pos+3).Trim();
        }
        return result;
    }
    static void Chunk(byte[] b,int p,int size,Stream output) {
        Require(size>=1,"Empty BLTE chunk");
        switch((char)b[p]) {
            case 'N': output.Write(b,p+1,size-1); break;
            case 'Z':
                Require(size>=7,"Truncated zlib chunk");
                using(var input=new MemoryStream(b,p+3,size-7,false))
                using(var inflate=new DeflateStream(input,CompressionMode.Decompress))
                    inflate.CopyTo(output);
                break;
            case 'F':
                var nested=new byte[size-1];
                Buffer.BlockCopy(b,p+1,nested,0,nested.Length);
                Decode(nested,null,output);
                break;
            default: throw new InvalidDataException("Unsupported BLTE mode: "+(char)b[p]);
        }
    }
    static void Decode(byte[] b,string encoded,Stream output) {
        Require(b.Length>=9 && Encoding.ASCII.GetString(b,0,4)=="BLTE","Invalid BLTE object");
        int header=Number(b,4,4);
        if(encoded!=null) Hash(b,0,header==0?b.Length:header,encoded);
        if(header==0) { Chunk(b,8,b.Length-8,output); return; }
        int chunks=Number(b,9,3), p=header;
        Require(header==12+24*chunks && header<=b.Length,"Invalid BLTE chunk table");
        for(int i=0;i<chunks;i++) {
            int row=12+i*24, size=Number(b,row,4);
            Hash(b,p,size,Hex(b,row+8,16));
            long before=output.Position;
            Chunk(b,p,size,output);
            Require(output.Position-before==UInt(b,row+4,4),"Decoded chunk size mismatch");
            p+=size;
        }
        Require(p==b.Length,"Invalid BLTE object length");
    }
    static byte[] Metadata(string pair) {
        string[] keys=pair.Split(new[]{' '},StringSplitOptions.RemoveEmptyEntries);
        using(var output=new MemoryStream()) {
            Decode(Fetch("data",keys[1]),keys[1],output);
            var b=output.ToArray();
            Hash(b,0,b.Length,keys[0]);
            return b;
        }
    }
    bool Tagged(string tag,int i) { return (masks[tag][i/8] & (128>>(i%8)))!=0; }
    public Entry[] SelectFiles(string[] languages) {
        int p=first;
        var entries=new Dictionary<string,Entry>(StringComparer.OrdinalIgnoreCase);
        for(int i=0;i<count;i++) {
            string name=ReadName(manifest,ref p).Replace('\\','/');
            int row=p;
            p+=20;
            if(!Tagged("Windows",i) || !Tagged("US",i) || !languages.Any(l=>Tagged(l,i))) continue;
            if(HasTag("Development") && Tagged("Development",i) && !Tagged("Production",i)) continue;
            foreach(string part in name.Split('/'))
                Require(part.Length>0 && part.IndexOfAny(Path.GetInvalidFileNameChars())<0
                    && !part.EndsWith(".") && !part.EndsWith(" ")
                    && !Regex.IsMatch(part,@"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)",RegexOptions.IgnoreCase),
                    "Invalid filename: "+name);
            var e=new Entry {Name=name,Hash=Hex(manifest,row,16),Size=UInt(manifest,row+16,4)};
            Entry prior;
            Require(!entries.TryGetValue(name,out prior) || (prior.Hash==e.Hash && prior.Size==e.Size),"Conflicting entry: "+name);
            entries[name]=e;
        }
        foreach(string name in languages.Select(l=>"Strings/"+l+"/GLOBAL.txt").Concat(new[]{"Hearthstone.exe","Data/Win/dbf.unity3d"}))
            Require(entries.ContainsKey(name),"Missing selected file in manifest: "+name);
        return entries.Values.ToArray();
    }
    void MapEncoding(Entry[] files) {
        byte[] b=Metadata(EncodingPair);
        Require(Hex(b,0,5)=="454e011010","Unsupported encoding table");
        var keys=new Dictionary<string,string>();
        int pageSize=Number(b,5,2)*1024, pages=Number(b,9,4);
        int start=checked(22+Number(b,18,4)+pages*32);
        for(int i=0;i<pages;i++) {
            int p=start+i*pageSize,end=p+pageSize;
            while(p+6<=end && b[p]!=0) {
                keys[Hex(b,p+6,16)]=Hex(b,p+22,16);
                p+=22+16*b[p];
            }
        }
        foreach(var file in files)
            Require(keys.TryGetValue(file.Hash,out file.Encoded),"No encoding key for "+file.Name);
    }
    public Dictionary<string,Route> Probe(Entry[] files,string[] configs) {
        MapEncoding(files);
        var wanted=files.GroupBy(e=>e.Encoded).ToDictionary(g=>g.Key,g=>g.First().Name);
        var archives=new HashSet<string>();
        int incomplete=0;
        foreach(var key in configs.Distinct()) {
            try { archives.UnionWith(Config(key)["archives"].Split(new[]{' '},StringSplitOptions.RemoveEmptyEntries)); }
            catch(Missing) { incomplete=1; }
        }
        var routes=new ConcurrentDictionary<string,Route>();
        Parallel.ForEach(archives,parallel,archive=>{
            byte[] b;
            try { b=Fetch("data",archive+".index"); }
            catch(Missing) { Interlocked.Exchange(ref incomplete,1); return; }
            int pages=(b.Length-28)/4120;
            Require(b.Length==28+pages*4120 && Hex(b,b.Length-17,5)=="0404041008","Unsupported archive index "+archive);
            var found=new Dictionary<string,Route>();
            for(int i=0;i<pages;i++) {
                int start=i*4096;
                for(int p=start;p<start+4080;p+=24) {
                    string ek=Hex(b,p,16);
                    if(ek=="00000000000000000000000000000000") break;
                    if(wanted.ContainsKey(ek))
                        found[ek]=new Route {Key=archive,Offset=UInt(b,p+20,4),Size=UInt(b,p+16,4)};
                }
            }
            if(found.Count==0) return;
            var last=found.Values.OrderByDescending(r=>r.Offset+r.Size).First();
            try {
                Require(Encoding.ASCII.GetString(Fetch("data",archive,last.Offset,4,last.Offset+last.Size))=="BLTE","Invalid archive header");
            } catch(Missing) { return; }
            foreach(var pair in found) routes.TryAdd(pair.Key,pair.Value);
        });
        var loose=wanted.Keys.Where(k=>!routes.ContainsKey(k)).ToArray();
        Console.WriteLine("Checking {0} loose objects after archive probes...",loose.Length);
        int done=0;
        Parallel.ForEach(loose,parallel,key=>{
            try { Require(Encoding.ASCII.GetString(Fetch("data",key,0,4))=="BLTE","Invalid object "+wanted[key]); }
            catch(Missing) {
                throw new IOException((incomplete==0?"Download unavailable: ":"Availability undetermined (missing archive metadata): ")+wanted[key]);
            }
            int n=Interlocked.Increment(ref done);
            if(n%250==0) Console.WriteLine("Checked {0}/{1}",n,loose.Length);
        });
        return new Dictionary<string,Route>(routes);
    }
    static bool Matches(string path,Entry e) {
        if(!File.Exists(path) || new FileInfo(path).Length!=e.Size) return false;
        using(var stream=File.OpenRead(path))
        using(var md5=MD5.Create()) return Hex(md5.ComputeHash(stream),0,16)==e.Hash;
    }
    static void NoLinks(string path) {
        for(string p=path;p!=null;p=Path.GetDirectoryName(p)) {
            try { Require((File.GetAttributes(p)&FileAttributes.ReparsePoint)==0,"Linked output path: "+p); }
            catch(FileNotFoundException) {}
            catch(DirectoryNotFoundException) {}
        }
    }
    public void Download(string root,string build,string reuse,Entry[] files,Dictionary<string,Route> routes) {
        root=Path.GetFullPath(root);
        NoLinks(root);
        Directory.CreateDirectory(root);
        string marker=Path.Combine(root,".solostone-download");
        NoLinks(marker);
        if(!File.Exists(marker)) {
            Require(!Directory.EnumerateFileSystemEntries(root).Any(),"Choose an empty output folder or resume the same build.");
            using(var f=new FileStream(marker,FileMode.CreateNew,FileAccess.Write,FileShare.None)) {
                var bytes=Encoding.ASCII.GetBytes(build);
                f.Write(bytes,0,bytes.Length);
            }
        }
        Require(File.ReadAllText(marker)==build,"Destination belongs to a different build.");
        long needed=0;
        foreach(var e in files) {
            string path=Path.Combine(root,e.Name);
            NoLinks(path);
            if(!File.Exists(path) || new FileInfo(path).Length!=e.Size) needed+=e.Size;
        }
        var drive=new DriveInfo(Path.GetPathRoot(root));
        Require(drive.AvailableFreeSpace>=needed,"Insufficient disk space in "+root);
        int done=0;
        Parallel.ForEach(files,parallel,e=>{
            string target=Path.Combine(root,e.Name);
            string temp=null;
            try {
                if(!Matches(target,e)) {
                    string dir=Path.GetDirectoryName(target);
                    Directory.CreateDirectory(dir);
                    temp=Path.Combine(dir,".hs-"+Guid.NewGuid().ToString("N")+".tmp");
                    string source=String.IsNullOrEmpty(reuse)?null:Path.Combine(reuse,e.Name);
                    if(source!=null && Matches(source,e)) File.Copy(source,temp);
                    else {
                        Route r;
                        byte[] blob=routes.TryGetValue(e.Encoded,out r)?Fetch("data",r.Key,r.Offset,r.Size):Fetch("data",e.Encoded);
                        using(var output=new FileStream(temp,FileMode.CreateNew,FileAccess.Write,FileShare.None))
                            Decode(blob,e.Encoded,output);
                    }
                    Require(Matches(temp,e),"Content verification failed");
                    if(File.Exists(target)) File.Replace(temp,target,null);
                    else File.Move(temp,target);
                }
                int n=Interlocked.Increment(ref done);
                if(n%250==0) Console.WriteLine("Verified {0}/{1}",n,files.Length);
            } catch(Exception ex) { throw new IOException(e.Name+": "+ex.Message+"; rerun to resume.",ex); }
            finally { if(temp!=null && File.Exists(temp)) File.Delete(temp); }
        });
    }
}
}
'@
}

function Get-CatalogResult([string]$Query) {
    try {
        $response = Invoke-RestMethod -Uri ("https://blizztrack.com/api/manifest/hsb/" + $Query) -UserAgent 'HS-CDN-Recover/1.0' -TimeoutSec 30
        if (-not $response.success) { throw 'Invalid catalog response.' }
        return $response.result
    } catch { throw "Availability undetermined. BlizzTrack catalog lookup failed: $_" }
}
function Get-UsRecord([string]$Query) {
    $record = (Get-CatalogResult $Query).data | Where-Object region -eq us | Select-Object -First 1
    if (-not $record) { throw 'No US desktop record in the version catalog.' }
    return $record
}
function Find-Build([string]$Requested) {
    if ($Requested -eq '37.0.0.254477') {
        return @{ build_config='58d0dca4d0a68f26f0d651bac5fe39e9'; cdn_config='95c271b1b526686cfbc88e825cb7e85a' }
    }
    $latest = Get-UsRecord 'versions'
    if ($latest.version_name -eq $Requested) { return $latest }
    $page = 1
    do {
        $history = Get-CatalogResult "seqn?file=versions&page=$page"
        foreach ($row in $history.results) {
            $candidate = Get-UsRecord ("versions?seqn=" + $row.seqn)
            if ($candidate.version_name -eq $Requested) { return $candidate }
        }
        if ($page % 5 -eq 0) { Write-Host "Searched $page history pages..." }
        $page++
    } while ($history.results.Count -gt 0 -and ($page-1)*$history.per_page -lt $history.total)
    throw "Exact version $Requested was not found in the US Windows catalog."
}
function Select-Languages($Client, [string[]]$Selection) {
    $names = [ordered]@{enUS='English'; deDE='German'; esES='Spanish (Spain)'; esMX='Spanish (Mexico)'; frFR='French'; itIT='Italian'; jaJP='Japanese'; koKR='Korean'; plPL='Polish'; ptBR='Portuguese (Brazil)'; ruRU='Russian'; thTH='Thai'; zhCN='Chinese (Simplified)'; zhTW='Chinese (Traditional)'}
    $offered = @($names.Keys | Where-Object { $Client.HasTag($_) })
    $interactive = -not $Selection
    if ($interactive) {
        Write-Host 'Choose client languages (English base files are always included):'
        for ($i=0; $i -lt $offered.Count; $i++) { Write-Host ("{0,2}. {1} ({2})" -f ($i+1),$names[$offered[$i]],$offered[$i]) }
    }
    do {
        if ($interactive) { $Selection = Read-Host 'Enter numbers or codes separated by commas, or all' }
        $tokens = (($Selection -join ',').Trim() -split '[,\s]+')
        if ($tokens.Count -eq 1 -and $tokens[0] -eq 'all') { return $offered }
        $chosen = @('enUS')
        $valid = $true
        foreach ($token in $tokens) {
            $code = $offered | Where-Object { $_ -eq $token } | Select-Object -First 1
            if ($token -match '^\d{1,2}$' -and [int]$token -ge 1 -and [int]$token -le $offered.Count) { $code = $offered[[int]$token-1] }
            if (-not $code) { $valid=$false; break }
            if ($chosen -notcontains $code) { $chosen += $code }
        }
        if ($valid) { return $chosen }
        $message = 'Choose one or more of ' + ($offered -join ', ') + ', or all.'
        if (-not $interactive) { throw $message }
        Write-Host $message
    } while ($true)
}

try {
    Write-Host "Reading Windows build $Version..."
    $build = Find-Build $Version
    $client = [HearthstoneRecovery.Client]::new($build.build_config,$Jobs)
    $selected = [string[]]@(Select-Languages $client $Languages)
    $files = $client.SelectFiles($selected)
    $total = ($files | Measure-Object -Property Size -Sum).Sum
    Write-Host ("{0} | {1} | {2:N0} files | {3:N2} GiB" -f $Version,($selected -join ', '),$files.Count,($total/1GB))
    if ($List) { foreach ($file in $files) { '{0,12} {1}' -f $file.Size,$file.Name }; return }
    $configs = @($build.cdn_config)
    if ($Version -ne '37.0.0.254477') {
        try { $configs += (Get-UsRecord 'versions').cdn_config }
        catch { Write-Warning "Current archive lookup skipped. $_" }
    }
    Write-Host "Checking Blizzard's CDN..."
    $routes = $client.Probe($files,[string[]]$configs)
    Write-Host 'Available. CDN routes cover the selected files.'
    if ($Check) { return }
    if (-not $OutputFolder) { $OutputFolder = Join-Path (Join-Path ([Environment]::GetFolderPath('UserProfile')) 'HearthstoneClients') $Version }
    $dest = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputFolder)
    if ($Reuse) { $Reuse = (Resolve-Path -LiteralPath $Reuse).ProviderPath }
    $client.Download($dest,$build.build_config,$Reuse,$files,$routes)
    Write-Host "Verified $($files.Count) files. Choose this folder in SoloStone Setup: $dest"
} catch {
    $cause = $_.Exception
    while ($cause -is [Management.Automation.MethodInvocationException] -or $cause -is [AggregateException]) {
        if (-not $cause.InnerException) { break }
        $cause = $cause.InnerException
    }
    [Console]::Error.WriteLine("Could not complete {0}: {1}",$Version,$cause.Message)
    exit 1
}
