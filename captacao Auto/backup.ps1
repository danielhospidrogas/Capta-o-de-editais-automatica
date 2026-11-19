$ErrorActionPreference = 'Stop'
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw 'Docker não foi encontrado.' }
$envFile = Join-Path $PSScriptRoot '.env'
if (-not (Test-Path -LiteralPath $envFile)) { throw 'Arquivo .env não encontrado. Inicie o sistema primeiro.' }
$values = @{}
foreach ($line in Get-Content -LiteralPath $envFile) {
    if ($line -match '^([A-Z0-9_]+)=(.*)$') { $values[$matches[1]] = $matches[2] }
}
$dbName = if ($values.POSTGRES_DB) { $values.POSTGRES_DB } else { 'captacao' }
$dbUser = if ($values.POSTGRES_USER) { $values.POSTGRES_USER } else { 'captacao' }
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$backupRoot = Join-Path $PSScriptRoot 'backups'
$stage = Join-Path $backupRoot "captacao_$stamp"
$pdfFolder = Join-Path $stage 'arquivos'
New-Item -ItemType Directory -Path $pdfFolder -Force | Out-Null
$dumpPath = Join-Path $stage 'banco.dump'

$proc = [System.Diagnostics.Process]::new()
$proc.StartInfo.FileName = 'docker'
$proc.StartInfo.UseShellExecute = $false
$proc.StartInfo.RedirectStandardOutput = $true
$proc.StartInfo.RedirectStandardError = $true
$proc.StartInfo.ArgumentList.Add('compose')
$proc.StartInfo.ArgumentList.Add('exec')
$proc.StartInfo.ArgumentList.Add('-T')
$proc.StartInfo.ArgumentList.Add('db')
$proc.StartInfo.ArgumentList.Add('pg_dump')
$proc.StartInfo.ArgumentList.Add('--format=c')
$proc.StartInfo.ArgumentList.Add('--username')
$proc.StartInfo.ArgumentList.Add($dbUser)
$proc.StartInfo.ArgumentList.Add('--dbname')
$proc.StartInfo.ArgumentList.Add($dbName)
if (-not $proc.Start()) { throw 'Não foi possível iniciar o backup do PostgreSQL.' }
$fileStream = [System.IO.File]::Create($dumpPath)
try { $proc.StandardOutput.BaseStream.CopyTo($fileStream) } finally { $fileStream.Dispose() }
$stderr = $proc.StandardError.ReadToEnd()
$proc.WaitForExit()
if ($proc.ExitCode -ne 0) { throw "O backup do PostgreSQL falhou: $stderr" }

docker compose cp 'web:/data/.' $pdfFolder
if ($LASTEXITCODE -ne 0) { throw 'Não foi possível copiar os PDFs armazenados.' }
$zipPath = "$stage.zip"
Compress-Archive -Path (Join-Path $stage '*') -DestinationPath $zipPath -CompressionLevel Optimal
Write-Host "Backup criado: $zipPath" -ForegroundColor Green
