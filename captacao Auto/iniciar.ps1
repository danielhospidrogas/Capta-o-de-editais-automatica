param([switch]$SemBuild)
$ErrorActionPreference = 'Stop'

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw 'Docker não foi encontrado. Instale e inicie o Docker Desktop ou Docker Engine.'
}
docker info *> $null
if ($LASTEXITCODE -ne 0) { throw 'O Docker está instalado, mas não está em execução.' }

$envFile = Join-Path $PSScriptRoot '.env'
if (-not (Test-Path -LiteralPath $envFile)) {
    function New-SafeSecret([int]$Bytes = 32) {
        $buffer = New-Object byte[] $Bytes
        $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        $rng.GetBytes($buffer)
        $rng.Dispose()
        return [Convert]::ToBase64String($buffer).TrimEnd('=').Replace('+','-').Replace('/','_')
    }
    $dbPassword = New-SafeSecret 32
    $sessionSecret = New-SafeSecret 48
    $adminPassword = New-SafeSecret 24
    $lines = @(
        'POSTGRES_DB=captacao',
        'POSTGRES_USER=captacao',
        "POSTGRES_PASSWORD=$dbPassword",
        "SECRET_KEY=$sessionSecret",
        'BOOTSTRAP_ADMIN_USERNAME=admin',
        "BOOTSTRAP_ADMIN_PASSWORD=$adminPassword",
        'WEB_PORT=8000',
        'BIND_ADDRESS=0.0.0.0',
        'SESSION_HTTPS_ONLY=false',
        'AI_PROVIDER=ollama',
        'OLLAMA_BASE_URL=http://host.docker.internal:11434',
        'OLLAMA_MODEL=qwen2.5:7b',
        'PNCP_API_URL=https://pncp.gov.br/api/consulta/v1/contratacoes/publicacao',
        'COMPRASGOV_API_URL=https://dadosabertos.compras.gov.br/modulo-contratacoes/1_consultarContratacoes_PNCP_14133',
        'COMPRASGOV_API_TOKEN='
    )
    [System.IO.File]::WriteAllLines($envFile, $lines, [System.Text.UTF8Encoding]::new($false))
    Write-Host 'Arquivo .env criado com segredos aleatórios.' -ForegroundColor Green
    Write-Host "Usuário inicial: admin`nSenha inicial: $adminPassword" -ForegroundColor Yellow
    Write-Host 'Guarde a senha em local seguro. Depois do primeiro acesso, altere-a na tela Usuários.'
}

if ($SemBuild) { docker compose up -d }
else { docker compose up --build -d }
if ($LASTEXITCODE -ne 0) { throw 'Falha ao iniciar os serviços do sistema.' }
Write-Host 'Sistema iniciado. Acesse http://localhost:8000 ou o endereço interno deste servidor.' -ForegroundColor Green
