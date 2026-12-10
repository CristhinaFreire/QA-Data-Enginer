"""Navegação nas bibliotecas AUTORIZADAS do SharePoint, um nível por vez (MVP 1.1, decisão D4 de 27/11/2026).

Não pressupõe estrutura de pastas: o analista parte das entradas de ``SHAREPOINT_SITES_PERMITIDOS`` (bibliotecas ou
pastas) e desce pasta a pasta até a que quer vincular ao projeto. Só metadados; nada é baixado.

Controles (repetidos em TODA chamada, porque os ids chegam do navegador):
  * a biblioteca (``driveId``) precisa ser a de uma entrada autorizada, resolvida no Graph nesta mesma chamada;
  * o item precisa ser a própria raiz autorizada ou estar ABAIXO dela (caminho do Graph; sem caminho, sobe pelos pais);
  * só pastas são listadas; arquivos nunca são abertos aqui;
  * sem busca: a aplicação só lê os filhos diretos da pasta pedida (limite ``SHAREPOINT_MAX_ITENS``).
A identidade devolvida para o vínculo é ``driveId:itemId`` (estável); nome, caminho e URL são só exibição.
"""
from __future__ import annotations

from .. import auditoria, configuracao
from ..contratos import IntegracaoErro, avaliar_formato, extensao
from .cliente import ClienteGraph, caminho_item, dentro_da_pasta
from .descoberta import _ancestral


def _raizes(cli: ClienteGraph) -> tuple[list[dict], list[dict]]:
    """(raízes autorizadas resolvidas, falhas). Cada raiz: entrada configurada → driveId, itemId, caminho e nome."""
    raizes, falhas = [], []
    for url in cli.sites:
        try:
            it = cli.resolver(url)
        except IntegracaoErro as e:
            falhas.append({"entrada": url, "codigo": e.codigo,
                           "mensagem": "entrada não resolvida como biblioteca ou pasta (informe no nível de biblioteca): " + str(e)[:200]})
            continue
        drive = (it.get("parentReference") or {}).get("driveId", "")
        if "folder" not in it or not drive or not it.get("id"):
            falhas.append({"entrada": url, "codigo": "entrada", "mensagem": "a entrada não aponta para uma biblioteca ou pasta"})
            continue
        _, caminho = caminho_item(it)
        e_raiz = "root" in it or it["id"] == "root"       # o Graph marca a raiz da biblioteca com a faceta "root"
        if not caminho and not e_raiz:                    # links de compartilhamento podem vir sem parentReference.path
            try:
                atual = cli.item(drive, it["id"])
                _, caminho = caminho_item(atual)
                e_raiz = "root" in atual
            except IntegracaoErro:
                pass                                      # sem caminho e sem faceta: tratada como pasta (conferência pelos pais)
        raizes.append({"entrada": url, "drive_id": drive, "item_id": it["id"], "nome": it.get("name") or url.rsplit("/", 1)[-1],
                       "caminho": "" if e_raiz else caminho, "raiz_da_biblioteca": e_raiz, "web_url": it.get("webUrl") or url})
    return raizes, falhas


def _raiz_de(cli: ClienteGraph, raizes: list[dict], drive_id: str, item: dict) -> dict | None:
    """A raiz autorizada que contém o item (ou ``None``)."""
    for r in raizes:
        if r["drive_id"] != drive_id:
            continue
        if item.get("id") == r["item_id"] or r["raiz_da_biblioteca"]:
            if ((item.get("parentReference") or {}).get("driveId") or drive_id) == drive_id:
                return r
            continue
        pasta = {"drive_id": r["drive_id"], "item_id": r["item_id"], "caminho": r["caminho"]}
        if dentro_da_pasta(item, pasta) if caminho_item(item)[1] and r["caminho"] else _ancestral(cli, item, pasta):
            return r
    return None


def bibliotecas(*, usuario: str = "", cliente: ClienteGraph | None = None) -> dict:
    cli = cliente or ClienteGraph()
    try:
        raizes, falhas = _raizes(cli)
        auditoria.registrar("sharepoint", "navegacao", usuario=usuario, modo=configuracao.modo("sharepoint"), alvo="bibliotecas",
                            resultado="ok" if raizes else "erro", detalhes={"bibliotecas": len(raizes), "falhas": len(falhas)})
        return {"bibliotecas": [{k: r[k] for k in ("drive_id", "item_id", "nome", "caminho", "web_url")} for r in raizes],
                "falhas": falhas, "simulado": cli.simulado, "copia_local": getattr(cli, "copia_local", False),
                "aviso": "Somente as bibliotecas e pastas autorizadas na configuração. Nada é baixado na navegação."}
    finally:
        if cliente is None:
            cli.fechar()


def _publica(p: dict, repetidos: set[str]) -> dict:
    return {"drive_id": p["drive_id"], "item_id": p["item_id"], "nome": p["nome"], "biblioteca": p["biblioteca"],
            "caminho": " / ".join(p["pais"]), "pais": p["pais"], "trilha": p["trilha"], "nivel": p["nivel"],
            "web_url": p["web_url"], "modificado_em": p["modificado_em"], "itens": p["itens"],
            "nome_repetido": p["_nome"] in repetidos}


def _pasta_da_url(cli: ClienteGraph, url: str) -> dict:
    """Endereço de pasta informado no campo de pesquisa: resolvido e reconferido como qualquer outra seleção."""
    it = cli.resolver(url)
    if "folder" not in it:
        raise IntegracaoErro("O endereço informado aponta para um arquivo; informe o endereço da pasta.", "entrada")
    p = validar_pasta((it.get("parentReference") or {}).get("driveId", ""), it.get("id", ""), cliente=cli)
    pais = [x for x in (p["caminho"] or "").split("/") if x][:-1]
    return {"drive_id": p["drive_id"], "item_id": p["item_id"], "nome": p["nome"], "biblioteca": p["raiz"]["nome"],
            "caminho": " / ".join(pais), "pais": pais, "trilha": [], "nivel": len(pais) + 1, "web_url": p["web_url"],
            "modificado_em": it.get("lastModifiedDateTime"), "itens": (it.get("folder") or {}).get("childCount"),
            "nome_repetido": False, "pela_url": True}


def pesquisar_pastas(texto: str, *, usuario: str = "", cliente: ClienteGraph | None = None, atualizar: bool = False) -> dict:
    """Pastas das bibliotecas autorizadas pelo nome, em QUALQUER nível até ``SHAREPOINT_PESQUISA_NIVEIS`` (sem acento, sem
    diferenciar maiúsculas, nome completo ou parcial). Em branco: as pastas do primeiro nível. Um endereço ``https://`` de
    pasta é resolvido diretamente. Não usa a busca do Graph e não percorre a biblioteca a cada pesquisa: consulta o índice
    em memória (``indice_pastas``), montado só com pastas, a partir das entradas autorizadas. A identidade devolvida é
    ``driveId`` + ``itemId``; a seleção é sempre reconferida na origem (``validar_pasta``)."""
    from ..contratos import normalizar_nome
    from . import indice_pastas
    bruto = str(texto or "").strip()
    cli = cliente or ClienteGraph()
    try:
        if bruto.lower().startswith(("https://", "http://")):
            try:
                achada = _pasta_da_url(cli, bruto)
            except IntegracaoErro as e:
                auditoria.registrar("sharepoint", "pesquisa_pastas", usuario=usuario, modo=configuracao.modo("sharepoint"), alvo="endereço",
                                    resultado="bloqueado" if e.codigo == "bloqueado" else "erro", detalhes={"por_url": True, "codigo": e.codigo})
                raise
            auditoria.registrar("sharepoint", "pesquisa_pastas", usuario=usuario, modo=configuracao.modo("sharepoint"), alvo="endereço",
                                detalhes={"por_url": True, "encontradas": 1})
            return {"pastas": [achada], "total": 1, "pastas_lidas": 1, "limite_atingido": False, "falhas": [], "simulado": cli.simulado, "copia_local": getattr(cli, "copia_local", False),
                    "texto": "", "por_url": True, "avisos": list(cli.avisos), "indice": None,
                    "aviso": "Pasta localizada pelo endereço informado, dentro da biblioteca autorizada."}
        palavras = normalizar_nome(bruto[:120]).split()
        raizes, falhas = _raizes(cli)
        indice, do_cache = indice_pastas.obter(cli, raizes, atualizar=atualizar)
        achadas = indice_pastas.pesquisar(indice, palavras)
        nomes = [p["_nome"] for p in achadas]
        repetidos = {n for n in nomes if nomes.count(n) > 1}
        falhas = falhas + indice["falhas"]
        auditoria.registrar("sharepoint", "pesquisa_pastas", usuario=usuario, modo=configuracao.modo("sharepoint"),
                            alvo=f"{len(raizes)} biblioteca(s)",
                            detalhes={"com_texto": bool(palavras), "pastas_lidas": len(indice["pastas"]), "encontradas": len(achadas),
                                      "falhas": len(falhas), "indice_do_cache": do_cache, "chamadas": 0 if do_cache else indice["chamadas"],
                                      "niveis": indice["niveis"]})
        return {"pastas": [_publica(p, repetidos) for p in achadas[:200]], "total": len(achadas), "pastas_lidas": len(indice["pastas"]),
                "limite_atingido": indice["parcial"] or len(achadas) > 200, "falhas": falhas, "simulado": cli.simulado, "copia_local": getattr(cli, "copia_local", False),
                "texto": " ".join(palavras), "por_url": False, "avisos": [],
                "indice": {"montado_em": indice["montado_em"], "do_cache": do_cache, "niveis": indice["niveis"], "pastas": len(indice["pastas"]),
                           "chamadas_na_montagem": indice["chamadas"], "parcial": indice["parcial"], "validade_s": indice_pastas.validade_s()},
                "aviso": (f"Pesquisa pelo nome das pastas até o {indice['niveis']}º nível das bibliotecas autorizadas"
                          + (" (em branco: só o primeiro nível)" if not palavras else "") + ". Para níveis mais profundos, abra a pasta e navegue.")}
    finally:
        if cliente is None:
            cli.fechar()


def validar_pasta(drive_id: str, item_id: str, *, cliente: ClienteGraph) -> dict:
    """Relê a pasta no Graph e confirma que está dentro de uma raiz autorizada. Devolve a identidade para o vínculo."""
    drive_id, item_id = str(drive_id or "").strip(), str(item_id or "").strip()
    if not drive_id or not item_id or len(drive_id) > 200 or len(item_id) > 200:
        raise IntegracaoErro("Informe a biblioteca e a pasta.", "entrada")
    raizes, _ = _raizes(cliente)
    if drive_id not in {r["drive_id"] for r in raizes}:
        raise IntegracaoErro("Biblioteca fora das autorizadas (SHAREPOINT_SITES_PERMITIDOS).", "bloqueado")
    try:
        item = cliente.item(drive_id, item_id)
    except IntegracaoErro as e:
        if e.codigo in ("sem_permissao", "nao_encontrado"):
            raise IntegracaoErro(f"A pasta não está acessível na origem ({e}).", "bloqueado") from e
        raise
    if "folder" not in item:
        raise IntegracaoErro("O item informado não é uma pasta.", "entrada")
    raiz = _raiz_de(cliente, raizes, drive_id, item)
    if raiz is None:
        raise IntegracaoErro("A pasta está fora das bibliotecas e pastas autorizadas.", "bloqueado")
    _, caminho = caminho_item(item)
    return {"drive_id": drive_id, "item_id": item.get("id") or item_id, "nome": item.get("name") or raiz["nome"],
            "caminho": caminho if item.get("id") != "root" else "", "web_url": item.get("webUrl") or raiz["web_url"],
            "biblioteca": raiz["entrada"], "raiz": {k: raiz[k] for k in ("drive_id", "item_id", "nome", "caminho")},
            "e_raiz_autorizada": item.get("id") == raiz["item_id"], "simulado": cliente.simulado, "copia_local": getattr(cliente, "copia_local", False)}


def listar(drive_id: str, item_id: str, *, usuario: str = "", cliente: ClienteGraph | None = None) -> dict:
    """Filhos DIRETOS de uma pasta autorizada: subpastas (navegáveis) e arquivos (só metadados)."""
    cli = cliente or ClienteGraph()
    try:
        try:
            pasta = validar_pasta(drive_id, item_id, cliente=cli)
            filhos = cli.filhos(pasta["drive_id"], pasta["item_id"], cli.cfg.max_itens + 1)
        except IntegracaoErro as e:
            auditoria.registrar("sharepoint", "navegacao", usuario=usuario, modo=configuracao.modo("sharepoint"),
                                alvo=f"{str(drive_id)[:60]}:{str(item_id)[:60]}", resultado="bloqueado" if e.codigo == "bloqueado" else "erro",
                                detalhes={"codigo": e.codigo})
            if e.codigo in ("sem_permissao", "nao_encontrado"):
                raise IntegracaoErro(f"A pasta não pôde ser listada ({e}).", "bloqueado") from e
            raise
        pastas, arquivos = [], []
        for f in filhos[:cli.cfg.max_itens]:
            d = (f.get("parentReference") or {}).get("driveId") or pasta["drive_id"]
            if d != pasta["drive_id"]:
                continue                                    # defesa: nada de outra biblioteca entra na listagem
            base = {"drive_id": d, "item_id": f.get("id"), "nome": f.get("name"), "web_url": f.get("webUrl"),
                    "modificado_em": f.get("lastModifiedDateTime")}
            if "folder" in f:
                pastas.append({**base, "itens": (f.get("folder") or {}).get("childCount")})
            else:
                situacao, motivo, _ = avaliar_formato(f.get("name") or "", f.get("size"), cli.cfg.max_arquivo_bytes)
                hashes = ((f.get("file") or {}).get("hashes") or {})
                arquivos.append({**base, "tamanho": f.get("size"), "extensao": extensao(f.get("name") or ""),
                                 "versao_externa": f.get("eTag") or f.get("cTag") or "",
                                 "hash_origem": {k: hashes[k] for k in ("sha256Hash", "quickXorHash", "sha1Hash") if hashes.get(k)} or None,
                                 "situacao": situacao, "motivo": motivo,
                                 "chave_origem": f"{'sharepoint-simulado' if cli.simulado else 'sharepoint'}:{d}:{f.get('id')}"})
        pastas.sort(key=lambda x: (x["nome"] or "").casefold())
        arquivos.sort(key=lambda x: (x["nome"] or "").casefold())
        auditoria.registrar("sharepoint", "navegacao", usuario=usuario, modo=configuracao.modo("sharepoint"),
                            alvo=f"{pasta['drive_id'][:60]}:{pasta['item_id'][:60]}",
                            detalhes={"pastas": len(pastas), "arquivos": len(arquivos), "baixado": False})
        return {"pasta": pasta, "pastas": pastas, "arquivos": arquivos, "simulado": cli.simulado, "copia_local": getattr(cli, "copia_local", False),
                "limite": cli.cfg.max_itens, "limite_atingido": len(filhos) > cli.cfg.max_itens,
                "aviso": "Somente metadados. O hash informado pela origem é indicativo; a identidade do conteúdo é o SHA-256 "
                         "calculado quando o arquivo é obtido."}
    finally:
        if cliente is None:
            cli.fechar()
