"""SharePoint pela CÓPIA LOCAL sincronizada pelo OneDrive (``SHAREPOINT_MODO=onedrive``) — somente leitura.

Autorizado pela responsável em 04/12/2026 como alternativa ao Microsoft Graph. A biblioteca corporativa é sincronizada pelo
cliente OneDrive numa pasta do servidor; este módulo responde, a partir dessa pasta, às MESMAS consultas que o
``ClienteGraph`` faz ao Graph (``/shares/{u!…}/driveItem``, ``/drives/{d}/items/{i}`` e ``…/children``). Com isso, pesquisa,
similaridade, navegação, descoberta, vínculo, importação, versões e auditoria são os componentes já homologados, sem alteração.

Garantias (testadas em ``tests/test_sharepoint_onedrive.py``):
  * SOMENTE LEITURA: o módulo só lista diretórios e abre arquivos para leitura; nunca cria, altera, renomeia ou apaga;
  * RAIZ ÚNICA: todo caminho é reconstruído nível a nível a partir da raiz configurada, comparando nomes com o que o próprio
    diretório lista — nunca se concatena texto recebido a um caminho. ``..``, ``.``, barras, unidade, fluxo alternativo
    (``:``), nomes de dispositivo e caracteres de controle são recusados;
  * SEM LINKS: junction, link simbólico e qualquer ponto de reanálise que não seja o marcador de ARQUIVO EM NUVEM do
    Windows são recusados (não aparecem nas listagens e não são atravessados). O arquivo sob demanda do OneDrive é legítimo;
  * o caminho final é reconferido (``realpath``) contra a raiz;
  * arquivo só na nuvem: a leitura pede o download ao OneDrive; antes dela confere o limite por arquivo e a reserva de
    disco; se o OneDrive não estiver disponível, erro específico — nunca conteúdo parcial;
  * a aplicação NÃO sabe se a cópia está atualizada: informa só a última alteração local observada, nunca "atualizado".

Identidade dos itens: não há identificador permanente como no Graph. O ``id`` é o caminho relativo codificado; pasta
renomeada ou movida na origem deixa de ser encontrada (o vínculo é sinalizado e precisa ser refeito). A versão (``eTag``)
é ``tamanho:data de modificação``; o SHA-256 do conteúdo é calculado na importação, como para qualquer artefato.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import stat
import threading
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

import httpx

from ..contratos import IntegracaoErro
from . import enderecos

HOST = "onedrive.local.invalid"          # nunca sai do processo: o transporte responde em memória
DRIVE = "onedrive-local"
ROTULO = "SharePoint — cópia local sincronizada pelo OneDrive"
AVISO_ATUALIZACAO = ("Cópia local sincronizada pelo OneDrive: a aplicação não tem como confirmar se ela está atualizada em "
                     "relação ao SharePoint.")
MAX_FILHOS = 5000
MENSAGENS = {
    "nao_encontrado": "Item não encontrado na cópia local sincronizada pelo OneDrive: pode ter sido renomeado, movido ou excluído "
                      "na origem, ou ainda não ter sido sincronizado.",
    "sem_permissao": "Sem permissão de leitura neste item da cópia local sincronizada pelo OneDrive.",
    "indisponivel": "A cópia local sincronizada pelo OneDrive não está acessível para a aplicação agora.",
}
_ATR_OCULTO, _ATR_SISTEMA = 0x2, 0x4
_ATR_SO_NA_NUVEM = 0x1000 | 0x40000 | 0x400000      # OFFLINE | RECALL_ON_OPEN | RECALL_ON_DATA_ACCESS
_MASCARA_NUVEM, _TAG_NUVEM = 0xFFFF0FFF, 0x9000001A  # IO_REPARSE_TAG_CLOUD e variantes (CLOUD_1 … CLOUD_F)
_PROIBIDOS = set('\\/:*?"<>|')
_DISPOSITIVOS = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
_ERROS_NUVEM = set(range(358, 405)) | {426}          # família ERROR_CLOUD_FILE_* (362 = provedor não está em execução)


# ------------------------------------------------------------------ nomes e identificadores
def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def segmento_valido(seg: str) -> bool:
    if not seg or seg in (".", "..") or len(seg) > 255 or seg != seg.strip() or seg.endswith("."):
        return False
    if any(c in _PROIBIDOS or ord(c) < 32 or ord(c) == 127 for c in seg):
        return False
    return seg.split(".", 1)[0].upper() not in _DISPOSITIVOS


def id_de(rel: str) -> str:
    return "root" if not rel else "p" + base64.urlsafe_b64encode(_nfc(rel).encode("utf-8")).decode().rstrip("=")


def rel_de(item_id: str) -> list[str]:
    """Segmentos do caminho relativo de um ``id``. Qualquer coisa fora do formato → não encontrado (nunca um caminho)."""
    if item_id == "root":
        return []
    if not item_id.startswith("p") or len(item_id) > 4000:
        raise IntegracaoErro("Item não encontrado na cópia local.", "nao_encontrado")
    try:
        s = item_id[1:]
        rel = base64.urlsafe_b64decode(s + "=" * (-len(s) % 4)).decode("utf-8")
    except (ValueError, UnicodeDecodeError) as e:
        raise IntegracaoErro("Item não encontrado na cópia local.", "nao_encontrado") from e
    segs = rel.split("/")
    if not segs or len(segs) > 40 or not all(segmento_valido(x) for x in segs):
        raise IntegracaoErro("Item não encontrado na cópia local.", "nao_encontrado")
    return segs


# ------------------------------------------------------------------ pontos de reanálise
def _e_link(entrada_ou_caminho, st: os.stat_result) -> bool:
    """True para junction, link simbólico ou outro ponto de reanálise que NÃO seja arquivo em nuvem."""
    try:
        if entrada_ou_caminho.is_symlink():
            return True
        ej = getattr(entrada_ou_caminho, "is_junction", None)
        if ej is not None and ej():
            return True
    except OSError:
        return True
    if stat.S_ISLNK(st.st_mode):
        return True
    tag = getattr(st, "st_reparse_tag", 0)
    if tag and (tag & _MASCARA_NUVEM) != _TAG_NUVEM:
        return True
    return False                # sem tag visível: é o marcador de arquivo em nuvem, que o Windows apresenta como item comum


def so_na_nuvem(st: os.stat_result) -> bool:
    return bool(getattr(st, "st_file_attributes", 0) & _ATR_SO_NA_NUVEM)


def _visivel(nome: str, st: os.stat_result) -> bool:
    atr = getattr(st, "st_file_attributes", 0)
    return not (atr & (_ATR_OCULTO | _ATR_SISTEMA)) and not nome.startswith("~$") and nome.lower() != "desktop.ini"


# ------------------------------------------------------------------ raiz e localização
def raiz(cfg) -> Path:
    bruto = (cfg.diretorio_local or "").strip()
    p = Path(bruto)
    if not bruto or not p.is_absolute() or bruto.startswith("\\\\"):
        raise IntegracaoErro("SHAREPOINT_DIRETORIO_LOCAL: informe o caminho absoluto, em disco local, da pasta sincronizada.", "configuracao")
    try:
        st = os.lstat(p)
    except OSError as e:
        raise IntegracaoErro("A pasta sincronizada pelo OneDrive não está acessível para a aplicação "
                             f"({type(e).__name__}). Confira o caminho configurado e a permissão de leitura do serviço.", "indisponivel") from e
    if not stat.S_ISDIR(st.st_mode) or _e_link(p, st):
        raise IntegracaoErro("SHAREPOINT_DIRETORIO_LOCAL não é uma pasta comum (junction ou link não são aceitos).", "configuracao")
    return p


def biblioteca(cfg) -> str:
    return enderecos.canonica_ou_bruta(cfg.url_biblioteca)


def _listar(pasta: Path) -> tuple[list[tuple[os.DirEntry, os.stat_result]], int]:
    """(entradas visíveis e legítimas, quantidade de links ignorados). Não abre nenhum arquivo."""
    itens, links = [], 0
    try:
        with os.scandir(pasta) as it:
            for d in it:
                try:
                    st = d.stat(follow_symlinks=False)
                except OSError:
                    continue
                if _e_link(d, st):
                    links += 1
                    continue
                if _visivel(d.name, st) and segmento_valido(d.name):
                    itens.append((d, st))
                if len(itens) >= MAX_FILHOS:
                    break
    except PermissionError as e:
        raise IntegracaoErro("Sem permissão de leitura nesta pasta da cópia local.", "sem_permissao") from e
    except FileNotFoundError as e:
        raise IntegracaoErro("Pasta não encontrada na cópia local (renomeada ou movida na origem?).", "nao_encontrado") from e
    except OSError as e:
        raise _erro_os(e, "listar a pasta") from e
    itens.sort(key=lambda x: _nfc(x[0].name).casefold())
    return itens, links


def localizar(cfg, segs: list[str]) -> tuple[Path, os.stat_result, str]:
    """(caminho real, stat, caminho relativo com os nomes REAIS) — descendo da raiz, um nível por vez, só por nomes que o
    próprio diretório lista. Não encontrado, link no caminho ou saída da raiz → ``nao_encontrado``."""
    r = raiz(cfg)
    atual, st, reais = r, os.lstat(r), []
    for i, seg in enumerate(segs):
        if not segmento_valido(seg) or not stat.S_ISDIR(st.st_mode):
            raise IntegracaoErro("Item não encontrado na cópia local.", "nao_encontrado")
        alvo = _nfc(seg).casefold()
        achado = next(((d, s) for d, s in _listar(atual)[0] if _nfc(d.name).casefold() == alvo), None)
        if achado is None:
            raise IntegracaoErro("Item não encontrado na cópia local (renomeado ou movido na origem, ou ainda não sincronizado).", "nao_encontrado")
        atual, st = Path(achado[0].path), achado[1]
        reais.append(achado[0].name)
    real, base = os.path.realpath(atual), os.path.realpath(r)
    if not (real == base or real.casefold().startswith(base.casefold() + os.sep)):
        raise IntegracaoErro("Item fora da biblioteca autorizada.", "bloqueado")
    return atual, st, "/".join(reais)


# ------------------------------------------------------------------ driveItem (formato do Graph)
def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _item(cfg, caminho: Path, st: os.stat_result, rel: str, *, contar: bool = True) -> dict:
    bib = biblioteca(cfg)
    if not rel:
        return {"id": "root", "name": bib.rsplit("/", 1)[-1], "root": {}, "folder": {"childCount": len(_listar(caminho)[0])},
                "parentReference": {"driveId": DRIVE}, "webUrl": bib, "lastModifiedDateTime": _iso(st.st_mtime)}
    pai = rel.rsplit("/", 1)[0] if "/" in rel else ""
    base = {"id": id_de(rel), "name": rel.rsplit("/", 1)[-1],
            "parentReference": {"driveId": DRIVE, "id": id_de(pai), "path": f"/drives/{DRIVE}/root:" + (f"/{pai}" if pai else "")},
            "webUrl": f"{bib}/{rel}", "lastModifiedDateTime": _iso(st.st_mtime)}
    if stat.S_ISDIR(st.st_mode):
        n = None
        if contar:
            try:
                n = len(_listar(caminho)[0])
            except IntegracaoErro:
                n = None
        base["folder"] = {"childCount": n}
        base["eTag"] = f'"local:pasta:{int(st.st_mtime)}"'
    else:
        versao = f'"local:{st.st_size}:{st.st_mtime_ns}"'
        base.update({"size": st.st_size, "eTag": versao, "cTag": versao,
                     "file": {"mimeType": "application/octet-stream", "hashes": {},
                              "copiaLocal": {"disponivel_localmente": not so_na_nuvem(st)}}})
    return base


# ------------------------------------------------------------------ transporte (mesmas consultas do Graph)
def _json(d, status=200):
    return httpx.Response(status, content=json.dumps(d).encode(), headers={"Content-Type": "application/json"})


_STATUS = {"nao_encontrado": 404, "sem_permissao": 403, "bloqueado": 403, "indisponivel": 503, "configuracao": 503}


def transporte(cfg) -> httpx.MockTransport:
    def responder(req: httpx.Request) -> httpx.Response:
        if req.method != "GET":
            return httpx.Response(405)
        partes = [unquote(x) for x in urlsplit(str(req.url)).path.split("/") if x]
        try:
            if partes[:2] == ["v1.0", "shares"] and len(partes) == 4 and partes[3] == "driveItem":
                s = partes[2][2:] if partes[2].startswith("u!") else ""
                try:
                    canon = enderecos.normalizar(base64.urlsafe_b64decode(s + "=" * (-len(s) % 4)).decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    return _json({"error": {"code": "itemNotFound"}}, 404)
                bib = biblioteca(cfg)
                if not enderecos.dentro(canon, bib):
                    return _json({"error": {"code": "itemNotFound"}}, 404)
                caminho, st, rel = localizar(cfg, enderecos.relativo(canon, bib))
                return _json(_item(cfg, caminho, st, rel))
            if partes[:2] == ["v1.0", "drives"] and len(partes) in (5, 6) and partes[2] == DRIVE and partes[3] == "items":
                caminho, st, rel = localizar(cfg, rel_de(partes[4]))
                if len(partes) == 5:
                    return _json(_item(cfg, caminho, st, rel))
                if partes[5] == "children":
                    if not stat.S_ISDIR(st.st_mode):
                        return _json({"error": {"code": "itemNotFound"}}, 404)
                    filhos = [_item(cfg, Path(d.path), s, f"{rel}/{d.name}" if rel else d.name) for d, s in _listar(caminho)[0]]
                    return _json({"value": filhos})
                return _json({"error": {"code": "notSupported"}}, 400)      # o conteúdo é lido por ``ler`` (nunca por HTTP)
        except IntegracaoErro as e:
            return _json({"error": {"code": e.codigo, "message": str(e)}}, _STATUS.get(e.codigo, 404))
        return _json({"error": {"code": "itemNotFound"}}, 404)
    return httpx.MockTransport(responder)


# ------------------------------------------------------------------ conteúdo
def _erro_os(e: OSError, acao: str) -> IntegracaoErro:
    cod = getattr(e, "winerror", None)
    if cod in _ERROS_NUVEM:
        return IntegracaoErro(f"Não foi possível {acao}: o arquivo está somente na nuvem e o OneDrive não está disponível neste "
                              f"servidor agora (erro {cod} do Windows). A sincronização depende da sessão em que o OneDrive está "
                              "conectado. Nada foi importado.", "indisponivel")
    if isinstance(e, PermissionError) or cod == 5:
        return IntegracaoErro(f"Não foi possível {acao}: sem permissão de leitura na cópia local.", "sem_permissao")
    if isinstance(e, FileNotFoundError):
        return IntegracaoErro(f"Não foi possível {acao}: o item não existe mais na cópia local (renomeado, movido ou excluído na origem).", "nao_encontrado")
    return IntegracaoErro(f"Não foi possível {acao} na cópia local ({type(e).__name__}{f', erro {cod}' if cod else ''}).", "indisponivel")


def ler(cfg, item_id: str, max_bytes: int) -> bytes:
    """Conteúdo de um arquivo da cópia local. Arquivo só na nuvem: o Windows pede o download ao OneDrive durante a leitura."""
    caminho, st, rel = localizar(cfg, rel_de(item_id))
    if not stat.S_ISREG(st.st_mode):
        raise IntegracaoErro("O item informado não é um arquivo.", "entrada")
    if st.st_size > max_bytes:
        raise IntegracaoErro(f"Arquivo com {st.st_size // 1048576} MB excede o limite.", "acima_do_limite")
    nuvem = so_na_nuvem(st)
    if nuvem:
        livre = shutil.disk_usage(raiz(cfg)).free
        if livre - st.st_size < cfg.reserva_disco_mb * 1048576:
            raise IntegracaoErro(f"Download sob demanda recusado: o disco da cópia local ficaria com menos de {cfg.reserva_disco_mb} MB "
                                 f"livres (há {livre // 1048576} MB). Nada foi baixado.", "indisponivel")
    caixa: dict = {}

    def trabalho():
        try:
            with open(caminho, "rb") as f:                       # único ponto de abertura de arquivo do módulo: leitura
                caixa["dados"] = f.read(max_bytes + 1)
        except OSError as e:
            caixa["erro"] = e

    t = threading.Thread(target=trabalho, daemon=True, name="onedrive-leitura")
    t.start()
    t.join(cfg.timeout_download_s if nuvem else max(cfg.timeout_s, 30))
    if t.is_alive():
        raise IntegracaoErro(f"O download sob demanda de “{rel.rsplit('/', 1)[-1]}” não terminou em {cfg.timeout_download_s} s. "
                             "O OneDrive pode estar indisponível ou lento; tente de novo. Nada foi importado.", "indisponivel")
    if "erro" in caixa:
        raise _erro_os(caixa["erro"], f"ler “{rel.rsplit('/', 1)[-1]}”")
    dados = caixa["dados"]
    if len(dados) > max_bytes:
        raise IntegracaoErro("Leitura interrompida: arquivo excede o limite.", "acima_do_limite")
    if len(dados) != st.st_size:
        raise IntegracaoErro("O arquivo mudou durante a leitura (sincronização em andamento); tente de novo. Nada foi importado.", "indisponivel")
    return dados


# ------------------------------------------------------------------ estado e autoteste
def ultima_alteracao_observada(cfg) -> str | None:
    """Data de modificação mais recente entre a raiz e os itens do primeiro nível. É um INDÍCIO, não prova de atualização."""
    try:
        r = raiz(cfg)
        return _iso(max([os.lstat(r).st_mtime] + [s.st_mtime for _, s in _listar(r)[0]]))
    except (IntegracaoErro, OSError):
        return None


def aviso(cfg) -> str:
    ult = ultima_alteracao_observada(cfg)
    return AVISO_ATUALIZACAO + (f" Última alteração local observada: {ult}." if ult else "")


def autoteste(cfg, *, max_itens: int = 400, max_teste_bytes: int = 1048576) -> dict:
    """Executado pelo PRÓPRIO processo da aplicação (botão Testar): prova o que a conta do serviço consegue ler. Lê no máximo
    um arquivo já disponível e um arquivo só na nuvem (este é baixado sob demanda), ambos pequenos; não grava nada."""
    r = raiz(cfg)
    primeiro, links = _listar(r)
    det = {"provedor": ROTULO, "biblioteca": biblioteca(cfg), "raiz_legivel": True,
           "itens_no_primeiro_nivel": len(primeiro), "links_ignorados_no_primeiro_nivel": links,
           "ultima_alteracao_local_observada": ultima_alteracao_observada(cfg), "atualizacao_confirmada": False,
           "disco_livre_mb": shutil.disk_usage(r).free // 1048576, "reserva_disco_mb": cfg.reserva_disco_mb,
           "leitura_arquivo_local": "nenhum arquivo pequeno encontrado para o teste",
           "leitura_arquivo_so_na_nuvem": "nenhum arquivo pequeno só na nuvem encontrado para o teste"}
    local = nuvem = None
    vistos, fila = 0, [(r, "")]
    while fila and vistos < max_itens and (local is None or nuvem is None):
        pasta, rel = fila.pop(0)
        try:
            itens, _ = _listar(pasta)
        except IntegracaoErro:
            continue
        for d, s in itens:
            vistos += 1
            sub = f"{rel}/{d.name}" if rel else d.name
            if stat.S_ISDIR(s.st_mode):
                fila.append((Path(d.path), sub))
            elif 0 < s.st_size <= max_teste_bytes:
                if so_na_nuvem(s) and nuvem is None:
                    nuvem = sub
                elif not so_na_nuvem(s) and local is None:
                    local = sub
    for chave, alvo in (("leitura_arquivo_local", local), ("leitura_arquivo_so_na_nuvem", nuvem)):
        if alvo:
            try:
                n = len(ler(cfg, id_de(alvo), max_teste_bytes))
                det[chave] = f"ok ({n} bytes lidos)"
            except IntegracaoErro as e:
                det[chave] = f"falhou: {e}"
    det["sites"] = [{"site": biblioteca(cfg), "nome": ROTULO}]
    return det
