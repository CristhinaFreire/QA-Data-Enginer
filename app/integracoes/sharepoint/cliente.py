"""Cliente Microsoft Graph para SharePoint Online — somente leitura.

Autenticação: aplicativo registrado no Microsoft Entra ID (fluxo client credentials, segredo lido de
``SHAREPOINT_SEGREDO_ENV``). Permissão recomendada: ``Sites.Selected`` concedida apenas aos sites necessários
(a concessão por site é feita pela administração do tenant). Certificado (client assertion) fica como evolução.

Endpoints (Graph v1.0): GET /shares/{u!…}/driveItem · GET /drives/{d}/items/{i} · GET /drives/{d}/items/{i}/children
(paginação por @odata.nextLink) · GET /drives/{d}/items/{i}/content (302 para URL pré-autenticada *.sharepoint.com).
Controles: sites permitidos (prefixo de URL), hosts e redirecionamentos validados, limite de tamanho por arquivo,
profundidade e quantidade de itens; nenhum download na descoberta.
"""
from __future__ import annotations

import base64
import time
import unicodedata
from urllib.parse import quote, unquote, urlsplit

from .. import configuracao
from ..contratos import IntegracaoErro
from ..http_leitura import ClienteLeitura
from ..tls import contexto_tls_sistema
from . import enderecos, local
from . import simulado as sim

GRAPH = "https://graph.microsoft.com/v1.0"


def codificar_link(url: str) -> str:
    return "u!" + base64.urlsafe_b64encode(url.encode("utf-8")).decode().rstrip("=")


class ClienteGraph:
    def __init__(self, cfg: configuracao.ConfigSharePoint | None = None, transporte=None):
        self.cfg = cfg or configuracao.sharepoint()
        if self.cfg.modo == "desabilitado":
            raise IntegracaoErro("Integração SharePoint desabilitada (SHAREPOINT_MODO=desabilitado).", "desabilitado")
        self.simulado = self.cfg.modo == "simulado"
        self.copia_local = bool(getattr(self.cfg, "copia_local", False))     # SHAREPOINT_MODO=onedrive: diretório sincronizado
        self.avisos: list[str] = []          # o que quem usa precisa saber sobre como o endereço foi interpretado
        if self.copia_local:
            pend = self.cfg.pendencias()
            if pend:
                raise IntegracaoErro("SharePoint (cópia local do OneDrive) sem configuração completa: " + ", ".join(pend), "configuracao")
            self.graph, self.sites = f"https://{local.HOST}/v1.0", (local.biblioteca(self.cfg),)
            hosts, sufixos, hosts_token = (local.HOST,), (), ()
            transporte = transporte or local.transporte(self.cfg)       # responde em memória, a partir do diretório; sem rede
            self.avisos.append(local.aviso(self.cfg))
        elif self.simulado:
            self.graph, self.sites = f"https://{sim.HOST_GRAPH}/v1.0", sim.bibliotecas_ativas()
            hosts, sufixos, hosts_token = (sim.HOST_GRAPH,), (sim.SUFIXO_DOWNLOAD,), ()
            transporte = transporte or sim.transporte()
        else:
            pend = self.cfg.pendencias()
            if pend:
                raise IntegracaoErro("SharePoint sem configuração completa: " + ", ".join(pend), "configuracao")
            self.graph, self.sites = GRAPH, self.cfg.sites_permitidos
            hosts, sufixos, hosts_token = ("graph.microsoft.com",), self.cfg.sufixos_download, ("login.microsoftonline.com",)
        self._token: tuple[str, float] | None = None
        # conexão real ao Microsoft Graph: certificados do Windows (truststore), validação sempre ativa (mesmo critério do JIRA);
        # simulado e testes com transporte próprio não usam a loja do sistema
        tls = contexto_tls_sistema() if (not self.simulado and not self.copia_local and transporte is None) else None
        self.http = ClienteLeitura(hosts=hosts, sufixos=sufixos, hosts_token=hosts_token, timeout_s=self.cfg.timeout_s,
                                   transporte=transporte, cabecalhos=self._autorizacao, simulado=self.simulado, tls=tls)

    def _autorizacao(self) -> dict:
        if self.simulado:
            return {"Authorization": "Bearer simulado"}
        if self.copia_local:
            return {}                      # leitura de diretório local: não há credencial nem chamada de rede
        if not self._token or self._token[1] < time.time() + 60:
            r = self.http.post_token(
                f"https://login.microsoftonline.com/{quote(self.cfg.tenant_id)}/oauth2/v2.0/token",
                {"grant_type": "client_credentials", "client_id": self.cfg.client_id,
                 "client_secret": configuracao.segredo(self.cfg.segredo_env) or "",
                 "scope": "https://graph.microsoft.com/.default"})
            self._token = (r.get("access_token", ""), time.time() + int(r.get("expires_in", 3000)))
        return {"Authorization": f"Bearer {self._token[0]}"}

    def _ler_json(self, url: str, params: dict | None = None) -> dict:
        """Consulta de metadados. Na cópia local, o erro é dito em termos da cópia (não de um servidor que não existe)."""
        try:
            return self.http.get_json(url, params)
        except IntegracaoErro as e:
            if self.copia_local and e.codigo in local.MENSAGENS:
                raise IntegracaoErro(local.MENSAGENS[e.codigo], e.codigo) from e
            raise

    # ------------------------------------------------------------------ controles
    def canonica(self, url: str) -> str:
        """Endereço canônico da pasta (``enderecos.normalizar``): link de compartilhamento com caminho, caminho direto,
        ``Forms/AllItems.aspx?id=`` e ``_layouts`` viram ``https://host/sites/<site>/<biblioteca>/<pasta>…``, sem parâmetros.
        Só no modo SIMULADO, e só com ``SHAREPOINT_SIMULADO_REPRESENTA`` definida, um endereço da biblioteca corporativa
        representada é lido como o endereço equivalente da biblioteca do simulador (nenhuma consulta real é feita)."""
        try:
            canon = enderecos.normalizar(url)
        except ValueError as e:
            raise IntegracaoErro(f"URL do SharePoint não aceita: {e}.", "entrada") from e
        if self.simulado:
            rep = sim.representada()
            if rep and enderecos.dentro(canon, rep):
                canon = "/".join([sim.BIBLIOTECA, *enderecos.relativo(canon, rep)])
                aviso = ("Endereço da biblioteca corporativa interpretado no SIMULADOR: as pastas e os arquivos são fictícios e "
                         "nenhuma consulta real ao SharePoint foi feita.")
                if aviso not in self.avisos:
                    self.avisos.append(aviso)
        return canon

    def site_permitido(self, url: str) -> str:
        """Confere se a URL informada está dentro de um site/biblioteca permitido; devolve o prefixo. A comparação é
        feita sobre o endereço CANÔNICO (nunca sobre o texto digitado), com fronteira em ``/``."""
        canon = self.canonica(url)
        for site in self.sites:
            if enderecos.dentro(canon, site):
                return site
        p = urlsplit(canon)
        raise IntegracaoErro("URL fora dos sites autorizados (SHAREPOINT_SITES_PERMITIDOS): o endereço aponta para "
                             f"“{p.hostname}{p.path[:120]}”, que não está dentro de uma biblioteca autorizada", "bloqueado")

    def _por_caminho(self, canon: str, site: str) -> dict:
        """A pasta não foi resolvida pelo endereço: desce da entrada autorizada, um nível por vez e só por pastas, até o
        caminho pedido. Achou → devolve o item (mesma biblioteca da entrada autorizada). Não achou → erro ESPECÍFICO,
        dizendo até onde o caminho existe — diferente de "fora dos sites autorizados"."""
        segmentos = enderecos.relativo(canon, site)
        onde = " no simulador" if self.simulado else ""
        base = (f"A URL está dentro da biblioteca autorizada, mas a pasta não foi encontrada{onde}: "
                f"“{'/'.join(segmentos)}”")
        fim = (" O simulador contém apenas pastas fictícias; a pasta real não foi consultada." if self.simulado else
               " A consulta foi feita na cópia local sincronizada pelo OneDrive: a pasta pode ter sido renomeada ou movida na "
               "origem, ou ainda não ter sido sincronizada." if self.copia_local else
               " Confira se a pasta foi renomeada ou movida, ou se a aplicação tem permissão de leitura nela.")
        if not segmentos or len(segmentos) > 12:
            raise IntegracaoErro(base + "." + fim, "nao_encontrado")
        try:
            atual = self._ler_json(f"{self.graph}/shares/{codificar_link(enderecos.codificada(enderecos.canonica_ou_bruta(site)))}/driveItem")
            drive = (atual.get("parentReference") or {}).get("driveId", "")
            achados: list[str] = []
            for seg in segmentos:
                alvo = unicodedata.normalize("NFC", seg).casefold()
                prox = next((f for f in self.filhos(drive, atual["id"], self.cfg.max_itens)
                             if "folder" in f and unicodedata.normalize("NFC", f.get("name", "")).casefold() == alvo), None)
                if prox is None:
                    ate = f"O caminho existe até “{'/'.join(achados)}”" if achados else "Nenhum nível do caminho existe na biblioteca"
                    raise IntegracaoErro(f"{base}. {ate}; a pasta “{seg}” não existe nesse nível.{fim}", "nao_encontrado")
                achados.append(prox.get("name", seg))
                atual = prox
            return self.item(drive, atual["id"])
        except IntegracaoErro as e:
            if e.codigo == "nao_encontrado" and str(e).startswith(base):
                raise
            if e.codigo in ("nao_encontrado", "sem_permissao"):
                raise IntegracaoErro(base + "." + fim, "nao_encontrado") from e
            raise

    # ------------------------------------------------------------------ leitura
    def testar(self) -> dict:
        if self.copia_local:
            return local.autoteste(self.cfg)
        resultados = []
        for site in self.sites[:5]:
            p = urlsplit(site)
            # o Graph identifica o SITE (/sites/<nome>), não a biblioteca: a configuração pode apontar para uma biblioteca
            segmentos = [s for s in p.path.split("/") if s]
            caminho_site = "/" + "/".join(segmentos[:2]) if len(segmentos) >= 2 and segmentos[0] == "sites" else p.path
            s = self._ler_json(f"{self.graph}/sites/{p.hostname}:{caminho_site}")
            resultados.append({"site": site, "nome": s.get("displayName") or s.get("name")})
        return {"sites": resultados}

    def resolver(self, url: str) -> dict:
        """Resolve a pasta (ou biblioteca) de uma URL em qualquer nível da hierarquia de uma entrada autorizada.
        Ordem: normaliza → confere a autorização → pede o item ao Graph pelo endereço canônico → se o Graph não o
        encontrar, desce pelo caminho a partir da entrada autorizada (``_por_caminho``)."""
        canon = self.canonica(url)
        site = self.site_permitido(canon)
        try:
            item = self._ler_json(f"{self.graph}/shares/{codificar_link(enderecos.codificada(canon))}/driveItem")
        except IntegracaoErro as e:
            if e.codigo != "nao_encontrado" or enderecos.canonica_ou_bruta(site).casefold() == canon.casefold():
                raise
            item = self._por_caminho(canon, site)
        if item.get("webUrl"):               # o endereço devolvido pela origem também precisa estar dentro do autorizado
            self.site_permitido(item["webUrl"])
        return item

    def filhos(self, drive_id: str, item_id: str, limite: int) -> list[dict]:
        url = f"{self.graph}/drives/{quote(drive_id)}/items/{quote(item_id)}/children"
        params = {"$top": min(200, limite), "$select": "id,name,size,webUrl,eTag,cTag,lastModifiedDateTime,file,folder,parentReference"}
        itens: list[dict] = []
        while url and len(itens) < limite:
            r = self._ler_json(url, params)
            itens += r.get("value") or []
            url, params = r.get("@odata.nextLink"), None
        return itens[:limite]

    def baixar(self, drive_id: str, item_id: str, max_bytes: int) -> bytes:
        if self.copia_local:
            if drive_id != local.DRIVE:
                raise IntegracaoErro("Item fora da biblioteca autorizada.", "bloqueado")
            return local.ler(self.cfg, item_id, max_bytes)
        return self.http.baixar(f"{self.graph}/drives/{quote(drive_id)}/items/{quote(item_id)}/content", max_bytes)

    def item(self, drive_id: str, item_id: str) -> dict:
        return self._ler_json(f"{self.graph}/drives/{quote(drive_id)}/items/{quote(item_id)}")

    def fechar(self) -> None:
        self.http.fechar()


# ------------------------------------------------------------------ localização (v0.8.0)
def caminho_item(item: dict) -> tuple[str, str]:
    """(driveId, caminho relativo à biblioteca) de um driveItem, a partir de ``parentReference.path`` (``/drives/{d}/root:/A/B``).
    Sem ``path`` devolve caminho vazio (a verificação de localização então recusa)."""
    ref = item.get("parentReference") or {}
    caminho = ref.get("path") or ""
    if "root:" not in caminho:
        return ref.get("driveId", ""), ""
    pai = unquote(caminho.split("root:", 1)[1]).strip("/")
    return ref.get("driveId", ""), f"{pai}/{item.get('name', '')}".strip("/") if pai else str(item.get("name", ""))


def dentro_da_pasta(item: dict, pasta: dict) -> bool:
    """True se o item está na pasta (ou abaixo dela): mesma biblioteca (driveId) e caminho com o prefixo da pasta."""
    d_item, c_item = caminho_item(item)
    d_pasta, c_pasta = pasta.get("drive_id", ""), (pasta.get("caminho") or "").strip("/")
    if not (d_item and c_item and d_pasta and c_pasta) or d_item != d_pasta:
        return False
    return c_item.casefold().startswith(c_pasta.casefold() + "/")
