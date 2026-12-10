"""Configuração centralizada.

Todos os parâmetros vêm de variáveis de ambiente (ou de um arquivo `.env` na raiz).
Nenhuma credencial é mantida em código. Para migrar para o servidor corporativo basta
trocar as variáveis (ex.: DATABASE_URL para PostgreSQL, STORAGE_DIR para um volume).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """Carrega um .env simples (CHAVE=valor) sem sobrescrever variáveis já definidas."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _bool(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "sim", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    app_nome: str = "QA Local de Engenharia de Dados"
    app_versao: str = "1.0.0-local"
    ambiente: str = "local"
    database_url: str = ""
    storage_dir: Path = field(default_factory=lambda: BASE_DIR / "data" / "storage")
    max_upload_mb: int = 50
    max_zip_itens: int = 500
    max_zip_descompactado_mb: int = 300
    max_texto_extraido_kb: int = 512
    usuario_padrao: str = "usuario.local"
    # IA – desligada por padrão; nunca envia dados corporativos sem autorização explícita
    llm_provider: str = "none"
    llm_model: str = "claude-sonnet-4-5"
    llm_api_key_env: str = "ANTHROPIC_API_KEY"
    llm_autorizado_dados_corporativos: bool = False
    # Skill que orienta a interpretação documental quando a IA estiver habilitada
    skills_dir: Path = field(default_factory=lambda: BASE_DIR / "skills")
    skill_documental: str = "data-engineering-qa"
    # Documentação técnica com identidade própria
    docx_modelo: Path = field(default_factory=lambda: BASE_DIR / "app" / "docgen" / "modelos" / "modelo_base_local.docx")
    doc_equipe: str = "QA Local de Engenharia de Dados"
    # Conectores externos desligados; a análise usa exclusivamente artefatos locais
    mcp_oracle_habilitado: bool = False
    mcp_oracle_ambientes: tuple[str, ...] = ("DBPROD", "DBGER")
    # Importação assistida por pacote local (0.6.0)
    importacao_max_pacote_mb: int = 200
    importacao_dias_expiracao: int = 7

    @property
    def banco_tipo(self) -> str:
        return self.database_url.split(":", 1)[0].split("+", 1)[0]


@lru_cache
def get_settings() -> Settings:
    _load_dotenv(BASE_DIR / ".env")
    data_dir = BASE_DIR / "data"
    default_db = f"sqlite:///{(data_dir / 'qa_local.db').as_posix()}"
    return Settings(
        ambiente=os.getenv("APP_AMBIENTE", "local"),
        database_url=os.getenv("DATABASE_URL", default_db),
        storage_dir=Path(os.getenv("STORAGE_DIR", str(data_dir / "storage"))),
        max_upload_mb=int(os.getenv("MAX_UPLOAD_MB", "50")),
        max_zip_itens=int(os.getenv("MAX_ZIP_ITENS", "500")),
        max_zip_descompactado_mb=int(os.getenv("MAX_ZIP_DESCOMPACTADO_MB", "300")),
        max_texto_extraido_kb=int(os.getenv("MAX_TEXTO_EXTRAIDO_KB", "512")),
        usuario_padrao=os.getenv("USUARIO_PADRAO", "usuario.local"),
        llm_provider=os.getenv("LLM_PROVIDER", "none").lower(),
        llm_model=os.getenv("LLM_MODEL", "claude-sonnet-4-5"),
        llm_api_key_env=os.getenv("LLM_API_KEY_ENV", "ANTHROPIC_API_KEY"),
        llm_autorizado_dados_corporativos=_bool("LLM_AUTORIZADO_DADOS_CORPORATIVOS", False),
        mcp_oracle_habilitado=_bool("MCP_ORACLE_HABILITADO", False),
        skills_dir=Path(os.getenv("SKILLS_DIR", str(BASE_DIR / "skills"))),
        skill_documental=os.getenv("SKILL_DOCUMENTAL", "data-engineering-qa"),
        docx_modelo=Path(os.getenv("DOCX_MODELO", str(BASE_DIR / "app" / "docgen" / "modelos" / "modelo_base_local.docx"))),
        doc_equipe=os.getenv("DOC_EQUIPE", "QA Local de Engenharia de Dados"),
        importacao_max_pacote_mb=int(os.getenv("IMPORTACAO_MAX_PACOTE_MB", "200")),
        importacao_dias_expiracao=int(os.getenv("IMPORTACAO_DIAS_EXPIRACAO", "7")),
    )
