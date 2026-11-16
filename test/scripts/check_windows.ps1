$ErrorActionPreference = 'Stop'
$testRoot = Split-Path -Parent $PSScriptRoot
$appRoot = [System.IO.Path]::GetFullPath((Join-Path $testRoot '../app'))
$artifactRoot = Join-Path $testRoot 'artifacts'
$packageRoot = Join-Path $artifactRoot '.verification-artifacts'
$verificationPython = Join-Path $appRoot '.venv-verifica/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $verificationPython)) { throw 'Installare app/.venv-verifica con .[dev], setuptools e wheel.' }
New-Item -ItemType Directory -Path $packageRoot -Force | Out-Null
Push-Location $appRoot
try {
    function Invoke-Check {
        $previousErrorActionPreference = $ErrorActionPreference
        try {
            $ErrorActionPreference = 'Continue'
            & $verificationPython -B @args
            $checkExitCode = $LASTEXITCODE
        } finally { $ErrorActionPreference = $previousErrorActionPreference }
        if ($checkExitCode -ne 0) { throw "Verifica fallita: $args" }
    }
    $runDirectory = Join-Path $artifactRoot ('windows-' + [guid]::NewGuid().ToString('N').Substring(0, 12))
    Invoke-Check -m pytest -q -rs -o "cache_dir=$artifactRoot/cache/windows" "--basetemp=$runDirectory" (Join-Path $testRoot 'tests')
    Invoke-Check -m ruff check --no-cache --config (Join-Path $appRoot 'pyproject.toml') src (Join-Path $testRoot 'tests') (Join-Path $testRoot 'scripts')
    Invoke-Check -m bandit -r src/fad_downloader -q
    Invoke-Check -m pip check
    Invoke-Check -m build --no-isolation --outdir $packageRoot
    $projectOwner = (Get-Acl -LiteralPath 'pyproject.toml').Owner
    foreach ($packageFile in @('fad_downloader-0.3.0-py3-none-any.whl', 'fad_downloader-0.3.0.tar.gz')) {
        & icacls (Join-Path $packageRoot $packageFile) /grant "${projectOwner}:(R)"
        if ($LASTEXITCODE -ne 0) { throw 'Pacchetto non leggibile dal proprietario del progetto.' }
    }
    $installed = Join-Path $artifactRoot '.verification-installed'
    Invoke-Check -m pip install --no-index --no-deps --upgrade --target $installed (Join-Path $packageRoot 'fad_downloader-0.3.0-py3-none-any.whl')
    $previousPythonPath = $env:PYTHONPATH
    try {
        $env:PYTHONPATH = $installed
        Invoke-Check (Join-Path $PSScriptRoot 'smoke_release.py')
    } finally { $env:PYTHONPATH = $previousPythonPath }
} finally { Pop-Location }
