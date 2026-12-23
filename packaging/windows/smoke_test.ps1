# Installs the built installer for the current user, uses the app, updates it and removes it.
# Meant for CI: it would replace a real installation.
param([string]$Screenshot = "")
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..\..")
$setup = (Get-Item dist\Gearshift-*-Windows-x64-Setup.exe).FullName
$app = "$env:LOCALAPPDATA\Programs\Gearshift"
$state = "$env:LOCALAPPDATA\Gearshift\service.json"
$run = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
$log = "$env:LOCALAPPDATA\Gearshift\gearshiftd.log"

function Check($what, $ok) {
    if (-not $ok) {
        if (Test-Path $log) { Get-Content $log | Write-Host }
        throw "FAILED: $what"
    }
    Write-Host "ok: $what"
}
function WaitFor($what, [scriptblock]$test) {
    for ($i = 0; $i -lt 60 -and -not (& $test); $i++) { Start-Sleep -Milliseconds 500 }
    Check $what (& $test)
}
function Install {
    $p = Start-Process $setup "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /TASKS=autostart" -Wait -PassThru
    Check "installer finished" ($p.ExitCode -eq 0)
}
function Ask($cmd) {
    $info = Get-Content $state | ConvertFrom-Json
    $c = [Net.Sockets.TcpClient]::new("127.0.0.1", $info.port)
    $s = [IO.StreamWriter]::new($c.GetStream()); $r = [IO.StreamReader]::new($c.GetStream())
    $s.Write("$($info.token)`n{`"cmd`": `"$cmd`"}`n"); $s.Flush()
    $line = $r.ReadLine(); $c.Close()
    $line | ConvertFrom-Json
}

Install
Check "app installed" (Test-Path "$app\Gearshift.exe")
Check "starts at sign-in" ((Get-ItemProperty $run).Gearshift -like "*Gearshift.exe*--hidden")
$probe = & "$app\gearshiftd.exe" --probe 2>&1 | Out-String
Write-Host $probe
Check "probe runs in a console" ($probe -match "No supported devices answered")

Start-Process "$app\Gearshift.exe"
WaitFor "service is up" { Test-Path $state }
$st = Ask "status"
Write-Host ($st | ConvertTo-Json -Depth 5)
Check "button remapping works" ($st.remap -eq $true)
Check "no errors" ($st.errors.Count -eq 0)
WaitFor "app detection" { (Ask "status").app_detection -eq "windows" }
Check "recording can use the keyboard hook" ((Ask "record_start").ok -eq $true)
Ask "record_stop" | Out-Null
WaitFor "window is open" { (Get-Process Gearshift).MainWindowTitle -contains "Gearshift" }
if ($Screenshot) {
    Start-Sleep 3
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    $b = [Windows.Forms.Screen]::PrimaryScreen.Bounds
    $bmp = [Drawing.Bitmap]::new($b.Width, $b.Height)
    [Drawing.Graphics]::FromImage($bmp).CopyFromScreen($b.Location, [Drawing.Point]::Empty, $b.Size)
    $bmp.Save($Screenshot)
}

Install          # an update while it runs
Check "the update closed the running app" (-not (Get-Process Gearshift -ErrorAction SilentlyContinue))
Check "the service cleaned up" (-not (Test-Path $state))

Start-Process "$app\Gearshift.exe" "--hidden"
WaitFor "service is up again" { Test-Path $state }
# the service must notice when the window dies, and stop too
$gui = Get-CimInstance Win32_Process -Filter "Name='Gearshift.exe'" | Where-Object { $_.CommandLine -notmatch "--service" }
Stop-Process -Id $gui.ProcessId -Force
WaitFor "the service stops with a crashed window" { -not (Get-Process Gearshift -ErrorAction SilentlyContinue) }

Start-Process "$app\Gearshift.exe"
WaitFor "service is up a third time" { Test-Path $state }
$p = Start-Process "$app\unins000.exe" "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART" -Wait -PassThru
WaitFor "uninstalled" { -not (Test-Path "$app\Gearshift.exe") }
Check "no sign-in entry left" (-not (Get-ItemProperty $run).Gearshift)
Get-ChildItem $app -Recurse -ErrorAction SilentlyContinue | Write-Host
Get-Content $log | Write-Host
