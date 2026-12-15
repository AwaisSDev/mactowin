# Starts a Windows GUI app and passes only if it opens a window; saves a screenshot.
param([Parameter(Mandatory)][string]$Exe, [string]$Screenshot = "screenshot.png", [int]$TimeoutSeconds = 180)

$file = Get-Item $Exe
$p = Start-Process -FilePath $file.FullName -WorkingDirectory $file.DirectoryName -PassThru
$ok = $false
$waited = 0
while ($waited -lt $TimeoutSeconds) {   # the first launch may install the Windows App Runtime
    Start-Sleep -Seconds 3
    $waited += 3
    if ($p.HasExited) { break }
    $p.Refresh()
    if ($p.MainWindowHandle -ne 0) { $ok = $true; break }
}
if (-not $ok) {
    if ($p.HasExited) { Write-Host "$($file.Name) exited with code $($p.ExitCode)" }
    else { Write-Host "$($file.Name) is running but opened no window after $waited s"; Stop-Process -Id $p.Id -Force }
    Get-Process | Where-Object { $_.MainWindowTitle } | Format-Table ProcessName, MainWindowTitle
    exit 1
}
Write-Host "$($file.Name): window '$($p.MainWindowTitle)' open after $waited s"
Start-Sleep -Seconds 5
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size)
$bmp.Save((Join-Path (Get-Location) $Screenshot))
Stop-Process -Id $p.Id -Force
exit 0
