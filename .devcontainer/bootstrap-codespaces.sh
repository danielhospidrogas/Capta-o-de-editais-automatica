#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

if [[ -f .env ]]; then
  echo "Arquivo .env já existe; mantendo as configurações atuais."
  exit 0
fi

db_password="$(openssl rand -hex 24)"
session_secret="$(openssl rand -hex 32)"
admin_password="$(openssl rand -hex 12)"

cat > .env <<EOF
POSTGRES_DB=captacao
POSTGRES_USER=captacao
POSTGRES_PASSWORD=${db_password}
SECRET_KEY=${session_secret}
BOOTSTRAP_ADMIN_USERNAME=admin
BOOTSTRAP_ADMIN_PASSWORD=${admin_password}
WEB_PORT=8000
BIND_ADDRESS=0.0.0.0
SESSION_HTTPS_ONLY=false
AI_PROVIDER=ollama
OLLAMA_BASE_URL=http://ollama:11434
OLLAMA_MODEL=qwen2.5:7b
PNCP_API_URL=https://pncp.gov.br/api/consulta/v1/contratacoes/publicacao
COMPRASGOV_API_URL=https://dadosabertos.compras.gov.br/modulo-contratacoes/1_consultarContratacoes_PNCP_14133
COMPRASGOV_LEGACY_API_URL=https://dadosabertos.compras.gov.br/modulo-legado/1_consultarLicitacao
COMPRASGOV_API_TOKEN=
EOF
chmod 600 .env

echo "Acesso inicial do painel: usuário admin"
echo "Senha inicial do administrador: ${admin_password}"
echo "Guarde essa senha; o arquivo .env não deve ser enviado ao GitHub."
