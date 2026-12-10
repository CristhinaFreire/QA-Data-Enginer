"""Cliente JIRA Cloud REST v3 — somente leitura (GET; o único POST é o do endpoint de token).

Autenticação (sem usar a sessão pessoal do Claude nem tokens pessoais):
  * ``conta_servico`` (padrão da v0.8.0) — conta de serviço Atlassian com credencial OAuth 2.0 *client credentials*:
    token em ``POST https://auth.atlassian.com/oauth/token`` (``JIRA_CLIENT_ID`` + segredo lido de
    ``JIRA_CLIENT_SECRET_ENV``), válido ~60 min, guardado só em memória e renovado antes de expirar;
    chamadas pelo gateway ``https://api.atlassian.com/ex/jira/{JIRA_CLOUD_ID}``;
  * ``token_api`` — Basic ``JIRA_EMAIL`` + token lido de ``JIRA_TOKEN_ENV``; com ``JIRA_CLOUD_ID`` usa o gateway
    ``api.atlassian.com`` (necessário para tokens de API com escopo de conta de serviço), sem ele usa o site (0.7.0);
  * ``oauth`` — Bearer lido de ``JIRA_OAUTH_TOKEN_ENV`` (emitido fora da aplicação; mantido da 0.7.0).
Nenhum método de escrita existe neste cliente: não há criação, comentário, transição nem edição de issues.
O ESCOPO (quais projetos/issues podem ser lidos) é decidido por ``jira.escopo`` — este cliente só transporta.

Endpoints: GET /rest/api/3/myself · /project/{id|chave} · /project/search?categoryId= · /issue/{id|chave}
· /search/jql (nextPageToken) · /attachment/content/{id} (redireciona para api.media.atlassian.com).
"""
from __future__ import annotations

import base64
import time

from .. import configuracao
from ..contratos import IntegracaoErro
from ..http_leitura import ClienteLeitura
from ..tls import contexto_tls_sistema
from . import escopo
from . import simulado as sim

CAMPOS = ("summary,description,status,issuetype,project,priority,assignee,parent,subtasks,issuelinks,attachment,"
          "created,updated,duedate,labels," + ",".join(escopo.CAMPOS_REGRA[3:]))
CHAVE_ISSUE = escopo.CHAVE_ISSUE
CHAVE_PROJETO = escopo.CHAVE_PROJETO
ID_NUMERICO = escopo.ID_NUMERICO

# cache de tokens da conta de serviço: (client_id, cloud_id) -> (token, expira_em). Só memória; nunca registrado.
_TOKENS: dict[tuple[str, str], tuple[str, float]] = {}
MARGEM_RENOVACAO_S = 120


def limpar_tokens() -> None:
    _TOKENS.clear()


class ClienteJira:
    def __init__(self, cfg: configuracao.ConfigJira | None = None, transporte=None):
        self.cfg = cfg or configuracao.jira()
        if self.cfg.modo == "desabilitado":
            raise IntegracaoErro("Integração JIRA desabilitada (JIRA_MODO=desabilitado).", "desabilitado")
        self.simulado = self.cfg.modo == "simulado"
        hosts_token: tuple[str, ...] = ()
        if self.simulado:
            self.base, self.site_web = f"https://{sim.HOST}", f"https://{sim.HOST}"
            hosts, transporte = (sim.HOST, sim.HOST_MIDIA), transporte or sim.transporte()
        else:
            pend = self.cfg.pendencias()
            if pend:
                raise IntegracaoErro("JIRA sem configuração completa: " + ", ".join(pend), "configuracao")
            self.base, self.site_web, hosts, hosts_token = self.cfg.base_url, f"https://{self.cfg.site}", self.cfg.hosts, self.cfg.hosts_token
        # conexão real ao JIRA corporativo: certificados do Windows (truststore); simulado e testes usam transporte próprio
        tls = contexto_tls_sistema() if (not self.simulado and transporte is None) else None
        self.http = ClienteLeitura(hosts=hosts, hosts_token=hosts_token, timeout_s=self.cfg.timeout_s, transporte=transporte,
                                   cabecalhos=self._autorizacao, simulado=self.simulado, tls=tls)

    def _autorizacao(self) -> dict:
        if self.simulado:
            return {"Authorization": "Bearer simulado"}
        if self.cfg.autenticacao == "conta_servico":
            return {"Authorization": f"Bearer {self._token_conta_servico()}"}
        if self.cfg.autenticacao == "oauth":
            return {"Authorization": f"Bearer {configuracao.segredo(self.cfg.oauth_token_env)}"}
        par = f"{self.cfg.email}:{configuracao.segredo(self.cfg.token_env)}".encode()
        return {"Authorization": "Basic " + base64.b64encode(par).decode()}

    def _token_conta_servico(self) -> str:
        k = (self.cfg.client_id, self.cfg.cloud_id)
        t = _TOKENS.get(k)
        if t and t[1] > time.time() + MARGEM_RENOVACAO_S:
            return t[0]
        r = self.http.post_token(self.cfg.url_token, {"grant_type": "client_credentials", "client_id": self.cfg.client_id,
                                                      "client_secret": configuracao.segredo(self.cfg.client_secret_env) or ""})
        token = r.get("access_token") or ""
        if not token:
            raise IntegracaoErro("Provedor de identidade não devolveu token.", "autenticacao")
        _TOKENS[k] = (token, time.time() + int(r.get("expires_in", 3600)))
        return token

    # ------------------------------------------------------------------ leitura
    def testar(self) -> dict:
        eu = self.http.get_json(f"{self.base}/rest/api/3/myself")
        return {"conta": eu.get("displayName") or eu.get("accountId"), "tipo_conta": eu.get("accountType"),
                "site": self.site_web, "autenticacao": "simulada" if self.simulado else self.cfg.autenticacao}

    def _campos(self) -> str:
        return CAMPOS + (f",{self.cfg.campo_criterios}" if self.cfg.campo_criterios else "")

    def issue(self, chave_ou_id: str) -> dict:
        v = str(chave_ou_id).strip().upper()
        if not (CHAVE_ISSUE.match(v) or ID_NUMERICO.match(v)):
            raise IntegracaoErro(f"Identificador de issue inválido: {v!r}.", "entrada")
        return self.http.get_json(f"{self.base}/rest/api/3/issue/{v}", {"fields": self._campos()})

    def projeto(self, chave_ou_id: str) -> dict:
        v = str(chave_ou_id).strip().upper()
        if not (CHAVE_PROJETO.match(v) or ID_NUMERICO.match(v)):
            raise IntegracaoErro(f"Identificador de projeto inválido: {v!r}.", "entrada")
        return self.http.get_json(f"{self.base}/rest/api/3/project/{v}", {"expand": "description"})

    def projetos_da_categoria(self, categoria_id: str, limite: int = 1000) -> list[dict]:
        if not ID_NUMERICO.match(str(categoria_id)):
            raise IntegracaoErro("Categoria inválida.", "entrada")
        saida, inicio = [], 0
        while len(saida) < limite:
            r = self.http.get_json(f"{self.base}/rest/api/3/project/search",
                                   {"categoryId": categoria_id, "startAt": inicio, "maxResults": 50})
            vals = r.get("values") or []
            saida += vals
            if r.get("isLast", True) or not vals:
                break
            inicio += len(vals)
        return saida[:limite]

    def buscar(self, jql: str, limite: int, campos: str | None = None) -> list[dict]:
        """JQL com paginação por ``nextPageToken``; para em ``limite`` issues. A JQL vem de ``jira.escopo``."""
        issues, token = [], None
        while len(issues) < limite:
            params = {"jql": jql, "fields": campos or self._campos(), "maxResults": min(100, limite - len(issues))}
            if token:
                params["nextPageToken"] = token
            r = self.http.get_json(f"{self.base}/rest/api/3/search/jql", params)
            issues += r.get("issues") or []
            token = r.get("nextPageToken")
            if r.get("isLast", not token) or not token:
                break
        return issues[:limite]

    def baixar_anexo(self, anexo_id: str, max_bytes: int) -> bytes:
        if not ID_NUMERICO.match(str(anexo_id)):
            raise IntegracaoErro("Identificador de anexo inválido.", "entrada")
        return self.http.baixar(f"{self.base}/rest/api/3/attachment/content/{anexo_id}", max_bytes)

    def url_issue(self, chave: str) -> str:
        return f"{self.site_web}/browse/{chave}"

    def fechar(self) -> None:
        self.http.fechar()

