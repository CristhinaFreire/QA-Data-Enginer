"""Endereços de pastas do SharePoint: normalização ÚNICA para todos os fluxos (funções puras, sem rede).

Formatos aceitos (os que a equipe copia do navegador e do botão "Copiar link"):

  * caminho direto ............ ``https://host/sites/<site>/<biblioteca>/<pasta>/<subpasta>`` (com ou sem ``%20``)
  * link com caminho .......... ``https://host/:f:/r/sites/<site>/<biblioteca>/<pasta>?d=…&csf=1&web=1&e=…``
  * exibição da biblioteca .... ``…/<biblioteca>/Forms/AllItems.aspx?id=%2Fsites%2F…`` (ou ``RootFolder=``)
  * páginas ``_layouts`` ...... ``…/_layouts/15/…aspx?id=%2Fsites%2F…``

O resultado é sempre ``https://host/sites/<site>/<biblioteca>[/<pasta>…]``, sem parâmetros e sem codificação: é sobre ele
que a autorização é conferida (``dentro``), nunca sobre o texto digitado. Recusados: outro esquema, credenciais, porta,
link opaco de compartilhamento (``/:f:/s/…``, que não traz o caminho), segmentos ``.``/``..``, barra invertida e
caracteres de controle. Parâmetros de compartilhamento (``d``, ``csf``, ``web``, ``e``…) são descartados.
"""
from __future__ import annotations

import re
import unicodedata
from urllib.parse import parse_qs, quote, unquote, urlsplit

_COMPARTILHAMENTO = re.compile(r"^/:[a-z]:/([a-z])(/.*)?$", re.I)
_CONTROLE = re.compile(r"[\x00-\x1f\x7f\\]")
MAX_URL = 2000


def normalizar(url: str) -> str:
    """URL canônica da pasta (sem parâmetros). ``ValueError`` com o motivo quando o formato não é aceito."""
    bruto = (url or "").strip()
    if len(bruto) > MAX_URL:
        raise ValueError("URL longa demais")
    p = urlsplit(bruto)
    if p.scheme.lower() != "https":
        raise ValueError("use um endereço https://")
    if "@" in p.netloc or p.username or p.password:
        raise ValueError("URL com credenciais embutidas não é aceita")
    try:
        porta = p.port
    except ValueError:
        raise ValueError("endereço inválido") from None
    if porta:
        raise ValueError("URL com porta explícita não é aceita")
    host = (p.hostname or "").lower()
    if not host:
        raise ValueError("endereço sem host")
    caminho = p.path or ""
    m = _COMPARTILHAMENTO.match(caminho)
    if m:
        if m.group(1).lower() != "r" or not m.group(2):
            raise ValueError("link de compartilhamento sem caminho da pasta; informe o endereço da pasta (copie da barra "
                             "de endereços da biblioteca)")
        caminho = m.group(2)
    baixo = caminho.lower()
    if "/forms/" in baixo or "/_layouts/" in baixo:
        q = parse_qs(p.query)
        ids = q.get("id") or q.get("RootFolder") or q.get("rootfolder")
        if ids:
            caminho = ids[0]
        else:
            raise ValueError("endereço de exibição da biblioteca sem a pasta (parâmetro id)")
    caminho = unquote(unquote(caminho)) if "%25" in caminho else unquote(caminho)
    if _CONTROLE.search(caminho):
        raise ValueError("caminho inválido")
    caminho = unicodedata.normalize("NFC", caminho)
    caminho = "/" + "/".join(x for x in caminho.split("/") if x)
    if not caminho.lower().startswith("/sites/"):
        raise ValueError("o endereço não aponta para um site do SharePoint (/sites/…)")
    if any(seg in (".", "..") for seg in caminho.split("/")):
        raise ValueError("caminho inválido")
    return f"https://{host}{caminho}"


def canonica_ou_bruta(url: str) -> str:
    """Para as entradas de CONFIGURAÇÃO: a forma canônica quando possível; senão o texto sem parâmetros e sem barra final."""
    try:
        return normalizar(url)
    except ValueError:
        return (url or "").strip().split("?", 1)[0].rstrip("/")


def dentro(canon: str, prefixo: str) -> bool:
    """A URL canônica é o próprio prefixo autorizado ou está ABAIXO dele (fronteira em ``/``; maiúsculas indiferentes)."""
    c, b = canon.casefold(), canonica_ou_bruta(prefixo).casefold()
    return c == b or c.startswith(b + "/")


def relativo(canon: str, prefixo: str) -> list[str]:
    """Segmentos da URL canônica abaixo do prefixo autorizado (vazio = o próprio prefixo)."""
    b = canonica_ou_bruta(prefixo)
    return [x for x in canon[len(b):].split("/") if x] if dentro(canon, prefixo) else []


def codificada(canon: str) -> str:
    """Forma percent-encoded (como o navegador a exibe) — a que segue para o Graph."""
    p = urlsplit(canon)
    return f"{p.scheme}://{p.netloc}{quote(p.path)}"
