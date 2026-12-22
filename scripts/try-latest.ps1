<#
.SYNOPSIS
  Starts the latest CI test build of OpenBikeFit for a branch, without installing it (issue #45).

.DESCRIPTION
  The "Windows installer (test build)" workflow publishes, next to the installer, the same files
  unpacked (artifact "openbikefit-windows-portable"), only after starting them once on the runner.
  This script finds the newest unexpired one for the branch (the current git branch by default),
  downloads it once into %LOCALAPPDATA%\OpenBikeFit-try\<run id> and starts the program.
  The copy uses the same data folder as the installed app (%LOCALAPPDATA%\org.openbikefit.desktop).

  Needs the GitHub CLI (gh), signed in. Run it through scripts\try-latest.cmd, which bypasses the
  execution policy for this one process only.
  Must run under Windows PowerShell 5.1: no ??, ?., ternaries or && ; saved as UTF-8 with BOM so
  the French messages print correctly. Never redirect a native command's stderr (2>&1): with
  $ErrorActionPreference = "Stop", PowerShell 5.1 turns gh's progress output into errors.

.EXAMPLE
  scripts\try-latest.cmd
  scripts\try-latest.cmd -Branch dev
  scripts\try-latest.cmd -Wait
#>
param(
    [string]$Branch = "",
    [switch]$Wait,
    [switch]$NoStart,
    [string]$Repo = "A-D-L/OpenBikeFit"
)
$ErrorActionPreference = "Stop"

$Workflow = "installer.yml"
$ArtifactName = "openbikefit-windows-portable"
$Root = Join-Path $env:LOCALAPPDATA "OpenBikeFit-try"
$DataDir = Join-Path $env:LOCALAPPDATA "org.openbikefit.desktop"
# Program name of the desktop shell (Cargo package name): used to see whether the app is open
# before downloading; the downloaded program's own name is checked again afterwards.
$ProgramName = "openbikefit-desktop"
$ShaLength = 7

function Find-Gh {
    $command = Get-Command gh -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($command) { return $command.Source }
    $installed = Join-Path $env:ProgramFiles "GitHub CLI\gh.exe"
    if (Test-Path $installed) { return $installed }
    throw "GitHub CLI (gh) introuvable : installez-le (winget install GitHub.cli) puis connectez-vous (gh auth login)."
}

function Invoke-GhJson([string[]]$Arguments, [string]$Failure) {
    $out = & $script:Gh @Arguments
    if ($LASTEXITCODE -ne 0) { throw $Failure }
    return (($out -join "`n") | ConvertFrom-Json)
}

function Get-DefaultBranch {
    $git = Get-Command git -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $git) { throw "git introuvable : précisez la branche avec -Branch <nom>." }
    $name = & $git.Source -C $PSScriptRoot rev-parse --abbrev-ref HEAD
    if ($LASTEXITCODE -ne 0 -or -not $name -or "$name".Trim() -eq "HEAD") {
        throw "Branche courante inconnue : précisez-la avec -Branch <nom>."
    }
    return "$name".Trim()
}

# Newest unexpired portable copy built for the branch (pure: takes the artifacts API's list).
function Select-LatestBuild($Artifacts, [string]$Name) {
    return $Artifacts |
        Where-Object { -not $_.expired -and $_.workflow_run.head_branch -eq $Name } |
        Sort-Object created_at -Descending |
        Select-Object -First 1
}

function Find-Build {
    $list = Invoke-GhJson @("api", "repos/$Repo/actions/artifacts?name=$ArtifactName&per_page=100") `
        "Impossible de lister les builds de $Repo : vérifiez la connexion avec « gh auth status »."
    return Select-LatestBuild $list.artifacts $Branch
}

# The newest run of the workflow for a commit, or $null.
function Find-Run([string]$Sha) {
    $runs = Invoke-GhJson @("run", "list", "--repo", $Repo, "--workflow", $Workflow, "--branch", $Branch,
        "--limit", "10", "--json", "databaseId,status,conclusion,headSha,url") `
        "Impossible de lister les builds de la branche $Branch : vérifiez « gh auth status »."
    return $runs | Where-Object { $_.headSha -eq $Sha } | Select-Object -First 1
}

function Format-Sha([string]$Sha) { return $Sha.Substring(0, $ShaLength) }

function Format-BuildTime($Value) {
    if ($Value -is [datetime]) { $time = $Value.ToLocalTime() }
    else { $time = [DateTimeOffset]::Parse([string]$Value, [Globalization.CultureInfo]::InvariantCulture).LocalDateTime }
    return $time.ToString("dd'/'MM HH:mm")
}

# The one program at the top of a portable copy, or $null.
function Get-AppExe([string]$Folder) {
    if (-not (Test-Path $Folder)) { return $null }
    $exes = @(Get-ChildItem $Folder -Filter *.exe -File)
    if ($exes.Count -ne 1) { return $null }
    return $exes[0]
}

function Assert-NotRunning([string]$Name) {
    if (Get-Process -Name $Name -ErrorAction SilentlyContinue) {
        throw "OpenBikeFit est déjà ouvert : fermez-le d'abord (les deux copies partagent le dossier de données)."
    }
}

function Save-Build($Build) {
    $runId = [string]$Build.workflow_run.id
    $folder = Join-Path $Root $runId
    if (Get-AppExe $folder) { return $folder }
    $part = "$folder.part"
    if (Test-Path $part) { Remove-Item -Recurse -Force $part }
    $size = [math]::Round($Build.size_in_bytes / 1MB)
    Write-Host "Téléchargement ($size Mo compressés)..."
    & $script:Gh run download $runId --repo $Repo --name $ArtifactName --dir $part
    if ($LASTEXITCODE -ne 0) { throw "Téléchargement échoué : relancez la commande." }
    if (-not (Get-AppExe $part)) { throw "Copie téléchargée incomplète (il faut un seul programme à la racine) : $part" }
    if (Test-Path $folder) { Remove-Item -Recurse -Force $folder }
    Rename-Item $part $folder
    return $folder
}

# Keep only the build in use; a locked file (an open copy) is only a warning.
function Remove-OldBuilds([string]$Keep) {
    foreach ($old in Get-ChildItem $Root -Directory | Where-Object { $_.Name -ne $Keep }) {
        try { Remove-Item -Recurse -Force $old.FullName -ErrorAction Stop }
        catch { Write-Warning "Ancienne copie non supprimée ($($old.FullName)) : $($_.Exception.Message)" }
    }
}

try {
    $script:Gh = Find-Gh
    if (-not $Branch) { $Branch = Get-DefaultBranch }
    if (-not $NoStart) { Assert-NotRunning $ProgramName }

    $notice = $null
    $build = Find-Build
    $head = (Invoke-GhJson @("api", "repos/$Repo/commits/$Branch") `
        "Branche « $Branch » introuvable sur GitHub (poussez-la, ou vérifiez « gh auth status »).").sha
    if (-not $build -or $build.workflow_run.head_sha -ne $head) {
        $short = Format-Sha $head
        $run = Find-Run $head
        if ($run -and $run.status -ne "completed" -and $Wait) {
            Write-Host "Attente du build du dernier commit ($short) : $($run.url)"
            # Not captured: gh draws its progress on the console.
            & $script:Gh run watch $run.databaseId --repo $Repo --exit-status --interval 30
            if ($LASTEXITCODE -ne 0) { throw "Le build du dernier commit ($short) a échoué : $($run.url)" }
            $build = Find-Build
        }
        elseif ($run -and $run.status -ne "completed") {
            $notice = "Un build du dernier commit ($short) est en cours : relancez avec -Wait pour l'attendre."
        }
        elseif ($run -and $run.conclusion -eq "cancelled") {
            $notice = "Le build du dernier commit ($short) a été annulé : $($run.url)"
        }
        elseif ($run -and $run.conclusion -ne "success") {
            $notice = "Le build du dernier commit ($short) a échoué : $($run.url)"
        }
        elseif ($run) {
            $notice = "Le build du dernier commit ($short) n'a pas de copie portable (expirée ?). Pour en lancer un : gh workflow run $Workflow --ref $Branch"
        }
        else {
            $notice = "Aucun build du dernier commit ($short). Pour en lancer un : gh workflow run $Workflow --ref $Branch"
        }
        if ($notice) {
            if ($build) { Write-Warning "$notice En attendant, lancement de $(Format-Sha $build.workflow_run.head_sha)." }
            else { throw $notice }
        }
    }
    if (-not $build) { throw "Aucune copie portable de la branche « $Branch » (les copies expirent après 14 jours)." }

    Write-Host ("Branche {0} : build {1} du {2} ({3} Mo)." -f $Branch, (Format-Sha $build.workflow_run.head_sha),
        (Format-BuildTime $build.created_at), [math]::Round($build.size_in_bytes / 1MB))
    $null = New-Item -ItemType Directory -Force $Root
    $folder = Save-Build $build
    Remove-OldBuilds (Split-Path $folder -Leaf)
    $exe = Get-AppExe $folder
    if ($NoStart) {
        Write-Host "Copie prête : $($exe.FullName)"
        exit 0
    }
    Assert-NotRunning $exe.BaseName
    Start-Process -FilePath $exe.FullName -WorkingDirectory $folder
    Write-Host "OpenBikeFit démarre (copie d'essai, rien n'est installé)."
    Write-Host "Données partagées avec l'application installée : $DataDir"
}
catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
