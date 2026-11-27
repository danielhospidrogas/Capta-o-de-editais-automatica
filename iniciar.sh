#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"
if ! command -v docker >/dev/null 2>&1; then
  echo "Docker não foi encontrado. Instale Docker Engine e Docker Compose." >&2
  exit 1
fi
if ! docker info >/dev/null 2>&1; then
  echo "O Docker está instalado, mas não está em execução." >&2
  exit 1
fi

if [[ ! -f .env ]]; then
  umask 077
  db_password="$(openssl rand -hex 32)"
  secret_key="$(openssl rand -hex 48)"
  admin_password="$(openssl rand -hex 24)"
  cat > .env <<EOF
POSTGRES_DB=captacao
POSTGRES_USER=captacao
POSTGRES_PASSWORD=${db_password}
SECRET_KEY=${secret_key}
BOOTSTRAP_ADMIN_USERNAME=admin
BOOTSTRAP_ADMIN_PASSWORD=${admin_password}
WEB_PORT=8000
BIND_ADDRESS=0.0.0.0
SESSION_HTTPS_ONLY=false
AI_PROVIDER=ollama
OLLAMA_BASE_URL=http://host.docker.internal:11434
OLLAMA_MODEL=qwen2.5:7b
PNCP_API_URL=https://pncp.gov.br/api/consulta/v1/contratacoes/publicacao
COMPRASGOV_API_URL=https://dadosabertos.compras.gov.br/modulo-contratacoes/1_consultarContratacoes_PNCP_14133
COMPRASGOV_API_TOKEN=
EOF
  echo "Arquivo .env criado com segredos aleatórios."
  echo "Usuário inicial: admin"
  echo "Senha inicial: ${admin_password}"
  echo "Guarde a senha em local seguro e altere-a após o primeiro acesso."
fi

docker compose up --build -d
echo "Sistema iniciado. Abra http://localhost:8000 ou o endereço interno do servidor."
