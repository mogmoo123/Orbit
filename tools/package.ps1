param([switch]$Desktop)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
Set-Location -LiteralPath $root
$stage = Join-Path $root 'release'
$guide = Join-Path $stage 'Orbit-Connect'
New-Item -ItemType Directory -Path $stage,$guide -Force | Out-Null
$zip = Join-Path $stage 'Orbit-Worker.zip'
$files = @('worker.py','installer\worker\Installer.cmd','installer\worker\Start-Worker.cmd','installer\worker\README.txt','installer\worker\setup_worker.py')
Add-Type -AssemblyName System.IO.Compression.FileSystem
$target = [System.IO.File]::Open($zip, [IO.FileMode]::Create)
try {
    $archive = New-Object System.IO.Compression.ZipArchive($target, [IO.Compression.ZipArchiveMode]::Create)
    try {
        foreach($relative in $files){
            $source = (Resolve-Path -LiteralPath $relative).Path
            $filename = [IO.Path]::GetFileName($source)
            [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive, $source, $filename) | Out-Null
        }
    } finally { $archive.Dispose() }
} finally { $target.Dispose() }
$archive=[IO.Compression.ZipFile]::OpenRead($zip)
try {
    if($archive.Entries.Count -ne $files.Length){ throw 'Unexpected worker archive contents' }
    $archive.Entries | Select-Object FullName,Length
} finally { $archive.Dispose() }
foreach($name in @('Connect.cmd','Connect.ps1','README.txt')){
    Copy-Item -LiteralPath (Join-Path 'installer\remote' $name) -Destination (Join-Path $guide $name)
}
Copy-Item -LiteralPath 'ORBIT_REMOTE.md' -Destination (Join-Path $guide 'ORBIT_REMOTE.md')
if($Desktop){
    $desktopDir = [Environment]::GetFolderPath('DesktopDirectory')
    $exe = (Resolve-Path -LiteralPath 'Orbit.exe').Path
    $shell = New-Object -ComObject WScript.Shell
    $linkPath=Join-Path $desktopDir 'Orbit.lnk'
    $link=$shell.CreateShortcut($linkPath)
    if ((Test-Path -LiteralPath $linkPath) -and ($link.TargetPath -ne $exe)){ throw 'Unrelated Orbit shortcut already present.' }
    $link.TargetPath=$exe
    $link.WorkingDirectory=$root
    $link.IconLocation=$exe+',0'
    $link.Description='Orbit - ORCA hub'
    $link.Save()
    $desktopGuide = Join-Path $desktopDir 'Orbit-Connect'
    New-Item -ItemType Directory -Path $desktopGuide -Force | Out-Null
    foreach($name in @('Connect.cmd','Connect.ps1','README.txt','ORBIT_REMOTE.md','Phone.html')){
        $src = Join-Path $guide $name
        if($name -eq 'Phone.html' -and !(Test-Path -LiteralPath $src)){ continue }
        $dest = Join-Path $desktopGuide $name
        Copy-Item -LiteralPath $src -Destination $dest
        if((Get-FileHash -LiteralPath $src).Hash -ne (Get-FileHash -LiteralPath $dest).Hash){ throw 'Guide verification failed' }
    }
    $desktopZip = Join-Path $desktopDir 'Orbit-Worker.zip'
    $android = Join-Path $stage 'Orbit-Android.apk'
    if(Test-Path -LiteralPath $android){
        $apk = Join-Path $desktopDir 'Orbit-Android.apk'
        Copy-Item -LiteralPath $android -Destination $apk
        if((Get-FileHash -LiteralPath $apk).Hash -ne (Get-FileHash -LiteralPath $android).Hash){ throw 'APK verification failed' }
        Get-Item -LiteralPath $apk | Select-Object FullName,Length
    }
    Copy-Item -LiteralPath $zip -Destination $desktopZip
    if((Get-FileHash -LiteralPath $zip).Hash -ne (Get-FileHash -LiteralPath $desktopZip).Hash){ throw 'ZIP verification failed' }
    if($shell.CreateShortcut($linkPath).TargetPath -ne $exe){ throw 'Shortcut verification failed' }
    Get-Item -LiteralPath $desktopZip,$desktopGuide,$linkPath | Select-Object FullName,Length
}
