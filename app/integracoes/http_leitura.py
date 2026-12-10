"""Cliente HTTP somente leitura, comum ao JIRA e ao SharePoint.

Garantias (testadas em ``tests/test_integracoes_http.py``):
  * métodos: apenas GET nas APIs; POST só para o endpoint de token explicitamente autorizado;
  * hosts: lista fechada (com sufixos para os destinos de download), conferida também em cada redirecionamento;
  * HTTPS obrigatório (exceto o transporte simulado, que nunca sai do processo);
  * limites de tempo e de volume (download interrompido ao passar do limite);
  * erros HTTP traduzidos para ``IntegracaoErro`` com código estável (401/403/404/429/5xx).
"""
from __future__ import annotations

import ssl
from urllib.parse import urlsplit

import httpx

from .contratos import IntegracaoErro

MAX_REDIRECIONAMENTOS = 3


class ClienteLeitura:
    def __init__(self, *, hosts: tuple[str, ...], sufixos: tuple[str, ...] = (), timeout_s: int = 20,
                 transporte: httpx.BaseTransport | None = None, cabecalhos=None, hosts_token: tuple[str, ...] = (),
                 simulado: bool = False, tls: ssl.SSLContext | None = None):
        self.hosts = {h.lower() for h in hosts if h}
        self.sufixos = tuple(s.lower() for s in sufixos)
        self.hosts_token = {h.lower() for h in hosts_token}
        self.cabecalhos = cabecalhos          # callable -> dict (lido a cada chamada; nunca registrado)
        self.simulado = simulado
        # verificação TLS sempre ativa: ``tls`` só escolhe a loja de certificados (ver ``integracoes/tls.py``)
        self.tls = tls
        self.http = httpx.Client(timeout=timeout_s, transport=transporte, follow_redirects=False,
                                 verify=tls if tls is not None else True)

    # ---------------------------------------------------------------- validações
    def validar_url(self, url: str, *, token: bool = False) -> None:
        p = urlsplit(url)
        host = (p.hostname or "").lower()
        if p.scheme != "https" and not self.simulado:
            raise IntegracaoErro(f"Somente HTTPS é permitido ({p.scheme}://{host}).", "bloqueado")
        if p.username or p.password:
            raise IntegracaoErro("URL com credenciais embutidas não é permitida.", "bloqueado")
        permitidos = self.hosts_token if token else self.hosts
        if host in permitidos or (not token and any(host.endswith(s) for s in self.sufixos)):
            return
        raise IntegracaoErro(f"Host não permitido: {host}.", "bloqueado")

    def _headers(self, extra: dict | None = None, autenticar: bool = True) -> dict:
        h = {"Accept": "application/json"}
        if self.cabecalhos and autenticar:
            h.update(self.cabecalhos())
        h.update(extra or {})
        return h

    @staticmethod
    def _erro_http(r: httpx.Response, url: str) -> IntegracaoErro:
        host = urlsplit(url).hostname
        c = r.status_code
        if c == 401:
            return IntegracaoErro(f"Autenticação recusada por {host} (401). Verifique a credencial configurada.", "autenticacao")
        if c == 403:
            return IntegracaoErro(f"Sem permissão para este recurso em {host} (403).", "sem_permissao")
        if c == 404:
            return IntegracaoErro(f"Recurso não encontrado em {host} (404) — ou sem permissão para vê-lo.", "nao_encontrado")
        if c == 429:
            espera = r.headers.get("Retry-After", "?")
            return IntegracaoErro(f"Limite de requisições atingido em {host} (429); tente após {espera} s.", "limite")
        if c >= 500:
            return IntegracaoErro(f"{host} indisponível ({c}).", "indisponivel")
        return IntegracaoErro(f"Resposta inesperada de {host} ({c}).", "resposta_invalida")

    def _get(self, url: str, params: dict | None, extra: dict | None, stream: bool):
        autenticar = True
        for _ in range(MAX_REDIRECIONAMENTOS + 1):
            self.validar_url(url)
            try:
                req = self.http.build_request("GET", url, params=params, headers=self._headers(extra, autenticar))
                r = self.http.send(req, stream=stream)
            except httpx.TimeoutException as e:
                raise IntegracaoErro(f"Tempo esgotado ao acessar {urlsplit(url).hostname}.", "indisponivel") from e
            except httpx.HTTPError as e:
                raise IntegracaoErro(f"Falha de rede ao acessar {urlsplit(url).hostname}: {type(e).__name__}.", "indisponivel") from e
            if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
                destino = str(r.request.url.join(r.headers["Location"]))
                r.close()
                # o destino de um redirecionamento recebe o mesmo controle de host; não reenviamos a autorização
                # para outro host (URLs de download já são pré-autenticadas)
                if urlsplit(destino).hostname != urlsplit(url).hostname:
                    autenticar = False
                url, params = destino, None
                continue
            return r, url
        raise IntegracaoErro("Redirecionamentos demais.", "bloqueado")

    # ---------------------------------------------------------------- API pública
    def get_json(self, url: str, params: dict | None = None) -> dict:
        r, final = self._get(url, params, None, stream=False)
        if r.status_code >= 400:
            raise self._erro_http(r, final)
        try:
            return r.json()
        except ValueError as e:
            raise IntegracaoErro("Resposta não é JSON válido.", "resposta_invalida") from e

    def baixar(self, url: str, max_bytes: int) -> bytes:
        r, final = self._get(url, None, {"Accept": "*/*"}, stream=True)
        try:
            if r.status_code >= 400:
                r.read()
                raise self._erro_http(r, final)
            tam = r.headers.get("Content-Length")
            if tam and tam.isdigit() and int(tam) > max_bytes:
                raise IntegracaoErro(f"Arquivo com {int(tam) // 1048576} MB excede o limite.", "acima_do_limite")
            buf = bytearray()
            for parte in r.iter_bytes():
                buf += parte
                if len(buf) > max_bytes:
                    raise IntegracaoErro("Download interrompido: arquivo excede o limite.", "acima_do_limite")
            return bytes(buf)
        finally:
            r.close()

    def post_token(self, url: str, dados: dict) -> dict:
        """Único POST permitido: obtenção de token no provedor de identidade configurado."""
        self.validar_url(url, token=True)
        try:
            r = self.http.post(url, data=dados, headers={"Accept": "application/json"})
        except httpx.HTTPError as e:
            raise IntegracaoErro(f"Falha ao obter token: {type(e).__name__}.", "indisponivel") from e
        if r.status_code >= 400:
            raise IntegracaoErro(f"Provedor de identidade recusou a credencial ({r.status_code}).", "autenticacao")
        return r.json()

    def fechar(self) -> None:
        self.http.close()
