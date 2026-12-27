param([switch]$TestBuild, [switch]$Sign, [string]$TimestampServer)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$build = Join-Path $root '.work\windows-setup'
New-Item -ItemType Directory -Force -Path $build | Out-Null
Add-Type -AssemblyName System.IO.Compression.FileSystem
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.Drawing
$compiler = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (!(Test-Path -LiteralPath $compiler)) { throw 'Install .NET Framework 4.8 to build the setup program.' }

# Keep a positive file list. Never ship the developer's projects or caches.
$files = Get-Content -LiteralPath (Join-Path $root 'studio-files.txt')
foreach ($name in $files) {
  if ($name -notmatch '^(?:[a-zA-Z][a-zA-Z_0-9]*\.py|(?:Open Studio|engine|Edit Short|Editing Guide)\.cmd|Auto Mix Guide\.html|reel\.html|(?:README|ENGINE_REVIEW)\.md|(?:package|package-lock)\.json|(?:studio-files|requirements)\.txt|(?:Auto Mix Screenshots|samples/cutaways)/[a-zA-Z0-9_-]+\.png)$') {
    throw "Unexpected application file $name"
  }
}
$updater = Get-Content -LiteralPath (Join-Path $root 'studio_update.py') -Raw
if ($Sign) {
  if ($TestBuild) { throw 'Test installers cannot be signed.' }
  if ($updater -cnotmatch '(?m)^PUBLISHER = "([A-F0-9]{64})"\r?$') { throw 'Set PUBLISHER to the verified code-signing certificate SHA256 fingerprint.' }
  $pin = $Matches[1]
  if ($updater -cnotmatch '(?m)^RELEASE = [1-9][0-9]*\r?$') { throw 'Set a positive release number.' }
  if ($TimestampServer -notmatch '^http://[^/ ]+') { throw 'Supply the Authenticode timestamp URL from your certificate provider.' }
  $cert = Get-ChildItem Cert:\CurrentUser\My,Cert:\LocalMachine\My -CodeSigningCert |
    Where-Object { $_.HasPrivateKey -and $_.GetCertHashString('SHA256') -eq $pin } | Select-Object -First 1
  if (!$cert -or !$cert.Verify()) { throw 'A trusted matching code-signing certificate with a private key is required.' }
} elseif (!$TestBuild -and $updater -cnotmatch '(?m)^PUBLISHER = ""\r?$') {
  throw 'Publisher configured. Use -Sign for a production build.'
}
$iconPath = Join-Path $build 'Studio.ico'
$bitmap = New-Object System.Drawing.Bitmap 64,64
$g = [Drawing.Graphics]::FromImage($bitmap)
$g.SmoothingMode = 'AntiAlias'
$g.Clear([Drawing.ColorTranslator]::FromHtml('#12161c'))
$brush = [Drawing.SolidBrush]::new([Drawing.ColorTranslator]::FromHtml('#9de4cb'))
$points = [Drawing.Point[]]@([Drawing.Point]::new(24,15), [Drawing.Point]::new(53,32), [Drawing.Point]::new(24,49))
$g.FillPolygon($brush, $points)
$g.FillRectangle($brush,12,15,6,34)
$ico = [Drawing.Icon]::FromHandle($bitmap.GetHicon())
$out = [IO.File]::Create($iconPath)
try { $ico.Save($out) } finally { $out.Dispose(); $ico.Dispose(); $g.Dispose(); $brush.Dispose(); $bitmap.Dispose() }

$payload = Join-Path $build 'Studio.zip'
$stream = [IO.File]::Create($payload)
$zip = [IO.Compression.ZipArchive]::new($stream, [IO.Compression.ZipArchiveMode]::Create)
try {
  foreach ($name in $files) {
    $source = Join-Path $root $name
    [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, $source, $name) | Out-Null
  }
  [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, $iconPath, 'Studio.ico') | Out-Null
} finally { $zip.Dispose(); $stream.Dispose() }

$options = @('/nologo','/optimize+','/platform:x64','/reference:System.IO.Compression.dll',
    '/reference:System.Windows.Forms.dll','/reference:System.Drawing.dll',
    '/resource:.work\windows-setup\Studio.zip,Studio.zip','/win32icon:.work\windows-setup\Studio.ico')
if ($TestBuild) {
  $exe = '.work\windows-setup\Verify.exe'
  $options += @('/target:exe','/main:Verify','installer\Verify.cs')
} else {
  $exe = if ($Sign) { '.work\windows-setup\ReelsStudioSetup.exe' } else { 'installer\ReelsStudioSetup.exe' }
  $options += @('/target:winexe','/main:Setup','installer\Setup.cs')
}
Push-Location -LiteralPath $root
try {
  & $compiler "/out:$exe" @options 'installer\Install.cs'
  if ($LASTEXITCODE -ne 0) { throw 'Setup compilation failed.' }
  if ($Sign) {
    $python = Join-Path $root '.venv\Scripts\python.exe'
    $proof = Join-Path $build 'ReelsStudioUpdate.ps1'
    $manifest = @'
from studio_update import *
import zipfile
with zipfile.ZipFile(".work/windows-setup/Studio.zip") as archive:
    names = inventory(archive.read(MANIFEST))
    files = {n: archive.read(n) for n in names}
    assert set(archive.namelist()) == set(names) | {"Studio.ico"}
    assert all(files[n] == (ROOT/n).read_bytes() for n in names)
    print(release_digest({n:app_bytes(ROOT/n) for n in names}))
'@ | & $python -
    if ($LASTEXITCODE -or $manifest -cnotmatch '^[a-f0-9]{64}$') { throw 'Release manifest failed.' }
    [IO.File]::WriteAllText($proof, "# Reels Studio SHA256 $manifest" + [Environment]::NewLine, [Text.Encoding]::ASCII)
    foreach ($file in @($proof, (Join-Path $root $exe))) {
      $signed = Set-AuthenticodeSignature -LiteralPath $file -Certificate $cert -HashAlgorithm SHA256 -TimestampServer $TimestampServer
      if ($signed.Status -ne 'Valid') { throw "Signing failed for $file. $($signed.StatusMessage)" }
    }
    & $python -c "from studio_update import *; d=ROOT/'.work/windows-setup'; check_authenticode(d/'ReelsStudioSetup.exe'); verify_release((d/'ReelsStudioUpdate.ps1').read_bytes(), {n:app_bytes(ROOT/n) for n in inventory(app_bytes(ROOT/MANIFEST))})"
    if ($LASTEXITCODE) { throw 'Publisher, timestamp or release verification failed.' }
    Copy-Item -LiteralPath $proof -Destination 'installer\ReelsStudioUpdate.ps1' -Force
    Copy-Item -LiteralPath $exe -Destination 'installer\ReelsStudioSetup.exe' -Force
    $exe = 'installer\ReelsStudioSetup.exe'
  }
  $digest = Get-FileHash -Algorithm SHA256 -LiteralPath $exe
  if (!$TestBuild) {
    $checksum = Join-Path $root "$exe.sha256"
    [IO.File]::WriteAllText($checksum, $digest.Hash.ToLowerInvariant() + '  ReelsStudioSetup.exe' + [Environment]::NewLine, [Text.Encoding]::ASCII)
  }
  $digest | Format-List Path, Hash
} finally { Pop-Location }
