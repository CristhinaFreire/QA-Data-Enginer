"""Versão portátil do QA Local (MVP 1.2): caminhos, portas e ambiente de execução local.

Todos os caminhos são calculados a partir da pasta onde o pacote foi extraído. Nada aqui depende de servidor, IIS,
Active Directory, VPN ou credenciais: as integrações ficam em modo SIMULADO e a IA, DESABILITADA.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CONFIG = RAIZ / "config"
DADOS = RAIZ / "data"
EXECUCAO = RAIZ / "execucao"
LOGS = RAIZ / "logs"
BANCO = DADOS / "qa_local.db"
ARQ_SEGREDO = CONFIG / "segredo_local.txt"           # gerado na instalação; nunca faz parte do pacote
ARQ_SENHA = CONFIG / "senha_local.json"              # gerado na instalação; guarda só o resumo da senha
ARQ_DIRETORIO = CONFIG / "diretorio_local.json"      # contas FICTÍCIAS (domínio exemplo.test)
ARQ_PERFIS = CONFIG / "perfis_locais.json"
ARQ_CONTROLE = EXECUCAO / "controle.json"
PREFIXO = "/qa-carga"
DOMINIO = "EXEMPLO"
PORTA_PADRAO = 8765
ESQUEMA_ESPERADO = 64
ITERACOES = 310_000


def portas(porta: int | None = None) -> tuple[int, int]:
    """(porta do navegador, porta interna do backend)."""
    p = int(porta or os.environ.get("QA_PORTATIL_PORTA") or PORTA_PADRAO)
    return p, p + 1


def ambiente() -> dict[str, str]:
    """Variáveis de ambiente da execução local. Prevalecem sobre qualquer valor herdado da máquina."""
    return {
        "PYTHONUTF8": "1",
        "APP_AMBIENTE": "local",
        "DATABASE_URL": "sqlite:///" + BANCO.as_posix(),
        "STORAGE_DIR": str(DADOS / "storage"),
        "AUDITORIA_DIR": str(DADOS / "auditoria"),
        "INTEGRACOES_DIR": str(DADOS / "integracoes"),
        "GOVERNANCA_MODO": "avaliacao",
        "JIRA_MODO": "simulado", "SHAREPOINT_MODO": "simulado",
        "JIRA_REGRA_IMPORTACAO": "ampliada", "JIRA_CONTEXTO_DEMANDAS": "simulado",
        "IA_MODO": "desabilitado", "LLM_PROVIDER": "none", "LLM_AUTORIZADO_DADOS_CORPORATIVOS": "false",
        "MCP_ORACLE_HABILITADO": "false",
        "ACESSO_MODO": "desligado", "ACESSO_AUTORIZACAO": "local", "ACESSO_CONCESSAO_EXCEPCIONAL": "desabilitada",
        "ACESSO_PERFIS_ARQUIVO": str(ARQ_PERFIS), "ACESSO_SEGREDO_ARQUIVO": str(ARQ_SEGREDO),
        "ACESSO_DIRETORIO": "simulado", "ACESSO_DIRETORIO_ARQUIVO": str(ARQ_DIRETORIO), "ACESSO_DOMINIO": DOMINIO,
        "ACESSO_GRUPOS_TTL_S": "30", "ACESSO_DIRETORIO_TTL_S": "60", "ACESSO_MEMBROS_TTL_S": "60",
    }


# Variáveis que NUNCA podem vir da máquina para a execução local (credenciais e ligações com sistemas reais).
REMOVER = ("JIRA_API_TOKEN", "JIRA_CLIENT_SECRET", "JIRA_OAUTH_ACCESS_TOKEN", "SHAREPOINT_CLIENT_SECRET", "ANTHROPIC_API_KEY",
           "JIRA_ESCOPO_PROJETOS_IDS", "JIRA_PROJETOS_PERMITIDOS", "SHAREPOINT_DIRETORIO_LOCAL", "SHAREPOINT_URL_BIBLIOTECA",
           "JIRA_EMAIL", "JIRA_CLOUD_ID", "JIRA_CLIENT_ID", "JIRA_SITE", "SHAREPOINT_TENANT_ID", "SHAREPOINT_CLIENT_ID",
           "SHAREPOINT_SITES_PERMITIDOS", "REGRAS_CAMINHOS_ANTIGOS", "SKILLS_DIR", "DOCX_MODELO")


def aplicar_ambiente() -> None:
    for v in REMOVER:
        os.environ.pop(v, None)
    os.environ.update(ambiente())


def resumo_senha(senha: str, sal: bytes, iteracoes: int = ITERACOES) -> str:
    return hashlib.pbkdf2_hmac("sha256", senha.encode("utf-8"), sal, iteracoes).hex()


def gravar_senha(senha: str) -> None:
    sal = secrets.token_bytes(16)
    CONFIG.mkdir(parents=True, exist_ok=True)
    ARQ_SENHA.write_text(json.dumps({"algoritmo": "pbkdf2_sha256", "iteracoes": ITERACOES, "sal": sal.hex(),
                                     "resumo": resumo_senha(senha, sal)}, indent=1), encoding="utf-8")


def conferir_senha(senha: str) -> bool:
    try:
        d = json.loads(ARQ_SENHA.read_text(encoding="utf-8"))
        esperado = resumo_senha(senha, bytes.fromhex(d["sal"]), int(d["iteracoes"]))
        return hmac.compare_digest(esperado, d["resumo"])
    except (OSError, ValueError, KeyError):
        return False


def contas() -> list[dict]:
    """Contas fictícias do diretório local, na ordem do arquivo."""
    return json.loads(ARQ_DIRETORIO.read_text(encoding="utf-8"))["contas"]
