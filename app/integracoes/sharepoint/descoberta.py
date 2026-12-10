"""Descoberta de documentos no SharePoint (somente metadados) e download dos itens SELECIONADOS."""
from __future__ import annotations

import re

from ..contratos import Candidato, IntegracaoErro, avaliar_formato, confianca, extensao, semelhanca
from .cliente import ClienteGraph, caminho_item, dentro_da_pasta

CONVENCAO = re.compile(r"^\s*(QA Local|SESI|SENAI|IEL|CIERGS)\s*-\s*(.+)$", re.I)
MOTIVO_ZIP_ADIADO = ("pacote ZIP: extração adiada nesta versão; se incluído, o arquivo original é preservado, "
                     "sem análise pelos agentes de QA")


def correspondencia_pasta(nome_pasta: str, nome_projeto: str, entidade: str = "") -> dict:
    """Por que a pasta foi associada ao projeto (convenção 'ENTIDADE - Nome')."""
    m = CONVENCAO.match(nome_pasta or "")
    ent_pasta, nome = (m.group(1).upper(), m.group(2)) if m else ("", nome_pasta)
    sc = semelhanca(nome, nome_projeto) if nome_projeto else 0.0
    sc = max(sc, semelhanca(nome_pasta, nome_projeto) if nome_projeto else 0.0)
    partes = [f"pasta “{nome_pasta}”"]
    if m:
        partes.append(f"segue a convenção ENTIDADE - Nome (entidade {ent_pasta})")
    else:
        partes.append("não segue a convenção ENTIDADE - Nome")
    if nome_projeto:
        partes.append(f"semelhança com o projeto informado “{nome_projeto}”: {sc:.0%}")
    if entidade and ent_pasta and entidade.upper() != ent_pasta:
        partes.append(f"entidade da pasta ({ent_pasta}) difere da informada ({entidade.upper()})")
        sc = min(sc, 0.49)
    return {"criterio": "pasta informada pelo usuário", "evidencia": "; ".join(partes),
            "confianca": confianca(sc) if nome_projeto else "media", "semelhanca": sc}


def descobrir(url: str, *, nome_projeto: str = "", entidade: str = "", cliente: ClienteGraph | None = None,
              vinculo: dict | None = None, fonte_projeto: dict | None = None) -> dict:
    """``vinculo`` (v0.8.0): pasta resolvida a partir do projeto JIRA (``jira.vinculo``). Nesse modo a correspondência
    é o próprio vínculo (nunca semelhança de nomes) e a pasta resolvida precisa ser a mesma do vínculo.
    ``fonte_projeto`` (MVP 1.1): pasta VINCULADA a um projeto do QA (``app.fontes``), identificada por ``drive_id`` e
    ``item_id``. A pasta é relida e reconferida contra as bibliotecas autorizadas; a correspondência é o próprio vínculo."""
    cli = cliente or ClienteGraph()
    if fonte_projeto:
        from . import navegacao
        pasta = navegacao.validar_pasta(fonte_projeto["drive_id"], fonte_projeto["item_id"], cliente=cli)
        raiz = cli.item(pasta["drive_id"], pasta["item_id"])
        url = raiz.get("webUrl") or pasta["web_url"]
    else:
        raiz = cli.resolver(url)
    if "folder" not in raiz:
        raise IntegracaoErro("A URL informada aponta para um arquivo; informe a pasta ou biblioteca do projeto.", "entrada")
    drive = (raiz.get("parentReference") or {}).get("driveId", "")
    _, caminho_raiz = caminho_item(raiz)
    if not caminho_raiz and raiz.get("id"):           # links de compartilhamento podem vir sem parentReference.path
        _, caminho_raiz = caminho_item(cli.item(drive, raiz["id"]))
    pasta_raiz = {"drive_id": drive, "item_id": raiz.get("id"), "caminho": caminho_raiz, "web_url": raiz.get("webUrl") or url}
    if vinculo:
        if (vinculo.get("pasta") or {}).get("item_id") != raiz.get("id") or (vinculo.get("pasta") or {}).get("drive_id") != drive:
            raise IntegracaoErro("A pasta resolvida não corresponde ao vínculo do projeto JIRA; descubra novamente.", "bloqueado")
        corr = {"criterio": "vínculo do projeto JIRA", "confianca": "alta",
                "evidencia": f"pasta vinculada ao projeto JIRA {vinculo.get('projeto_chave')} (id {vinculo.get('projeto_id')}) "
                             f"— fonte: {vinculo.get('fonte_texto') or vinculo.get('fonte')}"}
    elif fonte_projeto:
        corr = {"criterio": "pasta vinculada ao projeto", "confianca": "alta",
                "evidencia": f"vínculo confirmado por {fonte_projeto.get('confirmado_por') or 'usuário'} em "
                             f"{str(fonte_projeto.get('confirmado_em') or '')[:10]} (fonte nº {fonte_projeto.get('fonte_id')})"}
    else:
        corr = correspondencia_pasta(raiz.get("name", ""), nome_projeto, entidade)
    pre = "sharepoint-simulado" if cli.simulado else "sharepoint"
    avisos, candidatos = list(getattr(cli, "avisos", [])), []
    if corr["confianca"] == "baixa":
        avisos.append("Correspondência fraca entre a pasta e o projeto informado: confira antes de selecionar.")
    fila = [(raiz["id"], "", 0)]
    limite, prof_max = cli.cfg.max_itens, cli.cfg.profundidade
    while fila:
        item_id, rel, prof = fila.pop(0)
        try:
            filhos = cli.filhos(drive, item_id, limite - len(candidatos) + 1)
        except IntegracaoErro as e:
            if e.codigo in ("sem_permissao", "nao_encontrado"):
                candidatos.append(Candidato(id="", fonte="sharepoint", tipo_item="pasta", id_externo=item_id, chave_origem="",
                                            nome=rel.rsplit("/", 1)[-1] or raiz.get("name", ""), caminho=f"sharepoint/{rel}",
                                            situacao="sem_permissao", motivo=f"pasta não listada: {e}", sugestao="excluir",
                                            correspondencia=corr, simulado=cli.simulado))
                continue
            raise
        for f in filhos:
            caminho = f"{rel}/{f['name']}" if rel else f["name"]
            if "folder" in f:
                if prof < prof_max:
                    fila.append((f["id"], caminho, prof + 1))
                else:
                    avisos.append(f"Subpasta “{caminho}” não percorrida (profundidade máxima {prof_max}).")
                continue
            if len(candidatos) >= limite:
                avisos.append(f"Limite de {limite} arquivos por descoberta atingido; refine a pasta informada.")
                fila = []
                break
            situacao, motivo, sugestao = avaliar_formato(f["name"], f.get("size"), cli.cfg.max_arquivo_bytes)
            if extensao(f["name"]) == ".zip" and situacao == "disponivel":
                # ZIP está em SUPORTADAS (fluxo do JIRA, preservado), mas não há extrator: sem análise nesta versão (adiado)
                situacao, motivo, sugestao = "nao_suportado", MOTIVO_ZIP_ADIADO, "excluir"
            d = (f.get("parentReference") or {}).get("driveId") or drive
            candidatos.append(Candidato(
                id="", fonte="sharepoint", tipo_item="arquivo", id_externo=f"{d}:{f['id']}", chave_origem=f"{pre}:{d}:{f['id']}",
                nome=f["name"], caminho=f"sharepoint/{caminho}", url_web=f.get("webUrl", ""), tamanho=f.get("size"),
                versao_externa=f.get("eTag") or f.get("cTag") or "", modificado_em=f.get("lastModifiedDateTime"),
                extensao=extensao(f["name"]), situacao=situacao, motivo=motivo, sugestao=sugestao, correspondencia=corr,
                metadados={"drive_id": d, "item_id": f["id"], "pasta": rel, "pasta_raiz": pasta_raiz}, simulado=cli.simulado))
    for n, c in enumerate(candidatos, start=1):
        c.id = f"s{n}"
    return {"fonte": "sharepoint", "referencia": raiz.get("webUrl") or url, "simulado": cli.simulado, "copia_local": getattr(cli, "copia_local", False), "candidatos": candidatos,
            "avisos": avisos, "pasta": raiz.get("name"), "correspondencia": corr, "pasta_raiz": pasta_raiz}


def _ancestral(cli: ClienteGraph, item: dict, raiz: dict, max_niveis: int = 12) -> bool:
    """Sem ``parentReference.path``: sobe pelos ids dos pais até achar a pasta (ou esgotar os níveis)."""
    atual = item
    for _ in range(max_niveis):
        ref = atual.get("parentReference") or {}
        if ref.get("driveId") != raiz.get("drive_id") or not ref.get("id"):
            return False
        if ref["id"] == raiz.get("item_id"):
            return True
        atual = cli.item(ref["driveId"], ref["id"])
    return False


def item_atual(cand: dict, cli: ClienteGraph, contexto: str) -> dict:
    """Relê o item no Graph e confere permissão e LOCALIZAÇÃO: ele precisa continuar dentro da pasta descoberta
    (a pasta vinculada ao projeto, no fluxo JIRA). Devolve o driveItem atual."""
    m = cand.get("metadados") or {}
    try:
        atual = cli.item(m["drive_id"], m["item_id"])
    except IntegracaoErro as e:
        if e.codigo in ("sem_permissao", "nao_encontrado"):
            raise IntegracaoErro(f"{contexto}: “{cand.get('nome')}” não está mais acessível na origem ({e}).", "bloqueado") from e
        raise
    if "folder" in atual:
        raise IntegracaoErro(f"{contexto}: o item “{cand.get('nome')}” não é um arquivo.", "bloqueado")
    raiz = m.get("pasta_raiz")
    if raiz and not (dentro_da_pasta(atual, raiz) if caminho_item(atual)[1] and raiz.get("caminho") else _ancestral(cli, atual, raiz)):
        raise IntegracaoErro(f"{contexto}: “{cand.get('nome')}” não está mais dentro da pasta "
                             f"“{raiz.get('caminho')}” (foi movido ou a pasta mudou).", "bloqueado")
    return atual


def obter_conteudo(cand: dict, cliente: ClienteGraph | None = None) -> tuple[bytes, dict]:
    """(conteúdo, versão atual). Relê os metadados para registrar o eTag do que foi efetivamente baixado."""
    cli = cliente or ClienteGraph()
    m = cand.get("metadados") or {}
    atual = item_atual(cand, cli, f"Download de “{cand.get('nome')}”")
    if atual.get("size") and atual["size"] > cli.cfg.max_arquivo_bytes:
        raise IntegracaoErro(f"“{cand['nome']}” excede o limite por arquivo.", "acima_do_limite")
    dados = cli.baixar(m["drive_id"], m["item_id"], cli.cfg.max_arquivo_bytes)
    return dados, {"versao_externa": atual.get("eTag") or cand.get("versao_externa", ""),
                   "modificado_em": atual.get("lastModifiedDateTime") or cand.get("modificado_em"),
                   "url_web": atual.get("webUrl") or cand.get("url_web", "")}


# ------------------------------------------------------------------ revalidação na confirmação (v0.8.0)
def revalidar_origens(origens: list[dict], *, usuario: str = "", cliente: ClienteGraph | None = None) -> list[dict]:
    """Relê cada arquivo do SharePoint marcado para importar: continua acessível (permissão), continua DENTRO da pasta
    descoberta (localização) e tem a MESMA versão (eTag) baixada para a revisão. Devolve ``[{caminho, motivo}]`` das
    recusas; falha de comunicação propaga ``IntegracaoErro`` (a confirmação é recusada sem gravar nada)."""
    from .. import auditoria, configuracao
    if not origens:
        return []
    cli = cliente or ClienteGraph()
    falhas: list[dict] = []
    try:
        for o in origens:
            sp = dict(o.get("sharepoint") or {})
            if not sp.get("item_id"):                      # sessões anteriores: identidade na chave "sharepoint:{drive}:{item}"
                partes = (o.get("chave_origem") or "").split(":")
                if len(partes) >= 3:
                    sp.update({"drive_id": partes[-2], "item_id": partes[-1]})
            caminho = o.get("caminho_externo") or o.get("chave_origem")
            if not sp.get("item_id"):
                falhas.append({"caminho": caminho, "motivo": "item sem identificação no SharePoint; descubra novamente"})
                continue
            cand = {"nome": caminho, "metadados": {"drive_id": sp.get("drive_id"), "item_id": sp["item_id"],
                                                   "pasta_raiz": sp.get("pasta_raiz")}}
            try:
                atual = item_atual(cand, cli, "Confirmação")
            except IntegracaoErro as e:
                if e.codigo not in ("bloqueado", "sem_permissao", "nao_encontrado"):
                    raise
                falhas.append({"caminho": caminho, "motivo": str(e)})
                continue
            versao = atual.get("eTag") or atual.get("cTag") or ""
            if o.get("versao_externa") and versao != o["versao_externa"]:
                falhas.append({"caminho": caminho, "motivo": "o arquivo foi alterado na origem desde a revisão (nova versão); "
                                                            "descubra novamente para revisar a versão atual"})
        auditoria.registrar("sharepoint", "revalidacao_confirmacao", usuario=usuario, modo=configuracao.modo("sharepoint"),
                            resultado="ok" if not falhas else "bloqueado", alvo=f"{len(origens)} arquivo(s)",
                            detalhes={"arquivos": len(origens), "recusados": len(falhas)})
    finally:
        if cliente is None:
            cli.fechar()
    return falhas
