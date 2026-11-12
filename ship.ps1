<#
Builds hikes, adds their swim spots and puts them live, in one command. Run it from anywhere:

    .\ship.ps1 twins galehead
    .\ship.ps1 twins -Unzip                 # first unzips the newest mountain-app zip in Downloads
    .\ship.ps1 -Unzip                       # just the unzip and push, for code changes with no new hike
    .\ship.ps1 twins -Message "Add the Twins"
    .\ship.ps1 twins -NoPlaces             # skips downloading places to eat: faster, for hikes whose area has hand-picked places

It pushes only when every hike built and every test passes, so a broken route or page never goes live.
#>
[CmdletBinding(PositionalBinding = $false)]   # every hike name goes to $Hikes, never to -Message
param(
    [Parameter(ValueFromRemainingArguments = $true)] [string[]] $Hikes = @(),
    [switch] $Unzip,
    [switch] $NoPlaces,
    [string] $Message = ""
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$python = Join-Path $root "backend\.venv\Scripts\python.exe"

if ($Unzip) {
    $zip = Get-ChildItem (Join-Path $HOME "Downloads\mountain-app*.zip") -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime | Select-Object -Last 1
    if (-not $zip) { Write-Host "No mountain-app zip found in Downloads." -ForegroundColor Red; exit 1 }
    Write-Host "Unzipping $($zip.Name) from $($zip.LastWriteTime)"
    Expand-Archive -Path $zip.FullName -DestinationPath (Split-Path $root) -Force
}

Push-Location (Join-Path $root "backend")
try {
    if ($Hikes.Count -gt 0) {
        $buildArgs = @("-m", "importer", "build") + $Hikes + $(if ($NoPlaces) { @("--no-places") } else { @() })
        & $python @buildArgs
        if ($LASTEXITCODE -ne 0) {
            Write-Host "`nNot every hike built, so nothing was pushed. Send the output above to get it fixed." -ForegroundColor Red
            exit 1
        }
        & $python -m importer.swims @Hikes
        if ($LASTEXITCODE -ne 0) {
            Write-Host "Some swim spots were skipped (the map servers may be busy); the hikes still go live." -ForegroundColor Yellow
        }
    }
    & $python -m unittest discover -s tests -q
    if ($LASTEXITCODE -ne 0) {
        Write-Host "`nA test failed, so nothing was pushed. Send the output above to get it fixed." -ForegroundColor Red
        exit 1
    }
} finally {
    Pop-Location
}

Push-Location $root
try {
    git add -A
    if (-not (git status --porcelain)) { Write-Host "Nothing changed, so there's nothing to push."; exit 0 }
    if (-not $Message) { $Message = if ($Hikes.Count -gt 0) { "Add $($Hikes -join ', ')" } else { "Update the site" } }
    git commit -q -m $Message
    git push
    if ($LASTEXITCODE -eq 0) {
        Write-Host "`nPushed. Render puts it live in a few minutes; press Ctrl+F5 on the site to see it." -ForegroundColor Green
    }
} finally {
    Pop-Location
}
