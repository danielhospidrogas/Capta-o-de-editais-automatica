import os
from pathlib import Path


class Settings:
    database_url = os.getenv("DATABASE_URL", "sqlite:///./captacao.db")
    secret_key = os.getenv("SECRET_KEY", "local-development-key-change-me")
    bootstrap_admin_username = os.getenv("BOOTSTRAP_ADMIN_USERNAME", "admin")
    bootstrap_admin_password = os.getenv("BOOTSTRAP_ADMIN_PASSWORD", "")
    data_dir = Path(os.getenv("DATA_DIR", "./data"))
    pncp_api_url = os.getenv("PNCP_API_URL", "https://pncp.gov.br/api/consulta/v1/contratacoes/publicacao")
    compras_api_url = os.getenv("COMPRASGOV_API_URL", "https://dadosabertos.compras.gov.br/modulo-contratacoes/1_consultarContratacoes_PNCP_14133")
    compras_legacy_api_url = os.getenv("COMPRASGOV_LEGACY_API_URL", "https://dadosabertos.compras.gov.br/modulo-legado/1_consultarLicitacao")
    compras_api_token = os.getenv("COMPRASGOV_API_TOKEN", "")
    ai_provider = os.getenv("AI_PROVIDER", "ollama")
    ollama_base_url = os.getenv("OLLAMA_BASE_URL", "http://host.docker.internal:11434")
    ollama_model = os.getenv("OLLAMA_MODEL", "qwen2.5:7b")
    session_https_only = os.getenv("SESSION_HTTPS_ONLY", "false").lower() == "true"
    session_same_site = os.getenv("SESSION_SAME_SITE", "lax").lower()


settings = Settings()
