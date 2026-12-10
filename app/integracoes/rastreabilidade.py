"""Rastreabilidade JIRA → issue → artefato → achado (v0.8.0), sem migração de banco.

Origem de cada artefato vem de ``artefato_origens`` (0060) e a identidade JIRA completa (id/chave do projeto, id/chave da
issue, id do anexo) vem do resumo da sessão de importação (``importacoes.resumo.origens_remotas[*].jira``), gravado na
importação assistida da 0.8.0. Para artefatos importados antes (0.7.0), a issue é derivada do caminho de origem e o
projeto do prefixo da chave (marcado como ``identificacao = "derivada"``).
Antes de ler tabelas da 0060 chama ``compat.situacao_origens`` (esquema 0 ⇒ sem rastreabilidade; inconsistente ⇒ 503).
Artefatos extraídos de ZIP herdam a origem do artefato-pai.

Evolução Projetos (v0.8.0): ``origens_sharepoint`` devolve, para arquivos do SharePoint, pasta descoberta, arquivo,
versão (eTag), finalidades e — no fluxo "Conectar ao JIRA" — o projeto JIRA e a fonte do vínculo
(projeto JIRA → pasta → arquivo → artefato → análise → achado).
"""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Artefato, ArtefatoOrigem, Importacao
from .compat import situacao_origens

_CAMINHO = re.compile(r"^jira/([A-Z][A-Z0-9_]{1,19}-\d{1,9})/")


def origens_jira(db: Session, artefato_ids: list[int], consequencia: str = "A rastreabilidade JIRA não foi carregada.") -> dict[int, dict]:
    ids = sorted({i for i in artefato_ids if i})
    if not ids or not situacao_origens(db, consequencia)["origem_rastreavel"]:
        return {}
    pai = {a.id: a.pai_id or a.id for a in db.scalars(select(Artefato).where(Artefato.id.in_(ids)))}
    raizes = sorted(set(pai.values()))
    origens = {o.artefato_id: o for o in db.scalars(select(ArtefatoOrigem).where(ArtefatoOrigem.artefato_id.in_(raizes),
                                                                                  ArtefatoOrigem.fonte == "jira"))}
    if not origens:
        return {}
    sessoes = {s.id: s for s in db.scalars(select(Importacao).where(Importacao.id.in_({o.importacao_id for o in origens.values()})))}
    out: dict[int, dict] = {}
    for aid, raiz in pai.items():
        o = origens.get(raiz)
        if not o:
            continue
        remotas = ((sessoes.get(o.importacao_id).resumo or {}) if sessoes.get(o.importacao_id) else {}).get("origens_remotas") or {}
        ident = next((r.get("jira") for r in remotas.values() if r.get("chave_origem") == o.chave_origem and r.get("jira")), None)
        if ident:
            d = {"identificacao": "importacao_v0.8.0", "projeto_jira_id": ident.get("projeto_id"),
                 "projeto_jira_chave": ident.get("projeto_chave"), "issue_id": ident.get("issue_id"),
                 "issue_chave": ident.get("issue_chave"), "anexo_id": ident.get("anexo_id")}
        else:
            m = _CAMINHO.match(o.caminho_origem or "")
            chave = m.group(1) if m else None
            d = {"identificacao": "derivada", "projeto_jira_id": None, "projeto_jira_chave": chave.split("-")[0] if chave else None,
                 "issue_id": None, "issue_chave": chave, "anexo_id": None}
        d.update({"issue_url": o.url_origem, "versao_externa": o.versao_origem, "versao": o.numero_versao,
                  "simulado": (o.chave_origem or "").split(":", 1)[0].endswith("-simulado"), "artefato_origem_id": raiz})
        out[aid] = d
    return out


def origens_sharepoint(db: Session, artefato_ids: list[int],
                       consequencia: str = "A rastreabilidade SharePoint não foi carregada.") -> dict[int, dict]:
    ids = sorted({i for i in artefato_ids if i})
    if not ids or not situacao_origens(db, consequencia)["origem_rastreavel"]:
        return {}
    pai = {a.id: a.pai_id or a.id for a in db.scalars(select(Artefato).where(Artefato.id.in_(ids)))}
    raizes = sorted(set(pai.values()))
    origens = {o.artefato_id: o for o in db.scalars(select(ArtefatoOrigem).where(ArtefatoOrigem.artefato_id.in_(raizes),
                                                                                  ArtefatoOrigem.fonte == "sharepoint"))}
    if not origens:
        return {}
    sessoes = {s.id: s for s in db.scalars(select(Importacao).where(Importacao.id.in_({o.importacao_id for o in origens.values()})))}
    out: dict[int, dict] = {}
    for aid, raiz in pai.items():
        o = origens.get(raiz)
        if not o:
            continue
        sess = sessoes.get(o.importacao_id)
        remotas = ((sess.resumo or {}) if sess else {}).get("origens_remotas") or {}
        r = next((x for x in remotas.values() if x.get("chave_origem") == o.chave_origem), {})
        pasta = ((r.get("sharepoint") or {}).get("pasta_raiz") or {})
        v = r.get("vinculo") or {}
        out[aid] = {"pasta": pasta.get("caminho"), "pasta_url": pasta.get("web_url"), "arquivo": o.caminho_origem,
                    "arquivo_url": o.url_origem, "versao_externa": o.versao_origem, "versao": o.numero_versao,
                    "finalidades": r.get("finalidades") or [], "projeto_jira_id": v.get("projeto_id"),
                    "projeto_jira_chave": v.get("projeto_chave"), "fonte_vinculo": v.get("fonte"),
                    "importacao_id": o.importacao_id, "simulado": (o.chave_origem or "").split(":", 1)[0].endswith("-simulado"),
                    "artefato_origem_id": raiz}
    return out
