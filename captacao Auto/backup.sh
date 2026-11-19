#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"
if [[ ! -f .env ]]; then
  echo "Arquivo .env não encontrado. Inicie o sistema primeiro." >&2
  exit 1
fi
set -a
source .env
set +a

stamp="$(date +%Y%m%d_%H%M%S)"
backup_root="${PWD}/backups"
stage="${backup_root}/captacao_${stamp}"
mkdir -p "${stage}/arquivos"

docker compose exec -T db pg_dump --format=c --username "${POSTGRES_USER:-captacao}" --dbname "${POSTGRES_DB:-captacao}" > "${stage}/banco.dump"
docker compose cp web:/data/. "${stage}/arquivos"
tar -czf "${stage}.tar.gz" -C "${backup_root}" "captacao_${stamp}"
echo "Backup criado: ${stage}.tar.gz"
