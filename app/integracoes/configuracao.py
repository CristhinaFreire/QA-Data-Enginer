"""Configuração das integrações — somente variáveis de ambiente / `.env`.

Regras:
  * nenhum segredo fica em código, no SQLite, em logs ou na interface: a configuração guarda apenas o
    NOME da variável de ambiente que contém o segredo (``*_ENV``) e o valor é lido no momento da chamada;
  * o modo padrão de todos os módulos é ``desabilitado``; ``ativo`` só deve ser usado após autorização;
  * a leitura é feita a cada chamada (barata), para que testes e mudanças no `.env` valham sem reinício
    do processo de configuração (o servidor ainda precisa ser reiniciado para reler o arquivo `.env`).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from ..config import get_settings
from .contratos import MODOS


def _env(nome: str, padrao: str = "") -> str:
    return os.getenv(nome, padrao).strip()


def _int(nome: str, padrao: int) -> int:
    try:
        return int(_env(nome, str(padrao)))
    except ValueError:
        return padrao


def _bool(nome: str, padrao: bool = False) -> bool:
    v = os.getenv(nome)
    return padrao if v is None else v.strip().lower() in {"1", "true", "sim", "yes", "on"}


def _lista(nome: str, padrao: str = "") -> tuple[str, ...]:
    return tuple(x.strip() for x in _env(nome, padrao).split(",") if x.strip())


def _modo(nome: str, extras: tuple[str, ...] = ()) -> str:
    m = _env(nome, "desabilitado").lower()
    return m if m in MODOS or m in extras else "desabilitado"


def segredo(nome_variavel: str) -> str | None:
    """Lê o segredo da variável indicada. Nunca registrar o retorno."""
    return os.getenv(nome_variavel) if nome_variavel else None


@dataclass(frozen=True)
class ConfigJira:
    modo: str
    site: str
    autenticacao: str                 # conta_servico | token_api | oauth
    email: str
    token_env: str
    cloud_id: str
    oauth_token_env: str
    client_id: str                    # conta de serviço (OAuth 2.0 client credentials) — não é segredo
    client_secret_env: str            # NOME da variável com o client secret
    campo_criterios: str
    projetos_permitidos: tuple[str, ...]
    max_issues: int
    max_anexo_bytes: int
    timeout_s: int

    @property
    def base_url(self) -> str:
        # Tokens de API com escopo (conta de serviço) exigem o gateway. Com JIRA_CLOUD_ID, token_api também usa o gateway;
        # sem JIRA_CLOUD_ID mantém o comportamento da 0.7.0 (URL do site).
        if self.autenticacao in ("oauth", "conta_servico") or (self.autenticacao == "token_api" and self.cloud_id):
            return f"https://api.atlassian.com/ex/jira/{self.cloud_id}"
        return f"https://{self.site}"

    @property
    def hosts(self) -> tuple[str, ...]:
        # api.media.atlassian.com: destino dos redirecionamentos de conteúdo de anexos
        return (self.site, "api.atlassian.com", "api.media.atlassian.com")

    @property
    def url_token(self) -> str:
        return "https://auth.atlassian.com/oauth/token"

    @property
    def hosts_token(self) -> tuple[str, ...]:
        return ("auth.atlassian.com",) if self.autenticacao == "conta_servico" else ()

    def pendencias(self) -> list[str]:
        p = []
        if not self.site:
            p.append("JIRA_SITE")
        if self.autenticacao not in ("conta_servico", "token_api", "oauth"):
            p.append("JIRA_AUTENTICACAO (use conta_servico, token_api ou oauth)")
        elif self.autenticacao == "conta_servico":
            if not self.cloud_id:
                p.append("JIRA_CLOUD_ID")
            if not self.client_id:
                p.append("JIRA_CLIENT_ID (conta de serviço)")
            if not segredo(self.client_secret_env):
                p.append(f"variável {self.client_secret_env} (client secret da conta de serviço)")
        elif self.autenticacao == "oauth":
            if not self.cloud_id:
                p.append("JIRA_CLOUD_ID")
            if not segredo(self.oauth_token_env):
                p.append(f"variável {self.oauth_token_env} (token OAuth)")
        else:
            if not self.email:
                p.append("JIRA_EMAIL (conta de serviço)")
            if not segredo(self.token_env):
                p.append(f"variável {self.token_env} (token de API)")
        return p

    def publico(self) -> dict:
        segredo_em = {"oauth": self.oauth_token_env, "conta_servico": self.client_secret_env}.get(self.autenticacao, self.token_env)
        return {"site": self.site, "autenticacao": self.autenticacao, "conta": self.email or (self.client_id and "conta de serviço") or None,
                "cloud_id": self.cloud_id or None, "segredo_em": segredo_em,
                "campo_criterios": self.campo_criterios or "(não configurado: usa a seção da descrição)",
                "projetos_permitidos": list(self.projetos_permitidos) or "todos os visíveis para a conta",
                "api": "REST v3, somente GET"}

    def limites(self) -> dict:
        return {"issues_por_descoberta": self.max_issues, "anexo_mb": self.max_anexo_bytes // 1048576, "timeout_s": self.timeout_s}


@dataclass(frozen=True)
class ConfigSharePoint:
    modo: str
    tenant_id: str
    client_id: str
    segredo_env: str
    sites_permitidos: tuple[str, ...]
    profundidade: int
    max_itens: int
    max_arquivo_bytes: int
    timeout_s: int
    hosts: tuple[str, ...] = ("graph.microsoft.com", "login.microsoftonline.com")
    sufixos_download: tuple[str, ...] = (".sharepoint.com",)
    # SHAREPOINT_MODO=onedrive (04/12/2026): cópia local da biblioteca sincronizada pelo OneDrive, somente leitura
    diretorio_local: str = ""
    url_biblioteca: str = ""
    reserva_disco_mb: int = 5120
    timeout_download_s: int = 120

    @property
    def copia_local(self) -> bool:
        return self.modo == MODO_ONEDRIVE

    def _pendencias_onedrive(self) -> list[str]:
        import os
        from .sharepoint import enderecos
        p = []
        if not self.diretorio_local:
            p.append("SHAREPOINT_DIRETORIO_LOCAL (pasta sincronizada pelo OneDrive)")
        elif not os.path.isabs(self.diretorio_local) or self.diretorio_local.startswith("\\\\"):
            p.append("SHAREPOINT_DIRETORIO_LOCAL (caminho absoluto em disco local)")
        elif not os.path.isdir(self.diretorio_local):
            p.append("SHAREPOINT_DIRETORIO_LOCAL (pasta inexistente ou sem permissão de leitura para o serviço)")
        try:
            if not self.url_biblioteca:
                raise ValueError
            enderecos.normalizar(self.url_biblioteca)
        except ValueError:
            p.append("SHAREPOINT_URL_BIBLIOTECA (endereço https da biblioteca: https://<host>/sites/<site>/<biblioteca>)")
        return p

    def pendencias(self) -> list[str]:
        if self.copia_local:
            return self._pendencias_onedrive()
        p = [n for n, v in (("SHAREPOINT_TENANT_ID", self.tenant_id), ("SHAREPOINT_CLIENT_ID", self.client_id)) if not v]
        if not segredo(self.segredo_env):
            p.append(f"variável {self.segredo_env} (segredo do aplicativo)")
        if not self.sites_permitidos:
            p.append("SHAREPOINT_SITES_PERMITIDOS")
        return p

    def publico(self) -> dict:
        if self.copia_local:
            return {"provedor": "SharePoint — cópia local sincronizada pelo OneDrive", "biblioteca": self.url_biblioteca or None,
                    "diretorio_local": self.diretorio_local or None, "acesso": "somente leitura do diretório local; nenhuma chamada de rede",
                    "atualizacao": "não confirmada pela aplicação (depende do cliente OneDrive)",
                    "reserva_de_disco_mb": self.reserva_disco_mb, "espera_do_download_sob_demanda_s": self.timeout_download_s}
        return {"tenant": self.tenant_id or None, "aplicativo": self.client_id or None, "segredo_em": self.segredo_env,
                "sites_permitidos": list(self.sites_permitidos), "permissao_recomendada": "Sites.Selected (aplicativo)",
                "api": "Microsoft Graph v1.0, somente GET"}

    def limites(self) -> dict:
        return {"profundidade": self.profundidade, "itens_por_descoberta": self.max_itens,
                "arquivo_mb": self.max_arquivo_bytes // 1048576, "timeout_s": self.timeout_s}


@dataclass(frozen=True)
class ConfigIA:
    modo: str
    provedor: str
    modelo: str
    chave_env: str
    autorizado_dados: bool
    enviar_metadados_oracle: bool
    max_evidencias: int
    max_caracteres: int
    cenario_simulado: str

    def pendencias(self) -> list[str]:
        p = []
        if self.provedor != "anthropic":
            p.append("LLM_PROVIDER=anthropic")
        if not segredo(self.chave_env):
            p.append(f"variável {self.chave_env}")
        if not self.autorizado_dados:
            p.append("LLM_AUTORIZADO_DADOS_CORPORATIVOS=true (autorização institucional)")
        return p

    def publico(self) -> dict:
        return {"provedor": self.provedor if self.modo == "ativo" else ("simulado local" if self.modo == "simulado" else "nenhum"),
                "modelo": self.modelo if self.modo == "ativo" else None, "segredo_em": self.chave_env,
                "envio_de_dados_corporativos_autorizado": self.autorizado_dados,
                "papel": "complementa o QA determinístico; não aprova regras nem gera não conformidade"}

    def limites(self) -> dict:
        return {"evidencias_por_execucao": self.max_evidencias, "caracteres_de_contexto": self.max_caracteres}


@dataclass(frozen=True)
class AmbienteOracle:
    nome: str
    dsn: str
    usuario: str
    senha_env: str
    esquemas: tuple[str, ...]

    def pendencias(self, transporte: str) -> list[str]:
        if transporte == "mcp":
            return [] if self.esquemas else [f"ORACLE_{self.nome}_ESQUEMAS"]
        p = [f"ORACLE_{self.nome}_{n}" for n, v in (("DSN", self.dsn), ("USUARIO", self.usuario), ("ESQUEMAS", self.esquemas)) if not v]
        if not segredo(self.senha_env):
            p.append(f"variável {self.senha_env}")
        return p


@dataclass(frozen=True)
class ConfigOracle:
    modo: str
    transporte: str                     # oracledb | mcp
    ambientes: dict[str, AmbienteOracle] = field(default_factory=dict)
    max_linhas: int = 500
    timeout_s: int = 15
    max_bytes: int = 2 * 1024 * 1024
    ler_definicao_views: bool = False
    consulta_dados_negocio: bool = False   # sempre recusada nesta versão (não há rota para isso)
    mcp_url: str = ""
    mcp_ferramenta: str = ""
    mcp_argumento_sql: str = "sql"
    mcp_argumento_ambiente: str = ""
    mcp_token_env: str = ""

    def pendencias(self) -> list[str]:
        p = []
        if self.transporte not in ("oracledb", "mcp"):
            p.append("ORACLE_TRANSPORTE (oracledb ou mcp)")
        if self.transporte == "mcp":
            p += [n for n, v in (("ORACLE_MCP_URL", self.mcp_url), ("ORACLE_MCP_FERRAMENTA", self.mcp_ferramenta)) if not v]
        if not self.ambientes:
            p.append("ORACLE_AMBIENTES")
        return p

    def publico(self) -> dict:
        return {"transporte": self.transporte, "ambientes": {k: {"esquemas_permitidos": list(a.esquemas),
                                                                 "usuario": a.usuario or None, "dsn": a.dsn or None,
                                                                 "segredo_em": a.senha_env}
                                                             for k, a in self.ambientes.items()},
                "mcp": {"url": self.mcp_url or None, "ferramenta": self.mcp_ferramenta or None} if self.transporte == "mcp" else None,
                "modo_de_acesso": "somente leitura de metadados (dicionário de dados)",
                "definicao_de_views": self.ler_definicao_views, "dados_de_negocio": False}

    def limites(self) -> dict:
        return {"linhas_por_consulta": self.max_linhas, "timeout_s": self.timeout_s, "kb_por_consulta": self.max_bytes // 1024}


def jira() -> ConfigJira:
    get_settings()  # garante a leitura do .env
    return ConfigJira(
        modo=_modo("JIRA_MODO"), site=_env("JIRA_SITE", "qa_localwiki.atlassian.net"),
        autenticacao=_env("JIRA_AUTENTICACAO", "conta_servico").lower(), email=_env("JIRA_EMAIL"),
        token_env=_env("JIRA_TOKEN_ENV", "JIRA_API_TOKEN"), cloud_id=_env("JIRA_CLOUD_ID"),
        oauth_token_env=_env("JIRA_OAUTH_TOKEN_ENV", "JIRA_OAUTH_ACCESS_TOKEN"),
        client_id=_env("JIRA_CLIENT_ID"), client_secret_env=_env("JIRA_CLIENT_SECRET_ENV", "JIRA_CLIENT_SECRET"), campo_criterios=_env("JIRA_CAMPO_CRITERIOS"),
        projetos_permitidos=tuple(x.upper() for x in _lista("JIRA_PROJETOS_PERMITIDOS")),
        max_issues=_int("JIRA_MAX_ISSUES", 50), max_anexo_bytes=get_settings().max_upload_mb * 1048576,
        timeout_s=_int("JIRA_TIMEOUT_S", 20))


MODO_ONEDRIVE = "onedrive"          # só o SharePoint aceita este modo


def _url_biblioteca() -> str:
    """Endereço da biblioteca como a equipe o copia: aceita a página de exibição (``…/Forms/AllItems.aspx``) e ``%20``."""
    import re
    from urllib.parse import unquote
    u = _env("SHAREPOINT_URL_BIBLIOTECA").split("?", 1)[0]
    u = re.sub(r"/Forms/[^/]+\.aspx$", "", u, flags=re.I).rstrip("/")
    return unquote(u)


def sharepoint() -> ConfigSharePoint:
    get_settings()
    return ConfigSharePoint(
        diretorio_local=_env("SHAREPOINT_DIRETORIO_LOCAL"), url_biblioteca=_url_biblioteca(),
        reserva_disco_mb=max(0, _int("SHAREPOINT_ONEDRIVE_RESERVA_DISCO_MB", 5120)),
        timeout_download_s=max(10, min(_int("SHAREPOINT_ONEDRIVE_ESPERA_DOWNLOAD_S", 120), 900)),
        modo=_modo("SHAREPOINT_MODO", (MODO_ONEDRIVE,)), tenant_id=_env("SHAREPOINT_TENANT_ID"), client_id=_env("SHAREPOINT_CLIENT_ID"),
        segredo_env=_env("SHAREPOINT_SEGREDO_ENV", "SHAREPOINT_CLIENT_SECRET"),
        sites_permitidos=tuple(x.rstrip("/") for x in _lista("SHAREPOINT_SITES_PERMITIDOS")),
        profundidade=max(0, min(_int("SHAREPOINT_PROFUNDIDADE", 3), 8)), max_itens=_int("SHAREPOINT_MAX_ITENS", 300),
        max_arquivo_bytes=get_settings().max_upload_mb * 1048576, timeout_s=_int("SHAREPOINT_TIMEOUT_S", 30))


def ia() -> ConfigIA:
    s = get_settings()
    return ConfigIA(
        modo=_modo("IA_MODO"), provedor=s.llm_provider, modelo=s.llm_model, chave_env=s.llm_api_key_env,
        autorizado_dados=s.llm_autorizado_dados_corporativos, enviar_metadados_oracle=_bool("IA_ENVIAR_METADADOS_ORACLE", False),
        max_evidencias=_int("IA_MAX_EVIDENCIAS", 60), max_caracteres=_int("IA_MAX_CARACTERES", 60000),
        cenario_simulado=_env("IA_SIMULADO_CENARIO", "normal").lower())


def oracle() -> ConfigOracle:
    """Fora do escopo (ver ``escopo.py``): o modo é sempre ``desabilitado``, qualquer que seja ``ORACLE_MODO``."""
    from .escopo import ORACLE_NO_ESCOPO
    get_settings()
    ambientes = {}
    for nome in (x.upper() for x in _lista("ORACLE_AMBIENTES", "DBGER,DBPROD,DBGED")):
        ambientes[nome] = AmbienteOracle(
            nome=nome, dsn=_env(f"ORACLE_{nome}_DSN"), usuario=_env(f"ORACLE_{nome}_USUARIO"),
            senha_env=_env(f"ORACLE_{nome}_SENHA_ENV", f"ORACLE_{nome}_SENHA"),
            esquemas=tuple(x.upper() for x in _lista(f"ORACLE_{nome}_ESQUEMAS", _env("ORACLE_ESQUEMAS_PERMITIDOS"))))
    return ConfigOracle(
        modo=_modo("ORACLE_MODO") if ORACLE_NO_ESCOPO else "desabilitado", transporte=_env("ORACLE_TRANSPORTE", "oracledb").lower(), ambientes=ambientes,
        max_linhas=max(1, min(_int("ORACLE_MAX_LINHAS", 500), 5000)), timeout_s=max(1, min(_int("ORACLE_TIMEOUT_S", 15), 120)),
        max_bytes=_int("ORACLE_MAX_KB", 2048) * 1024, ler_definicao_views=_bool("ORACLE_LER_DEFINICAO_VIEWS", False),
        consulta_dados_negocio=False, mcp_url=_env("ORACLE_MCP_URL"), mcp_ferramenta=_env("ORACLE_MCP_FERRAMENTA"),
        mcp_argumento_sql=_env("ORACLE_MCP_ARGUMENTO_SQL", "sql"), mcp_argumento_ambiente=_env("ORACLE_MCP_ARGUMENTO_AMBIENTE"),
        mcp_token_env=_env("ORACLE_MCP_TOKEN_ENV"))


def modo(modulo: str) -> str:
    return {"jira": jira, "sharepoint": sharepoint, "ia": ia, "oracle": oracle}[modulo]().modo
