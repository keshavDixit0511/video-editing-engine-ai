param([switch]$TestBuild)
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
$files = @(
  'Open Studio.cmd', 'engine.cmd', 'Edit Short.cmd', 'Editing Guide.cmd',
  'Auto Mix Guide.html', 'README.md', 'ENGINE_REVIEW.md',
  'package.json', 'package-lock.json', 'requirements.txt', 'reel.html',
  'art_direction.py', 'decisions.py', 'director_fx.py', 'editing_guide.py',
  'engine.py', 'local_analysis.py', 'quality.py', 'reference_library.py',
  'reference_style.py', 'short_edit.py', 'short_sound.py', 'short_timeline.py',
  'short_type.py', 'short_visuals.py', 'studio.py', 'studio_pipeline.py', 'vision_setup.py',
  'test_art_direction.py', 'test_reference_library.py', 'test_short.py', 'test_studio.py',
  'samples/cutaways/reel-film.png', 'Auto Mix Screenshots/01-Choose-videos.png',
  'Auto Mix Screenshots/02-Build-plan.png', 'Auto Mix Screenshots/03-Selected-references.png',
  'Auto Mix Screenshots/04-Why-these.png', 'Auto Mix Screenshots/05-Review-edit.png',
  'Auto Mix Screenshots/06-Preview-export.png', 'Auto Mix Screenshots/07-Insert.png',
  'Auto Mix Screenshots/08-Framing.png'
)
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
  $exe = 'installer\ReelsStudioSetup.exe'
  $options += @('/target:winexe','/main:Setup','installer\Setup.cs')
}
Push-Location -LiteralPath $root
try {
  & $compiler "/out:$exe" @options 'installer\Install.cs'
  if ($LASTEXITCODE -ne 0) { throw 'Setup compilation failed.' }
  $digest = Get-FileHash -Algorithm SHA256 -LiteralPath $exe
  if (!$TestBuild) {
    $checksum = Join-Path $root "$exe.sha256"
    [IO.File]::WriteAllText($checksum, $digest.Hash.ToLowerInvariant() + '  ReelsStudioSetup.exe' + [Environment]::NewLine, [Text.Encoding]::ASCII)
  }
  $digest | Format-List Path, Hash
} finally { Pop-Location }
