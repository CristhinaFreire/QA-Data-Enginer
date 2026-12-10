"""Análise enriquecida: fluxo existente dos sete agentes + evidências autorizadas de Oracle e IA.

Ordem de execução e motivo:
  1. os SETE AGENTES rodam exatamente como na 0.6.0 (``executar_analise``), sem alteração — a base
     determinística (achados, documental, catálogo) é a referência e não depende das integrações;
  2. ORACLE: FORA DO ESCOPO desde 17/11/2026 (``escopo.py``) — pedido com ``usar_oracle`` é recusado antes de
     qualquer etapa; o trecho foi preservado para reativação futura e análises antigas continuam legíveis;
  3. IA (opcional): interpreta documentos + achados determinísticos + (se autorizado) metadados Oracle;
  4. o resultado é anexado em ``analise.resumo["enriquecimento"]`` (sem mudança de banco) e o relatório
     integrado separa: documentação fornecida, JIRA, SharePoint, (Oracle, só em registros históricos), validações determinísticas,
     interpretações da IA e pendências de validação humana.
Fonte indisponível não impede a análise: vira limitação registrada. Nenhuma hipótese vira não conformidade.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..agents.orquestrador import executar_analise
from ..config import get_settings
from ..models import Achado, Analise, Artefato, ArtefatoOrigem, Projeto
from . import auditoria, configuracao
from .compat import situacao_origens
from .contratos import IntegracaoErro
from .escopo import exigir_oracle
from .ia import contextual, interpretacao


def _origens(db: Session, projeto_id: int, compat: dict) -> dict:
    """Origem dos artefatos. ``compat`` vem de ``compat.situacao_origens`` (verificado ANTES de acessar a tabela 0060)."""
    total = db.scalar(select(func.count()).select_from(Artefato).where(Artefato.projeto_id == projeto_id, Artefato.pai_id.is_(None))) or 0
    base = {"total_artefatos": total, "esquema": compat["esquema"], "origem_rastreavel": compat["origem_rastreavel"],
            "limitacao": compat["limitacao"]}
    if not compat["origem_rastreavel"]:
        # esquema < 60: importação assistida inexistente neste banco ⇒ todo artefato veio por envio direto (documentado)
        return {**base, "upload_direto": total, "por_fonte": {}}
    por_fonte: dict[str, list[dict]] = {}
    for o, nome in db.execute(select(ArtefatoOrigem, Artefato.nome_original).join(Artefato, Artefato.id == ArtefatoOrigem.artefato_id)
                              .where(ArtefatoOrigem.projeto_id == projeto_id).order_by(ArtefatoOrigem.id)):
        por_fonte.setdefault(o.fonte, []).append({
            "artefato_id": o.artefato_id, "artefato": nome, "caminho": o.caminho_origem, "url": o.url_origem,
            "versao_externa": o.versao_origem if o.fonte != "pacote_local" else None, "versao": o.numero_versao,
            "simulado": (o.chave_origem or "").split(":", 1)[0].endswith("-simulado"),
            "obtido_em": o.obtido_em.isoformat() if o.obtido_em else None})
    com_origem = sum(len(v) for v in por_fonte.values())
    return {**base, "upload_direto": max(0, total - com_origem), "por_fonte": por_fonte}


def analise_enriquecida(db: Session, projeto: Projeto, *, modo: str = "diagnostico", usar_ia: bool = False,
                        usar_oracle: bool = False, ambiente: str = "", usuario: str = "", fonte_oracle=None,
                        provedor_ia=None, simular_propostas: bool = False, artefato_ids: list[int] | None = None,
                        declaracao_escopo: dict | None = None, regras_contextuais: list[dict] | None = None,
                        nome: str = "", descricao: str = "") -> Analise:
    if usar_oracle:
        exigir_oracle()     # Oracle fora do escopo: recusa ANTES de executar qualquer etapa (escopo.py)
    compat = situacao_origens(db)       # banco inconsistente ⇒ erro controlado ANTES de qualquer etapa (nada é gravado)
    fontes: list[dict] = []
    limitacoes: list[str] = [compat["limitacao"]] if compat["limitacao"] else []
    an = executar_analise(db, projeto, modo, usuario, simular_propostas, artefato_ids, declaracao_escopo, nome, descricao)  # sete agentes, no escopo escolhido
    fontes.append({"fonte": "agentes", "nome": "Sete agentes (QA determinístico)", "situacao": "utilizada",
                   "detalhe": an.status})

    oracle_res = None
    if usar_oracle:     # código preservado para reativação futura; inalcançável enquanto fora do escopo
        from .oracle import validacao
        from .oracle.metadados import FonteOracle
        cfg = configuracao.oracle()
        try:
            fonte = fonte_oracle or FonteOracle(cfg, usuario=usuario)
            amb = (ambiente or (fonte.ambientes() or [""])[0]).upper()
            try:
                refs = validacao.referencias(db, projeto.id, (an.resumo or {}).get("documental"))
                oracle_res = validacao.validar(fonte, amb, refs)
                oracle_res["modo"] = cfg.modo
                oracle_res["consultas_realizadas"] = fonte.consultas
                fontes.append({"fonte": "oracle", "nome": f"Metadados Oracle ({amb})", "modo": cfg.modo,
                               "situacao": "utilizada" if refs else "sem_dados",
                               "detalhe": f"{len(refs)} objeto(s) documentado(s); {len(fonte.consultas)} consulta(s)"})
            finally:
                if fonte_oracle is None:
                    fonte.fechar()
        except IntegracaoErro as e:
            fontes.append({"fonte": "oracle", "nome": "Metadados Oracle", "modo": cfg.modo, "situacao": "indisponivel",
                           "detalhe": str(e)})
            limitacoes.append(f"Oracle indisponível: {e}. A análise seguiu sem metadados reais.")

    ia_res = None
    if usar_ia:
        ia_res = interpretacao.interpretar(db, projeto.id, an.id, oracle_res, usuario=usuario, provedor=provedor_ia,
                                           compat=compat)
        fontes.append({"fonte": "ia", "nome": f"IA ({ia_res.get('provedor')})", "modo": ia_res.get("modo"),
                       "situacao": "utilizada" if ia_res.get("utilizada") else "indisponivel",
                       "detalhe": ia_res.get("motivo") or f"{len(ia_res.get('itens', []))} item(ns) interpretado(s)"})
        if not ia_res.get("utilizada"):
            limitacoes.append(f"IA não utilizada: {ia_res.get('motivo')}")
    else:
        fontes.append({"fonte": "ia", "nome": "Inteligência Artificial", "situacao": "nao_solicitada"})
    # regras aprovadas dos métodos Contextual com IA e Híbrida: avaliadas (ou registradas como não avaliadas) nesta execução
    # (a seleção vem pronta da rota — ``app.regras_contextuais.disponiveis`` —, porque as integrações não leem o cadastro de regras)
    ctxl = contextual.registrar(db, an, regras_contextuais, solicitada=usar_ia, usuario=usuario, provedor=provedor_ia, compat=compat, gravar=False)
    if ctxl["situacao"] != "sem_regras":
        rs = ctxl["resumo"]
        fontes.append({"fonte": "ia_contextual", "nome": "Análise contextual das regras (IA)", "modo": ctxl.get("modo") if usar_ia else None,
                       "situacao": {"executada": "utilizada", "nao_solicitada": "nao_solicitada"}.get(ctxl["situacao"], "indisponivel"),
                       "detalhe": (f"{rs['avaliadas']} de {rs['disponibilizadas']} critério(s) avaliado(s); {rs['itens']} risco(s) potencial(is)"
                                   if ctxl["situacao"] == "executada" else ctxl.get("motivo", ""))})
        if ctxl["situacao"] == "indisponivel":
            limitacoes.append(ctxl["motivo"])

    origens = _origens(db, projeto.id, compat)
    for f in ("jira", "sharepoint"):
        itens = origens["por_fonte"].get(f, [])
        if not origens["origem_rastreavel"]:
            fontes.append({"fonte": f, "nome": "JIRA" if f == "jira" else "SharePoint", "situacao": "nao_aplicavel",
                           "detalhe": f"banco no esquema {origens['esquema']}: importação assistida indisponível"})
            continue
        fontes.append({"fonte": f, "nome": "JIRA" if f == "jira" else "SharePoint",
                       "situacao": "utilizada" if itens else "sem_dados",
                       "detalhe": f"{len(itens)} artefato(s) importado(s)" + (" — SIMULADO" if any(i["simulado"] for i in itens) else "")})

    pendencias = []
    for r in (oracle_res or {}).get("resultados", []):
        if r.get("requer_validacao_humana"):
            pendencias.append({"origem": "oracle", "ref": r["id"], "classificacao": r["classificacao"],
                               "texto": r["evidencia"], "objeto": f"{r.get('esquema')}.{r.get('objeto')}".strip(".")})
    for i in (ia_res or {}).get("itens", []):
        if i["tipo"] != "fato" or i["validacao"]["status"] != "aceito":
            pendencias.append({"origem": "ia", "ref": i["id"], "classificacao": i["tipo"], "texto": i["texto"],
                               "motivos": i["validacao"]["motivos"]})
    simulado = any(f.get("modo") == "simulado" for f in fontes) or any(
        i["simulado"] for v in origens["por_fonte"].values() for i in v)
    enr = {"versao": get_settings().app_versao, "executado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"), "solicitado_por": usuario,
           "opcoes": {"ia": usar_ia, "oracle": usar_oracle, "ambiente": ambiente or None}, "fontes": fontes, "origens": origens,
           "oracle": oracle_res, "ia": ia_res, "pendencias_humanas": pendencias, "limitacoes": limitacoes, "simulado": simulado}
    an.resumo = {**(an.resumo or {}), "enriquecimento": enr, "contextual": ctxl}
    db.commit()
    auditoria.registrar("analise", "analise_enriquecida", usuario=usuario, alvo=f"projeto {projeto.id} / análise {an.id}",
                        detalhes={"ia": usar_ia, "oracle": usar_oracle, "ambiente": ambiente,
                                  "fontes": {f["fonte"]: f["situacao"] for f in fontes}, "pendencias": len(pendencias),
                                  "simulado": simulado})
    return an


ROTULO = {"verificado": "Verificado", "divergencia": "Divergência (fato do dicionário)", "hipotese": "Hipótese (não validada)",
          "nao_verificado": "Não verificado", "informativo": "Informativo"}


CLASSIF = {"erro_comprovado": "Erro comprovado", "nao_conforme": "Não conforme", "recomendacao": "Recomendação",
           "nao_verificado": "Não verificado", "conforme": "Conforme"}


def _secao_rastreabilidade(db: Session, an: Analise, num: int) -> list[str]:
    """v0.8.0: projeto JIRA → issue → artefato → achado (via Achado.artefato_id e a origem do artefato)."""
    from .rastreabilidade import origens_jira
    L = ["", f"## {num}. Rastreabilidade JIRA → issue → artefato → achado", ""]
    achados = list(db.scalars(select(Achado).where(Achado.analise_id == an.id, Achado.artefato_id.is_not(None)).order_by(Achado.id)))
    jira = origens_jira(db, [a.artefato_id for a in achados], "O relatório integrado não foi gerado.")
    ligados = [a for a in achados if a.artefato_id in jira]
    if not ligados:
        return L + ["_Nenhum achado em artefato importado do JIRA._"]
    L += [f"{len(ligados)} achado(s) em {len({jira[a.artefato_id]['issue_chave'] for a in ligados})} issue(s) JIRA.", "",
          "| Projeto JIRA | Issue | Artefato | Achado | Classificação |", "|---|---|---|---|---|"]
    for a in ligados[:300]:
        j = jira[a.artefato_id]
        proj = f"{j['projeto_jira_chave'] or '—'}" + (f" (id {j['projeto_jira_id']})" if j.get("projeto_jira_id") else "")
        issue = f"[{j['issue_chave']}]({j['issue_url']})" if j.get("issue_url") and j.get("issue_chave") else (j.get("issue_chave") or "—")
        L.append(f"| {proj} | {issue} | {(a.artefato_nome or '').replace('|', '/')} | {a.codigo} — {a.titulo.replace('|', '/')[:90]} | "
                 f"{CLASSIF.get(a.classificacao, a.classificacao)} |")
    if len(ligados) > 300:
        L.append(f"_… {len(ligados) - 300} achado(s) adicionais na tela de Quality Assurance._")
    return L


FINALIDADE = {"contexto": "Contexto", "qa_tecnico": "QA técnico", "documentacao": "Documentação"}


def _secao_rastreabilidade_sharepoint(db: Session, an: Analise) -> list[str]:
    """v0.8.0 (evolução Projetos): projeto JIRA → pasta → arquivo (versão, finalidade) → artefato → achado."""
    from .rastreabilidade import origens_sharepoint
    L = ["", "### Rastreabilidade SharePoint → pasta → arquivo → artefato → achado", ""]
    achados = list(db.scalars(select(Achado).where(Achado.analise_id == an.id, Achado.artefato_id.is_not(None)).order_by(Achado.id)))
    sp = origens_sharepoint(db, [a.artefato_id for a in achados], "O relatório integrado não foi gerado.")
    ligados = [a for a in achados if a.artefato_id in sp]
    if not ligados:
        return L + ["_Nenhum achado em artefato importado do SharePoint._"]
    L += [f"{len(ligados)} achado(s) em {len({sp[a.artefato_id]['arquivo'] for a in ligados})} arquivo(s) do SharePoint.", "",
          "| Projeto JIRA (vínculo) | Pasta | Arquivo (versão) | Finalidade | Achado | Classificação |", "|---|---|---|---|---|---|"]
    for a in ligados[:300]:
        o = sp[a.artefato_id]
        proj = (f"{o['projeto_jira_chave']} (id {o['projeto_jira_id']}; {o['fonte_vinculo']})" if o.get("projeto_jira_id")
                else "— (URL informada na importação)")
        arq = (f"[{o['arquivo']}]({o['arquivo_url']})" if o.get("arquivo_url") else o["arquivo"]) + f" (v{o['versao']})"
        L.append(f"| {proj} | {(o.get('pasta') or '—').replace('|', '/')} | {arq.replace('|', '/')} | "
                 f"{', '.join(FINALIDADE.get(f, f) for f in o['finalidades']) or '—'} | "
                 f"{a.codigo} — {a.titulo.replace('|', '/')[:90]} | {CLASSIF.get(a.classificacao, a.classificacao)} |")
    if len(ligados) > 300:
        L.append(f"_… {len(ligados) - 300} achado(s) adicionais na tela de Quality Assurance._")
    return L


def relatorio_markdown(db: Session, an: Analise) -> str:
    enr = (an.resumo or {}).get("enriquecimento")
    p = an.projeto
    ident = (an.resumo or {}).get("identificacao") or {}
    L = [f"# Relatório técnico integrado — {ident.get('nome') or p.nome}", ""]
    if ident.get("descricao"):
        L += [ident["descricao"], ""]
    if not enr:
        return "\n".join(L + ["Esta análise não foi executada no modo enriquecido (0.7.0)."])
    if enr.get("simulado"):
        L += ["> **ATENÇÃO: este relatório usa fontes SIMULADAS (dados sintéticos). Nada aqui representa sistemas reais.**", ""]
    L += [f"- Análise #{an.id} · modo {an.modo} · status {an.status}", f"- Executada em {enr['executado_em']} por {enr.get('solicitado_por') or '—'}",
          ""]
    n = iter(range(1, 20))
    L += [f"## {next(n)}. Fontes utilizadas", "", "| Fonte | Situação | Detalhe |", "|---|---|---|"]
    L += [f"| {f['nome']} | {f['situacao']}{' (simulado)' if f.get('modo') == 'simulado' else ''} | {f.get('detalhe', '')} |"
          for f in enr["fontes"]]
    org = enr["origens"]
    L += ["", f"## {next(n)}. Documentação fornecida", ""]
    if org.get("origem_rastreavel") is False:
        L += [f"> **Limitação:** {org['limitacao']}", ""]
    L += [
          f"{org['total_artefatos']} artefato(s) no projeto: {org['upload_direto']} por envio direto (Upload) e "
          + ", ".join(f"{len(v)} via {k}" for k, v in org["por_fonte"].items()) + "." if org["por_fonte"] else
          f"{org['total_artefatos']} artefato(s) no projeto, todos por envio direto (Upload)."]
    for f, titulo in (("jira", "Evidências do JIRA"), ("sharepoint", "Evidências do SharePoint")):
        L += ["", f"## {next(n)}. {titulo}", ""]
        itens = org["por_fonte"].get(f, [])
        if not itens:
            L.append("_Nenhum artefato desta fonte no projeto._")
            continue
        L += ["| Artefato | Origem | Versão externa | Versão | Obtido em |", "|---|---|---|---|---|"]
        L += [f"| {i['artefato']} | {i['url'] or i['caminho']} | {i['versao_externa'] or '—'} | v{i['versao']} | {i['obtido_em'] or ''} |"
              for i in itens]
    L += _secao_rastreabilidade(db, an, next(n))
    L += _secao_rastreabilidade_sharepoint(db, an)        # subseção da rastreabilidade (numeração das seções inalterada)
    o = enr.get("oracle")
    if o:       # só em análises antigas: a integração Oracle está fora do escopo atual (nenhuma consulta nova)
        L += ["", f"## {next(n)}. Metadados Oracle (registro histórico)", "",
              "_Evidências gravadas quando a consulta Oracle fazia parte da plataforma; nenhuma consulta nova é feita._", ""]
        L += [f"Ambiente **{o['ambiente']}** · esquemas permitidos: {', '.join(o['esquemas'])} · "
              f"{o['objetos_documentados']} objeto(s) documentado(s) · {o['consultas']} consulta(s) ao dicionário.", "",
              "| # | Classificação | Esquema.Objeto | Evidência | Consultado em |", "|---|---|---|---|---|"]
        L += [f"| {r['id']} | {ROTULO.get(r['classificacao'], r['classificacao'])} | {r.get('esquema') or ''}.{r.get('objeto') or ''} | "
              f"{r['evidencia'].replace('|', '/')} | {r['consultado_em']} |" for r in o["resultados"]]
    cont = (an.resumo or {}).get("contagem", {})
    L += ["", f"## {next(n)}. Validações determinísticas (sete agentes)", "",
          ", ".join(f"{k}: {v}" for k, v in cont.items()) or "Sem achados.", ""]
    for ac in db.scalars(select(Achado).where(Achado.analise_id == an.id).order_by(Achado.id).limit(15)):
        L.append(f"- [{ac.classificacao}] {ac.codigo} — {ac.titulo}{f' ({ac.objeto})' if ac.objeto else ''}")
    L += ["", f"## {next(n)}. Interpretações da IA", ""]
    ia = enr.get("ia")
    if not ia:
        L.append("_IA não solicitada._")
    elif not ia.get("utilizada"):
        L.append(f"_IA não utilizada: {ia.get('motivo')}_")
    else:
        L.append(f"Provedor: {ia['provedor']} · modelo: {ia.get('modelo')} · modo: {ia['modo']}. "
                 "Itens classificados como fato (com evidência), inferência ou hipótese; itens sem evidência foram rebaixados.")
        for tipo, titulo in (("fato", "Fatos"), ("inferencia", "Inferências"), ("hipotese", "Hipóteses")):
            itens = [i for i in ia["itens"] if i["tipo"] == tipo]
            if itens:
                L += ["", f"### {titulo}", ""]
                L += [f"- {i['texto']} _(evidências: {', '.join(i['evidencias']) or 'nenhuma'}"
                      + (f"; {'; '.join(i['validacao']['motivos'])}" if i["validacao"]["motivos"] else "") + ")_" for i in itens]
    L += contextual.markdown((an.resumo or {}).get("contextual"))     # subseção: numeração das seções inalterada
    L += ["", f"## {next(n)}. Pendências de validação humana", ""]
    L += [f"- ({x['origem']}/{x['classificacao']}) {x['texto']}" for x in enr["pendencias_humanas"]] or ["_Nenhuma._"]
    lim = enr["limitacoes"] + ((ia or {}).get("limitacoes") or [])
    L += ["", f"## {next(n)}. Limitações", ""] + ([f"- {x}" for x in lim] or ["_Nenhuma registrada._"])
    L += ["", "---", "_Hipóteses e divergências não são não conformidades confirmadas: dependem de validação humana._"]
    return "\n".join(L) + "\n"
