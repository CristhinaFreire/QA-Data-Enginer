"""Descoberta em fontes remotas (JIRA, SharePoint ou ambos) e passagem para a importação assistida.

Fluxo: descobrir (só metadados; resultado guardado em arquivo temporário, sem tocar no banco) → o usuário
seleciona → baixar SOMENTE os selecionados → criar a sessão de importação da 0.6.0 (prévia, revisão humana
obrigatória, confirmação). Nada é selecionado nem criado automaticamente.
A descoberta fica em ``data/integracoes/descobertas/<id>.json`` por 24 h; o cliente envia apenas IDs dos
candidatos, nunca URLs (evita que a interface direcione downloads para endereços arbitrários).
"""
from __future__ import annotations

import json
import os
import time
import unicodedata
import uuid
from pathlib import Path

from sqlalchemy.orm import Session

from ..config import BASE_DIR
from ..importacao import servico
from ..importacao.pacote import Limites
from . import auditoria, configuracao
from .contratos import IntegracaoErro
from .jira import descoberta as jira_desc
from .sharepoint import descoberta as sp_desc

VALIDADE_S = 24 * 3600


def _pasta() -> Path:
    p = Path(os.getenv("INTEGRACOES_DIR", str(BASE_DIR / "data" / "integracoes"))) / "descobertas"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _limpar_antigas() -> None:
    limite = time.time() - VALIDADE_S
    for f in _pasta().glob("*.json"):
        try:
            if f.stat().st_mtime < limite:
                f.unlink()
        except OSError:
            pass


FINALIDADES = {"contexto": "Contexto", "qa_tecnico": "QA técnico", "documentacao": "Documentação"}


def descobrir(*, jira: str = "", sharepoint: str = "", nome_projeto: str = "", entidade: str = "", usuario: str = "",
              vinculo: dict | None = None, projeto_jira: dict | None = None, avisos_iniciais: list[str] | None = None,
              exigir_fonte: bool = True, fonte_projeto: dict | None = None, vinculo_jira: dict | None = None) -> dict:
    """``vinculo``/``projeto_jira`` (v0.8.0): descoberta a partir de um projeto JIRA aprovado — a pasta do SharePoint
    vem do vínculo resolvido no servidor (``jira.vinculo``), nunca de texto livre.
    ``fonte_projeto`` (MVP 1.1): pasta vinculada a um projeto do QA, identificada por driveId e itemId (``app.fontes``)."""
    if not (jira or sharepoint) and exigir_fonte:
        raise IntegracaoErro("Informe uma referência JIRA e/ou uma URL do SharePoint.", "entrada")
    _limpar_antigas()
    fontes, erros, candidatos, avisos = {}, {}, [], list(avisos_iniciais or [])
    tarefas = [("jira", jira, lambda: jira_desc.descobrir(jira, nome_projeto=nome_projeto, usuario=usuario, vinculo=vinculo_jira)),
               ("sharepoint", sharepoint, lambda: sp_desc.descobrir(sharepoint, nome_projeto=nome_projeto, entidade=entidade,
                                                                    vinculo=vinculo, fonte_projeto=fonte_projeto))]
    for nome, ref, fn in tarefas:
        if not ref:
            continue
        try:
            with auditoria.operacao(nome, "descoberta", modo=configuracao.modo(nome), usuario=usuario, alvo=ref[:200]) as det:
                r = fn()
                det.update({"candidatos": len(r["candidatos"]), "avisos": len(r["avisos"]), "simulado": r["simulado"]})
        except IntegracaoErro as e:          # uma fonte com falha não impede a outra
            erros[nome] = {"codigo": e.codigo, "mensagem": str(e)}
            continue
        fontes[nome] = {k: v for k, v in r.items() if k != "candidatos"}
        candidatos += [c.publico() for c in r["candidatos"]]
        avisos += [f"{'JIRA' if nome == 'jira' else 'SharePoint'}: {a}" for a in r["avisos"]]
    _marcar_duplicados(candidatos)
    did = uuid.uuid4().hex[:16]
    reg = {"id": did, "criado_em": time.time(), "usuario": usuario, "nome_projeto": nome_projeto, "entidade": entidade,
           "referencias": {"jira": jira or None, "sharepoint": sharepoint or None}, "fontes": fontes, "erros": erros,
           "avisos": avisos, "candidatos": candidatos, "modo": "projeto_jira" if projeto_jira else "referencia"}
    if projeto_jira:
        reg["projeto_jira"] = projeto_jira
        reg["vinculo"] = _vinculo_compacto(vinculo) if vinculo else None
    (_pasta() / f"{did}.json").write_text(json.dumps(reg, ensure_ascii=False, default=str), encoding="utf-8")
    if projeto_jira and erros:               # fluxo do projeto: mostra o que houver (avisos), sem erro
        reg["avisos"] += [f"{'JIRA' if k == 'jira' else 'SharePoint'}: {v['mensagem']}" for k, v in erros.items()]
        (_pasta() / f"{did}.json").write_text(json.dumps(reg, ensure_ascii=False, default=str), encoding="utf-8")
    if not fontes and not projeto_jira:
        raise IntegracaoErro("Nenhuma fonte respondeu: " + "; ".join(f"{k}: {v['mensagem']}" for k, v in erros.items()),
                             next(iter(erros.values()))["codigo"] if erros else "indisponivel")
    return reg


def _vinculo_compacto(v: dict) -> dict:
    return {k: v.get(k) for k in ("projeto_id", "projeto_chave", "situacao", "situacao_texto", "fonte", "fonte_texto", "url",
                                  "pasta", "biblioteca", "assinatura", "manual")}


def descobrir_projeto(projeto_id: str, *, usuario: str = "", incluir_issues: bool = True) -> dict:
    """Descoberta do fluxo "Conectar ao JIRA": projeto aprovado → pasta vinculada (SharePoint) + issues elegíveis (JIRA).
    Vínculo ambíguo, divergente, fora do permitido, ausente ou inválido ⇒ nenhum documento do SharePoint é descoberto."""
    from .jira import escopo, vinculo as vinc
    from .jira.cliente import ClienteJira
    pid = escopo.projeto_autorizado(projeto_id)
    cli = ClienteJira()
    try:
        proj = cli.projeto(pid)
        escopo.exigir_projeto(proj, "Descoberta")
        v = vinc.resolver(pid, cliente=cli, usuario=usuario, fresco=True)
    finally:
        cli.fechar()
    avisos = []
    if not v["permite_descoberta"]:
        avisos.append(f"SharePoint: documentos não descobertos — vínculo {v['situacao_texto'].split(':')[0].lower()}. "
                      + (v.get("orientacao") or ""))
    reg = descobrir(jira=pid if incluir_issues else "", sharepoint=v["url"] if v["permite_descoberta"] else "",
                    nome_projeto=proj.get("name") or "", entidade="", usuario=usuario,
                    vinculo=v if v["permite_descoberta"] else None,
                    projeto_jira={"id": pid, "chave": proj.get("key"), "nome": proj.get("name")},
                    avisos_iniciais=avisos, exigir_fonte=False)
    if not v["permite_descoberta"]:
        reg["vinculo"] = _vinculo_compacto(v)
    # navegação por etapa (nomes e numeração reais das pastas preservados) e marcação do Contexto para IA, que é
    # consultado sob demanda na página do projeto — aqui só aparece como arquivo comum, nunca pré-selecionado
    from .jira import estrutura
    pastas = {}
    for c in reg["candidatos"]:
        partes = c["caminho"].split("/")
        if c["fonte"] == "sharepoint" and len(partes) > 2:
            pastas.setdefault(partes[1], estrutura.pasta_etapa(partes[1]))
        c["contexto_para_ia"] = c["fonte"] == "sharepoint" and "/contexto para ia/" in c["caminho"].casefold()
    reg["pastas_etapas"] = pastas
    reg["grupos_documentos"] = list(estrutura.GRUPOS_DOCUMENTOS)
    (_pasta() / f"{reg['id']}.json").write_text(json.dumps(reg, ensure_ascii=False, default=str), encoding="utf-8")
    return reg


def _vinculo_ativo(db, destino_id):
    """Conferência da condição 6b para o download e a prévia: o vínculo da demanda continua ATIVO e é do projeto de destino.
    Sem banco ou sem projeto de destino, a condição não é aceita (vale só a 6a)."""
    if db is None or not destino_id:
        return None
    from .. import fontes          # import tardio: ``fontes`` importa este pacote

    return lambda projeto_qa_id, issue_id: projeto_qa_id == destino_id and fontes.vinculo_jira_ativo(db, projeto_qa_id, issue_id)


def previa(did: str, cid: str, *, usuario: str = "", db=None) -> dict:
    """Prévia em memória de UM candidato (nada é gravado). Revalida a origem antes de ler (escopo JIRA; para o
    SharePoint, permissão e localização dentro da pasta descoberta) e respeita os limites de ``previa``."""
    from . import previa as prev
    reg = obter(did)
    c = next((x for x in reg["candidatos"] if x["id"] == cid), None)
    if c is None:
        raise IntegracaoErro("Item não encontrado nesta descoberta.", "nao_encontrado")
    if c["tipo_item"] == "pasta" or not c["selecionavel"]:
        raise IntegracaoErro(f"“{c['nome']}” não está disponível para prévia ({c['motivo']}).", "entrada")
    lim = prev.limites()
    prev.verificar_formato(c["nome"], c.get("tamanho"), lim)
    t0 = time.time()
    try:
        if c["fonte"] == "jira":
            cli = jira_desc.ClienteJira()
            try:
                dados, _ = jira_desc.obter_conteudo(c, cli, usuario=usuario,
                                                    vinculo_ativo=_vinculo_ativo(db, (reg.get("projeto_qa") or {}).get("id")))
            finally:
                cli.fechar()
        else:
            g = sp_desc.ClienteGraph()
            try:
                atual = sp_desc.item_atual(c, g, "Prévia")
                if atual.get("size") and atual["size"] > lim["max_bytes"]:
                    raise IntegracaoErro(f"“{c['nome']}” excede o limite da prévia.", "acima_do_limite")
                m = c["metadados"]
                dados = g.baixar(m["drive_id"], m["item_id"], lim["max_bytes"])
            finally:
                g.fechar()
        r = prev.gerar(c["nome"], dados, lim)
        del dados
    except IntegracaoErro as e:
        auditoria.registrar(c["fonte"], "previa", resultado="recusada", usuario=usuario, alvo=f"{did}/{cid}",
                            modo=configuracao.modo(c["fonte"]), detalhes={"codigo": e.codigo, "extensao": c.get("extensao")})
        raise
    auditoria.registrar(c["fonte"], "previa", usuario=usuario, alvo=f"{did}/{cid}", modo=configuracao.modo(c["fonte"]),
                        duracao_ms=int((time.time() - t0) * 1000),
                        detalhes={"formato": r["formato"], "bytes": r["bytes"], "caracteres": r["caracteres"],
                                  "truncado": r["truncado"], "persistido": False})
    return {**r, "candidato": cid, "fonte": c["fonte"], "caminho": c["caminho"], "simulado": c["simulado"]}


def _validar_finalidades(escolha: list[dict], finalidades: dict | None, obrigatorias: bool) -> dict[str, list[str]]:
    finalidades = finalidades or {}
    saida, faltando, invalidas = {}, [], []
    for c in escolha:
        vals = [str(x) for x in (finalidades.get(c["id"]) or [])]
        if not vals:
            if obrigatorias:
                faltando.append(c["nome"])
            continue
        if any(x not in FINALIDADES for x in vals):
            invalidas.append(c["nome"])
            continue
        saida[c["id"]] = [x for x in FINALIDADES if x in vals]
    if invalidas:
        raise IntegracaoErro("Finalidade inválida (use contexto, qa_tecnico ou documentacao): " + ", ".join(invalidas[:5]), "entrada")
    if faltando:
        raise IntegracaoErro("Informe ao menos uma finalidade (Contexto, QA técnico ou Documentação) para: "
                             + ", ".join(faltando[:5]) + (" …" if len(faltando) > 5 else ""), "entrada")
    return saida


def _marcar_duplicados(cands: list[dict]) -> None:
    """Mesmo nome e mesmo tamanho em fontes diferentes: aviso (a confirmação por SHA-256 ocorre na prévia)."""
    vistos: dict[tuple, dict] = {}
    for c in cands:
        if c["tamanho"] is None or c["tipo_item"] == "issue":
            continue
        k = (c["nome"].lower(), c["tamanho"])
        if k in vistos and vistos[k]["fonte"] != c["fonte"]:
            c["possivel_duplicado_de"] = vistos[k]["id"]
            c["motivo"] += f"; possível duplicado de {vistos[k]['id']} ({vistos[k]['fonte']}) — confirmado na prévia por SHA-256"
        vistos.setdefault(k, c)


def obter(did: str) -> dict:
    if not did.isalnum():
        raise IntegracaoErro("Descoberta inválida.", "entrada")
    f = _pasta() / f"{did}.json"
    if not f.is_file() or f.stat().st_mtime < time.time() - VALIDADE_S:
        raise IntegracaoErro("Descoberta não encontrada ou expirada; descubra novamente.", "nao_encontrado")
    reg = json.loads(f.read_text(encoding="utf-8"))
    # Contenção (04/12/2026): com a integração JIRA desabilitada, uma descoberta anterior com itens do JIRA não é entregue
    # (nem os metadados gravados). O arquivo não é apagado; reabilitar a integração devolve o acesso até a expiração.
    tem_jira = bool((reg.get("referencias") or {}).get("jira")) or bool(reg.get("projeto_jira")) \
        or any(c.get("fonte") == "jira" for c in reg.get("candidatos") or [])
    if tem_jira and configuracao.modo("jira") == "desabilitado":
        raise IntegracaoErro("Descoberta indisponível: a integração JIRA está desabilitada (JIRA_MODO=desabilitado).", "desabilitado")
    return reg


def _caminho_unico(caminho: str, usados: set[str], cid: str) -> str:
    c = unicodedata.normalize("NFC", caminho)
    if c.lower() in usados:
        base, _, ext = c.rpartition(".")
        c = f"{base} ({cid}).{ext}" if base else f"{c} ({cid})"
    usados.add(c.lower())
    return c


def criar_importacao(db: Session, did: str, selecionados: list[str], *, modo: str, projeto_id: int | None, nome_projeto: str,
                     entidade: str, responsavel: str, descricao: str, usuario: str, finalidades: dict | None = None) -> tuple:
    reg = obter(did)
    projeto_jira = reg.get("modo") == "projeto_jira"
    pq = reg.get("projeto_qa") or {}
    if pq.get("id") and (modo != "projeto_existente" or projeto_id != pq["id"]):   # MVP 1.1: descoberta de fonte vinculada
        raise IntegracaoErro(f"Esta descoberta pertence às fontes do projeto “{pq.get('nome')}”: os itens só podem ser "
                             "importados para esse projeto.", "bloqueado")
    por_id = {c["id"]: c for c in reg["candidatos"]}
    resumo_da_issue = {(c.get("metadados") or {}).get("issue_id"): (c.get("metadados") or {}).get("resumo")
                       for c in reg["candidatos"] if c.get("tipo_item") == "issue"}
    escolha = [por_id.get(i) for i in dict.fromkeys(selecionados)]
    if not selecionados or None in escolha:
        raise IntegracaoErro("Selecione ao menos um item válido da descoberta.", "entrada")
    bloqueados = [c["nome"] for c in escolha if not c["selecionavel"]]
    if bloqueados:
        raise IntegracaoErro("Itens não selecionáveis: " + ", ".join(bloqueados[:5]), "entrada")
    fins = _validar_finalidades(escolha, finalidades, obrigatorias=projeto_jira)
    if projeto_jira and any(c["fonte"] == "sharepoint" for c in escolha) and not (reg.get("vinculo") or {}).get("assinatura"):
        raise IntegracaoErro("Itens do SharePoint sem vínculo válido do projeto JIRA; descubra novamente.", "bloqueado")
    lim = Limites.da_configuracao()
    # o limite do pacote vale para o que foi SELECIONADO: confere pelo tamanho informado na descoberta, antes de baixar qualquer item
    previsto = sum(int(c.get("tamanho") or 0) for c in escolha)
    if previsto > lim.max_pacote_bytes:
        raise IntegracaoErro(f"Os itens selecionados somam {previsto / 1048576:.1f} MB e excedem o limite de {lim.max_pacote_bytes // 1048576} MB "
                             "por importação. Desmarque itens e tente de novo. Nada foi baixado.", "acima_do_limite")
    arquivos, origens, falhas, usados, total = [], {}, [], set(), 0
    clientes = {}
    for c in escolha:
        try:
            if c["fonte"] == "jira":
                cli = clientes.setdefault("jira", jira_desc.ClienteJira())
                dados, atual = jira_desc.obter_conteudo(c, cli, usuario=usuario, vinculo_ativo=_vinculo_ativo(
                    db, projeto_id if modo == "projeto_existente" else None))
            else:
                cli = clientes.setdefault("sharepoint", sp_desc.ClienteGraph())
                dados, atual = sp_desc.obter_conteudo(c, cli)
        except IntegracaoErro as e:
            falhas.append({"id": c["id"], "nome": c["nome"], "codigo": e.codigo, "mensagem": str(e)})
            continue
        total += len(dados)
        if total > lim.max_pacote_bytes:
            raise IntegracaoErro("Seleção excede o tamanho máximo do pacote de importação.", "acima_do_limite")
        caminho = _caminho_unico(c["caminho"], usados, c["id"])
        arquivos.append((f"remoto/{caminho}", dados))
        origens[caminho] = {"fonte": c["fonte"], "chave_origem": c["chave_origem"], "id_externo": c["id_externo"],
                            "url_web": atual.get("url_web") or c["url_web"], "caminho_externo": c["caminho"],
                            "versao_externa": atual.get("versao_externa") or c["versao_externa"],
                            "modificado_em": atual.get("modificado_em") or c["modificado_em"],
                            "correspondencia": c["correspondencia"], "simulado": c["simulado"],
                            **({"jira": {**atual["jira"], "resumo": (resumo_da_issue.get(atual["jira"].get("issue_id")) or "")[:300]}}
                               if c["fonte"] == "jira" and atual.get("jira") else {})}
        if c["fonte"] == "sharepoint":
            m = c.get("metadados") or {}
            origens[caminho]["sharepoint"] = {"drive_id": m.get("drive_id"), "item_id": m.get("item_id"),
                                              "pasta_raiz": m.get("pasta_raiz")}
            if projeto_jira:
                origens[caminho]["vinculo"] = {k: (reg.get("vinculo") or {}).get(k) for k in
                                               ("projeto_id", "projeto_chave", "fonte", "assinatura", "url")}
        if c["id"] in fins:
            origens[caminho]["finalidades"] = fins[c["id"]]
    for cli in clientes.values():
        cli.fechar()
    fontes = sorted({o["fonte"] for o in origens.values()})
    auditoria.registrar("importacao", "download_selecionados", usuario=usuario, alvo=did,
                        resultado="ok" if not falhas else ("parcial" if arquivos else "erro"),
                        detalhes={"selecionados": len(escolha), "baixados": len(arquivos), "bytes": total, "falhas": len(falhas),
                                  "fontes": fontes})
    if not arquivos:
        raise IntegracaoErro("Nenhum item pôde ser obtido: " + "; ".join(f"{f['nome']}: {f['mensagem']}" for f in falhas[:3]),
                             falhas[0]["codigo"] if falhas else "indisponivel")
    refs = reg["referencias"]
    pj = reg.get("projeto_jira") or {}
    nome_pacote = " + ".join(x for x in (f"JIRA {pj.get('chave') or refs['jira']}" if "jira" in fontes else "",
                                         f"SharePoint {reg['fontes'].get('sharepoint', {}).get('pasta', '')}".strip()
                                         if "sharepoint" in fontes else "") if x)
    sess = servico.criar_sessao(
        db, nome_projeto=nome_projeto, arquivos=arquivos, pacote_nome=nome_pacote, modo=modo, projeto_id=projeto_id,
        entidade=entidade, responsavel=responsavel or usuario, descricao=descricao, usuario=usuario, limites=lim,
        fonte=fontes[0] if len(fontes) == 1 else "jira", origens_remotas=origens,
        ref_jira=(pj.get("chave") or refs.get("jira")) if projeto_jira else (refs.get("jira") if "jira" in fontes else None),
        link_sharepoint=refs.get("sharepoint") if "sharepoint" in fontes else None,
        extra_resumo={"fontes": fontes, "referencias": {k: v for k, v in refs.items() if v},
                      "simulado": any(o["simulado"] for o in origens.values()),
                      **({"projeto_jira": pj, "vinculo": {k: (reg.get("vinculo") or {}).get(k) for k in
                                                          ("situacao", "fonte", "fonte_texto", "url", "pasta", "biblioteca", "manual")},
                          "finalidades": {f: sum(1 for x in fins.values() if f in x) for f in FINALIDADES}}
                         if projeto_jira else {})})
    return sess, falhas
