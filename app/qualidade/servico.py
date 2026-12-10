"""Serviço de Qualidade e Conformidade: monta, grava e consulta as avaliações; revisão humana; emissão do parecer.

Quatro atos distintos, com autoria própria:
  avaliação automatizada ... feita pela aplicação logo depois da análise (ou ao reaplicar a política vigente);
  exportação ............... PDF e Excel de PRÉVIA, gerados na hora a partir do snapshot (não são emissão);
  revisão humana ........... posição registrada por quem tem capacidade de aprovação; não recalcula indicadores;
  emissão formal ........... parecer numerado, com a conclusão de quem emite e os hashes dos arquivos guardados.
Nada é alterado depois de gravado: reavaliar, revisar de novo e emitir de novo criam registros novos.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import (Analise, Artefato, Projeto, QualidadeAvaliacao, QualidadeParecer, QualidadeRevisao, Regra, agora)
from . import AVISO_CONSULTIVO, MOTOR_VERSAO, ROTULO_RESULTADO, complementares, disponivel, gate, indicadores, motor, politica

RESULTADOS_DO_GATE = ("apto", "apto_com_ressalvas", "nao_apto", "inconclusivo")
POSICOES = {"concordo": "Concordo", "discordo": "Discordo", "ressalva": "Concordo com ressalva", "observacao": "Observação"}
CONCLUSOES = {"ratifica": "Ratifica o resultado da avaliação", "ratifica_com_ressalvas": "Ratifica com ressalvas",
              "nao_ratifica": "Não ratifica o resultado da avaliação"}


class QualidadeErro(ValueError):
    def __init__(self, mensagem: str, status: int = 422):
        super().__init__(mensagem)
        self.status = status


def _iso(d: datetime | None) -> str | None:
    return d.isoformat(timespec="seconds") if d else None


def _sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ fatos da execução (o que não depende da política)
def _regras_oficiais(db: Session) -> list[dict]:
    from ..governanca import elegibilidade
    conf = elegibilidade.regras_em_conformidade(db)
    cats = {r.id: r.categoria for r in db.scalars(select(Regra).where(Regra.id.in_([c.id for c in conf])))} if conf else {}
    return [{"id": r.id, "codigo": r.codigo, "titulo": r.titulo, "versao": r.versao, "hash_conteudo": r.evidencia["hash_conteudo"],
             "severidade": r.severidade or "media", "verificacao": r.verificacao, "categoria": cats.get(r.id, ""),
             "recomendacao": r.descricao or "",
             "aprovada_por": (r.evidencia.get("aprovacao") or {}).get("declarado_por"),
             "aprovada_em": (r.evidencia.get("aprovacao") or {}).get("quando"),
             "validada_em": (r.evidencia.get("validacao_tecnica") or {}).get("quando")} for r in conf]


def _escopo(db: Session, an: Analise, artefatos: list) -> dict:
    from .. import escopo_analise
    registrados = {x["artefato_id"]: x for x in (escopo_analise.da_analise(db, an.id) or [])}
    itens = []
    for a in sorted(artefatos, key=lambda x: (x.nome_original.casefold(), x.id)):
        r = registrados.get(a.id) or {}
        itens.append({"artefato_id": a.id, "nome": a.nome_original, "sha256": a.sha256, "tipo": a.tipo_detectado,
                      "tamanho_bytes": a.tamanho_bytes or 0, "versao": r.get("versao"), "fonte": r.get("fonte") or "envio_direto",
                      "enviado_em": _iso(a.criado_em)})
    return {"tipo": ((an.resumo or {}).get("escopo") or {}).get("tipo") or "projeto_inteiro", "artefatos": itens,
            "hash": _sha(sorted((x["nome"], x["sha256"]) for x in itens)), "hash_nomes": _sha(sorted({x["nome"].casefold() for x in itens}))}


def _achados(an: Analise) -> list[dict]:
    return [{"id": a.id, "origem": a.origem, "codigo": a.codigo, "titulo": a.titulo, "classificacao": a.classificacao, "severidade": a.severidade,
             "objeto": a.objeto, "artefato_id": a.artefato_id, "artefato_nome": a.artefato_nome, "linha": a.linha, "evidencia": a.evidencia,
             "recomendacao": a.recomendacao} for a in an.achados]


def _fatos(db: Session, an: Analise, ctx, coletados: list) -> dict:
    """Tudo o que a execução comprova, antes de qualquer política: unidades, verificações complementares, erros e limitações."""
    from ..analysis import diagnosticos
    comp = ctx.compartilhado
    artefatos = list(comp.get("artefatos") or [])
    escopo = _escopo(db, an, artefatos)
    mapa_art = {x["artefato_id"]: x for x in escopo["artefatos"]}
    resumo, log = an.resumo or {}, an.log_agentes or []
    achados = _achados(an)
    def falhou(l: dict) -> bool:                       # "ignorado" por não haver o que fazer (sem documento, sem XML) não é falha
        return l.get("status") == "erro" or (l.get("status") == "ignorado" and "Dependência anterior falhou." in (l.get("mensagens") or []))

    falhos = [l for l in log if falhou(l)]
    qa_log = next((l for l in log if l.get("agente") == "qa"), None)
    qa_falhou = ""
    if qa_log is None or falhou(qa_log):
        qa_falhou = ("o agente QA " + ("terminou com erro" if (qa_log or {}).get("status") == "erro" else "não foi executado")
                     + (": " + "; ".join((qa_log or {}).get("mensagens") or [])[:200] if qa_log else ""))
    oficiais = _regras_oficiais(db)
    m = motor.montar(regras_oficiais=oficiais, uso=an.regras_utilizadas or [], coletados=coletados, achados=achados,
                     verificacoes=resumo.get("verificacoes") or [], tecnicos=resumo.get("artefatos_tecnicos") or {},
                     artefatos=mapa_art, escopo_hash=escopo["hash"], qa_falhou=qa_falhou)
    cat = comp.get("catalogo")
    if cat is not None:
        cv = complementares.executar(catalogo=cat, fontes=diagnosticos.montar_fontes(cat), artefatos=artefatos,
                                     csvs=[a for a in artefatos if a.tipo_detectado == "csv"], achados=achados)
    else:
        cv = {"registros": [], "falhas": [{"gatilho": "(todos)", "erro": "o catálogo técnico da execução não está disponível"}],
              "declaracoes": {}, "amostras": []}
    # uma verificação complementar confirmada que só repete uma unidade não conforme (regra ligada ao mesmo diagnóstico) não conta duas vezes
    for c in cv["registros"]:
        cods = set((c.get("origem") or {}).get("codigos") or [])
        for u in m["unidades"]:
            if (u["estado"] == "nao_conforme" and u["tipo_criterio"] == "builtin" and str(u["objeto"]).upper() == str(c["alvo"].get("objeto") or "").upper()
                    and any(str(k).upper().startswith(next((str(r["verificacao"].get("verificacao", "")).upper() for r in oficiais
                                                            if r["codigo"] == u["regra_codigo"]), "\0")) for k in cods)):
                c["coberta_por_unidade"] = u["chave"]
                break
    # erro técnico comprovado do diagnóstico: conta uma vez — pela verificação complementar que o confirmou, quando houver
    cobertos = {i: c["id"] for c in cv["registros"] if c["veredito"] == "confirmada" for i in (c.get("origem") or {}).get("achado_ids") or []}
    erros = [{"achado_id": a["id"], "codigo": a["codigo"], "titulo": a["titulo"], "severidade": a["severidade"], "objeto": a["objeto"],
              "artefato_id": a["artefato_id"], "artefato_nome": a["artefato_nome"], "linha": a["linha"], "evidencia": motor._corta(a["evidencia"]),
              "recomendacao": motor._corta(a["recomendacao"], 300), "coberto_por": cobertos.get(a["id"]), "bloqueante": False}
             for a in achados if a["classificacao"] == "erro_comprovado"]
    lim = []

    def limitacao(tipo: str, descricao: str, requer: str = "") -> None:
        lim.append({"tipo": tipo, "descricao": descricao, "requer": requer, "relevante": False})

    for l in falhos:
        limitacao("falha_de_agente", f"Agente {l.get('agente')} {'com erro' if l.get('status') == 'erro' else 'ignorado'}: "
                  + "; ".join(l.get("mensagens") or [])[:200])
    for f in cv["falhas"]:
        limitacao("falha_de_gatilho", f"Gatilho {f['gatilho']} não pôde ser executado: {f['erro']}")
    n_erro = sum(1 for u in m["unidades"] if u["estado"] == "erro_execucao")
    if n_erro:
        limitacao("erro_execucao", f"{n_erro} unidade(s) de avaliação com erro de execução.")
    for c in cv["registros"]:
        if c["veredito"] == "inconclusiva":
            limitacao("hipotese_inconclusiva", f"{c['gatilho']} em {c['alvo'].get('objeto') or c['alvo'].get('artefato_nome')}: {c['justificativa']}", c["requer"])
    if escopo["tipo"] != "projeto_inteiro":
        limitacao("escopo_parcial", f"A execução avaliou uma seleção de {len(escopo['artefatos'])} arquivo(s), não o projeto inteiro.")
    if not (resumo.get("artefatos_tecnicos") or {}).get("sql") and not (resumo.get("artefatos_tecnicos") or {}).get("odi"):
        limitacao("sem_artefato_tecnico", "O escopo não tem SQL/DDL nem XML do ODI: as regras técnicas não puderam ser verificadas.")
    contextuais = [u for u in (an.regras_utilizadas or []) if "contextual" in str(u.get("requer") or "").lower()]
    if contextuais:
        limitacao("ia_desligada", f"{len(contextuais)} critério(s) contextual(is) não avaliado(s): a análise contextual com IA não foi executada.")
    nao_aval: dict[str, int] = {}
    for u in m["unidades"]:
        if u["estado"] == "nao_avaliado":
            nao_aval[u["motivo"] or "sem motivo registrado"] = nao_aval.get(u["motivo"] or "sem motivo registrado", 0) + 1
    try:
        from .. import fontes as fontes_mod
        proj_fontes = [{"tipo": f["tipo"], "tipo_texto": f["tipo_texto"], "rotulo": f["rotulo"], "identificador": f["identificador"],
                        "simulado": f["simulado"]} for f in fontes_mod.listar(db, an.projeto_id)]
    except Exception:
        proj_fontes = []
    p: Projeto = an.projeto
    ident = (resumo.get("identificacao") or {})
    return {
        "projeto": {"id": p.id, "nome": p.nome, "entidade": p.entidade, "responsavel": p.responsavel},
        "fontes": proj_fontes,
        "analise": {"id": an.id, "nome": ident.get("nome") or "", "modo": an.modo, "status": an.status, "solicitado_por": an.solicitado_por,
                    "iniciado_em": _iso(an.iniciado_em), "finalizado_em": _iso(an.finalizado_em),
                    "nota_conformidade": an.nota_conformidade, "motivo_sem_nota": an.motivo_sem_nota,
                    "agentes": [{"agente": l.get("agente"), "status": l.get("status")} for l in log]},
        "escopo": escopo,
        "regras": [{k: r[k] for k in ("id", "codigo", "titulo", "versao", "hash_conteudo", "severidade", "categoria", "aprovada_por", "aprovada_em", "validada_em")}
                   | {"metodo": motor.engine.metodo_verificacao(r["verificacao"]), "tipo_criterio": (r["verificacao"] or {}).get("tipo", ""),
                      "informativa": r["severidade"] == "info", "bloqueante": False} for r in oficiais],
        "unidades": m["unidades"], "informativas": m["informativas"], "fora_da_composicao": m["fora_da_composicao"],
        "complementares": cv["registros"], "amostras": cv["amostras"], "declaracoes": cv["declaracoes"],
        "erros_comprovados": erros, "limitacoes": lim,
        "nao_avaliadas_por_motivo": [{"motivo": k, "unidades": v} for k, v in sorted(nao_aval.items(), key=lambda x: -x[1])],
    }


# ------------------------------------------------------------------ política aplicada → indicadores e classificação
def _aplicar_politica(fatos: dict, pol) -> dict:
    """Devolve o snapshot completo (fatos + política + indicadores + gate). Não altera ``fatos``."""
    s = json.loads(json.dumps(fatos, default=str))
    params = pol.parametros if pol is not None else None
    erros_livres = [e for e in s["erros_comprovados"] if not e.get("coberto_por")]
    gate.marcar_bloqueio(s["unidades"], s["complementares"], s["erros_comprovados"], params)
    bloq_regras = {u["regra_codigo"] for u in s["unidades"] if u["bloqueante"]}
    for r in s["regras"]:
        r["bloqueante"] = r["codigo"] in bloq_regras or (params is not None and (
            r["codigo"].upper() in set(params["bloqueio"]["regras"]) or r["severidade"] in set(params["bloqueio"]["severidades"])))
    relevantes = set((params or politica.PADRAO)["limitacoes_relevantes"])
    for x in s["limitacoes"]:
        x["relevante"] = x["tipo"] in relevantes
    ind = indicadores.calcular(s["unidades"], (params or politica.PADRAO)["pesos"])
    ind["provisorio"] = pol is None
    g = gate.classificar(indicadores=ind, unidades=s["unidades"], complementares=s["complementares"], erros=erros_livres,
                         limitacoes=s["limitacoes"], politica=params)
    s["politica"] = None if pol is None else {"id": pol.id, "versao": pol.versao, "hash": pol.hash_parametros, "parametros": pol.parametros,
                                               "aprovada_por": pol.decidida_por, "aprovada_em": _iso(pol.decidida_em)}
    s["indicadores"], s["gate"] = ind, g
    s["esquema"], s["motor_versao"], s["aviso"] = "qualidade/v1", MOTOR_VERSAO, AVISO_CONSULTIVO
    return s


def _gravar(db: Session, an: Analise, snapshot: dict, origem: str, usuario: str, base_id: int | None = None) -> QualidadeAvaliacao:
    seq = (db.scalar(select(func.max(QualidadeAvaliacao.sequencia)).where(QualidadeAvaliacao.projeto_id == an.projeto_id)) or 0) + 1
    quando = agora()
    snapshot = {**snapshot, "avaliacao": {"sequencia": seq, "origem": origem, "gerada_em": _iso(quando), "gerada_por": usuario or "aplicação",
                                          "avaliacao_base_id": base_id}}
    pol = snapshot.get("politica")
    av = QualidadeAvaliacao(analise_id=an.id, projeto_id=an.projeto_id, sequencia=seq, origem=origem, avaliacao_base_id=base_id,
                            politica_id=(pol or {}).get("id"), politica_versao=(pol or {}).get("versao"),
                            resultado=snapshot["gate"]["resultado"], ict=snapshot["indicadores"]["ict"], icv=snapshot["indicadores"]["icv"],
                            motor_versao=MOTOR_VERSAO, snapshot=snapshot, snapshot_sha256=_sha(snapshot),
                            criado_por=(usuario or "aplicação")[:120], criado_em=quando)
    db.add(av)
    db.commit()
    return av


def avaliar_apos_analise(db: Session, an: Analise, ctx, coletados: list, usuario: str = "") -> QualidadeAvaliacao | None:
    """Chamada pelo orquestrador depois do pipeline. Só no modo Conformidade e com a migração 0063 aplicada."""
    if an.modo != "conformidade" or not disponivel(db):
        return None
    fatos = _fatos(db, an, ctx, coletados)
    return _gravar(db, an, _aplicar_politica(fatos, politica.vigente(db)), "automatica", usuario)


def registrar_falha(db: Session, an: Analise, erro: Exception, usuario: str = "") -> None:
    """A camada de qualidade falhou: a análise continua válida e a falha fica visível como avaliação sem resultado."""
    if an.modo != "conformidade" or not disponivel(db):
        return
    snapshot = {"esquema": "qualidade/v1", "motor_versao": MOTOR_VERSAO, "aviso": AVISO_CONSULTIVO,
                "projeto": {"id": an.projeto_id, "nome": an.projeto.nome if an.projeto else ""},
                "analise": {"id": an.id, "modo": an.modo, "status": an.status},
                "falha": {"erro": f"{type(erro).__name__}: {erro}"[:1000],
                          "explicacao": "A avaliação de qualidade não pôde ser concluída. A análise, os achados, a nota e a documentação não foram afetados."},
                "gate": {"resultado": "falha", "etapa": 0, "justificativas": ["A camada de Qualidade e Conformidade falhou nesta execução."],
                         "bloqueantes": [], "ressalvas": [], "consultivo": AVISO_CONSULTIVO},
                "indicadores": {"ict": None, "icv": None}, "politica": None}
    _gravar(db, an, snapshot, "automatica", usuario)


def reaplicar(db: Session, analise_id: int, usuario: str) -> QualidadeAvaliacao:
    """Nova avaliação da MESMA execução com a política vigente. Os fatos (unidades, verificações complementares, escopo) são
    os da avaliação original — nada é reexecutado; só indicadores e classificação são recalculados."""
    _exigir(db)
    an = db.get(Analise, analise_id)
    if an is None:
        raise QualidadeErro("Análise não encontrada.", 404)
    base = db.scalar(select(QualidadeAvaliacao).where(QualidadeAvaliacao.analise_id == analise_id, QualidadeAvaliacao.resultado != "falha")
                     .order_by(QualidadeAvaliacao.id.desc()))
    if base is None:
        raise QualidadeErro("Esta análise não tem avaliação de qualidade para reaplicar a política. Execute uma nova análise em modo Conformidade.", 409)
    pol = politica.vigente(db)
    if pol is None:
        raise QualidadeErro("Não há política do Quality Gate aprovada.", 409)
    if base.politica_id == pol.id:
        raise QualidadeErro(f"A avaliação mais recente desta análise já usa a política vigente (versão {pol.versao}).", 409)
    fatos = {k: v for k, v in base.snapshot.items() if k not in ("politica", "indicadores", "gate", "avaliacao", "esquema", "motor_versao", "aviso")}
    return _gravar(db, an, _aplicar_politica(fatos, pol), "reaplicacao", usuario, base.id)


# ------------------------------------------------------------------ consultas
def _exigir(db: Session) -> None:
    from . import motivo_indisponivel
    if not disponivel(db):
        raise QualidadeErro(motivo_indisponivel(db), 503)


def resumo_dict(av: QualidadeAvaliacao, pareceres: int = 0, revisoes: int = 0) -> dict:
    s = av.snapshot or {}
    g, ind = s.get("gate") or {}, s.get("indicadores") or {}
    return {"id": av.id, "analise_id": av.analise_id, "projeto_id": av.projeto_id, "sequencia": av.sequencia, "origem": av.origem,
            "avaliacao_base_id": av.avaliacao_base_id, "resultado": av.resultado, "resultado_texto": ROTULO_RESULTADO.get(av.resultado, av.resultado),
            "ict": av.ict, "icv": av.icv, "provisorio": bool(ind.get("provisorio")), "politica_versao": av.politica_versao,
            "criado_em": _iso(av.criado_em), "criado_por": av.criado_por, "snapshot_sha256": av.snapshot_sha256,
            "por_estado": ind.get("por_estado") or {}, "justificativas": g.get("justificativas") or [],
            "nao_conformidades": (g.get("nao_conformidades_comprovadas") or {}).get("total"),
            "bloqueantes": len(g.get("bloqueantes") or []), "escopo_tipo": (s.get("escopo") or {}).get("tipo"),
            "escopo_arquivos": len((s.get("escopo") or {}).get("artefatos") or []), "escopo_hash_nomes": (s.get("escopo") or {}).get("hash_nomes"),
            "analise_nome": (s.get("analise") or {}).get("nome") or "", "pareceres": pareceres, "revisoes": revisoes}


def desatualizada(db: Session, av: QualidadeAvaliacao) -> list[str]:
    """Motivos pelos quais a avaliação não reflete mais os artefatos ou os critérios atuais (vazio = atual)."""
    motivos = []
    s = av.snapshot or {}
    pol = politica.vigente(db)
    if pol is not None and av.politica_id != pol.id:
        motivos.append(f"a política vigente é a versão {pol.versao}" + (f" (esta avaliação usou a versão {av.politica_versao})" if av.politica_versao
                                                                       else " (esta avaliação não foi classificada)"))
    mais_nova = db.scalar(select(func.max(QualidadeAvaliacao.id)).where(QualidadeAvaliacao.analise_id == av.analise_id))
    if mais_nova and mais_nova != av.id:
        motivos.append("existe avaliação mais recente desta mesma execução")
    ultima = db.scalar(select(func.max(Analise.id)).where(Analise.projeto_id == av.projeto_id, Analise.modo == "conformidade"))
    if ultima and ultima != av.analise_id:
        motivos.append(f"há execução em modo Conformidade mais recente no projeto (análise nº {ultima})")
    an = db.get(Analise, av.analise_id)
    if an is not None and an.finalizado_em is not None:
        novos = db.scalar(select(func.count()).select_from(Artefato).where(Artefato.projeto_id == av.projeto_id, Artefato.criado_em > an.finalizado_em))
        if novos:
            motivos.append(f"{novos} artefato(s) entraram no projeto depois desta execução")
    if s.get("regras") is not None and av.resultado != "falha":
        antes = {(r["codigo"], r["hash_conteudo"]) for r in s["regras"]}
        agora_ = {(r["codigo"], r["hash_conteudo"]) for r in _regras_oficiais(db)}
        if antes != agora_:
            motivos.append("o conjunto de regras aprovadas e habilitadas mudou desde esta avaliação")
    return motivos


def do_projeto(db: Session, projeto_id: int) -> dict:
    from . import motivo_indisponivel
    if not disponivel(db):
        return {"disponivel": False, "motivo": motivo_indisponivel(db), "avaliacoes": [], "politica_vigente": None, "propostas_pendentes": 0}
    avs = list(db.scalars(select(QualidadeAvaliacao).where(QualidadeAvaliacao.projeto_id == projeto_id).order_by(QualidadeAvaliacao.id.desc())))
    ids = [a.id for a in avs]
    n_par = dict(db.execute(select(QualidadeParecer.avaliacao_id, func.count()).where(QualidadeParecer.avaliacao_id.in_(ids))
                            .group_by(QualidadeParecer.avaliacao_id)).all()) if ids else {}
    n_rev = dict(db.execute(select(QualidadeRevisao.avaliacao_id, func.count()).where(QualidadeRevisao.avaliacao_id.in_(ids))
                            .group_by(QualidadeRevisao.avaliacao_id)).all()) if ids else {}
    pol = politica.vigente(db)
    from ..models import QualidadePolitica
    pend = db.scalar(select(func.count()).select_from(QualidadePolitica).where(QualidadePolitica.situacao == "proposta")) or 0
    lista = [resumo_dict(a, n_par.get(a.id, 0), n_rev.get(a.id, 0)) for a in avs]
    if lista:
        lista[0]["desatualizada"] = desatualizada(db, avs[0])
    conf = db.scalar(select(func.count()).select_from(Analise).where(Analise.projeto_id == projeto_id, Analise.modo == "conformidade")) or 0
    total = db.scalar(select(func.count()).select_from(Analise).where(Analise.projeto_id == projeto_id)) or 0
    return {"disponivel": True, "motivo": "", "avaliacoes": lista, "politica_vigente": politica.dic(pol) if pol else None,
            "propostas_pendentes": pend, "analises_conformidade": conf, "analises": total, "aviso": AVISO_CONSULTIVO}


def obter(db: Session, avaliacao_id: int) -> QualidadeAvaliacao:
    _exigir(db)
    av = db.get(QualidadeAvaliacao, avaliacao_id)
    if av is None:
        raise QualidadeErro("Avaliação de qualidade não encontrada.", 404)
    return av


def revisoes_de(db: Session, avaliacao_id: int) -> list[dict]:
    return [{"id": r.id, "alvo_tipo": r.alvo_tipo, "alvo_chave": r.alvo_chave, "posicao": r.posicao, "posicao_texto": POSICOES.get(r.posicao, r.posicao),
             "justificativa": r.justificativa, "revisado_por": r.revisado_por, "perfil": r.perfil, "criado_em": _iso(r.criado_em)}
            for r in db.scalars(select(QualidadeRevisao).where(QualidadeRevisao.avaliacao_id == avaliacao_id).order_by(QualidadeRevisao.id))]


def pareceres_de(db: Session, avaliacao_id: int) -> list[dict]:
    return [parecer_dict(p) for p in db.scalars(select(QualidadeParecer).where(QualidadeParecer.avaliacao_id == avaliacao_id).order_by(QualidadeParecer.id))]


def parecer_dict(p: QualidadeParecer) -> dict:
    return {"id": p.id, "avaliacao_id": p.avaliacao_id, "numero": p.numero, "conclusao": p.conclusao, "conclusao_texto": CONCLUSOES.get(p.conclusao, p.conclusao),
            "consideracoes": p.consideracoes, "emitido_por": p.emitido_por, "perfil": p.perfil, "emitido_em": _iso(p.emitido_em),
            "pdf_sha256": p.pdf_sha256, "xlsx_sha256": p.xlsx_sha256, "snapshot_sha256": p.snapshot_sha256,
            "revisoes_consideradas": len(p.revisoes_consideradas or [])}


def detalhe(db: Session, avaliacao_id: int) -> dict:
    av = obter(db, avaliacao_id)
    revs, pars = revisoes_de(db, av.id), pareceres_de(db, av.id)
    return {**resumo_dict(av, len(pars), len(revs)), "snapshot": av.snapshot, "revisoes": revs, "pareceres": pars,
            "desatualizada": desatualizada(db, av), "integro": _sha(av.snapshot) == av.snapshot_sha256}


def _nao_conformidades(s: dict) -> dict[str, dict]:
    """Não conformidades comprovadas de um snapshot, por chave ESTÁVEL (independe da versão do artefato e da regra)."""
    out = {}
    for u in s.get("unidades") or []:
        if u["estado"] == "nao_conforme":
            out["R:" + u["chave_estavel"]] = {"tipo": "regra", "codigo": u["regra_codigo"], "objeto": u["objeto"], "artefato": u["artefato_nome"],
                                              "severidade": u["severidade"], "bloqueante": u.get("bloqueante", False), "evidencia": u["evidencia"]}
    for c in s.get("complementares") or []:
        if c["veredito"] == "confirmada" and not c.get("coberta_por_unidade"):
            out["C:" + c["id"]] = {"tipo": "verificacao_complementar", "codigo": c["gatilho"], "objeto": c["alvo"].get("objeto"),
                                   "artefato": c["alvo"].get("artefato_nome"), "severidade": c["severidade"], "bloqueante": c.get("bloqueante", False),
                                   "evidencia": c["justificativa"]}
    for e in s.get("erros_comprovados") or []:
        if not e.get("coberto_por"):
            out["E:" + motor._h(e["codigo"], e.get("artefato_nome"), e.get("objeto"))] = {
                "tipo": "erro_tecnico", "codigo": e["codigo"], "objeto": e.get("objeto"), "artefato": e.get("artefato_nome"),
                "severidade": e["severidade"], "bloqueante": e.get("bloqueante", False), "evidencia": e["evidencia"]}
    return out


def comparar(db: Session, atual_id: int, anterior_id: int) -> dict:
    """Evolução entre duas avaliações do MESMO projeto e de escopos equivalentes (mesmo conjunto de nomes de arquivo)."""
    a, b = obter(db, atual_id), obter(db, anterior_id)
    if a.projeto_id != b.projeto_id:
        raise QualidadeErro("As avaliações são de projetos diferentes.")
    if a.id == b.id:
        raise QualidadeErro("Escolha duas avaliações diferentes.")
    if "falha" in (a.resultado, b.resultado):
        raise QualidadeErro("Uma das avaliações terminou com falha e não tem resultados para comparar.", 409)
    if a.id < b.id:
        a, b = b, a
    sa, sb = a.snapshot, b.snapshot
    equivalente = sa["escopo"]["hash_nomes"] == sb["escopo"]["hash_nomes"]
    if not equivalente:
        na, nb = {x["nome"] for x in sa["escopo"]["artefatos"]}, {x["nome"] for x in sb["escopo"]["artefatos"]}
        return {"equivalente": False, "atual": resumo_dict(a), "anterior": resumo_dict(b),
                "motivo": "Os escopos não são equivalentes: o conjunto de arquivos avaliados é diferente.",
                "so_na_atual": sorted(na - nb)[:50], "so_na_anterior": sorted(nb - na)[:50]}
    xa, xb = _nao_conformidades(sa), _nao_conformidades(sb)
    lista = lambda ks, de: sorted((de[k] for k in ks), key=lambda x: (x["codigo"], str(x["objeto"])))   # noqa: E731
    va = {x["nome"]: x["sha256"] for x in sa["escopo"]["artefatos"]}
    vb = {x["nome"]: x["sha256"] for x in sb["escopo"]["artefatos"]}
    return {"equivalente": True, "atual": resumo_dict(a), "anterior": resumo_dict(b),
            "resolvidas": lista(set(xb) - set(xa), xb), "novas": lista(set(xa) - set(xb), xa), "persistentes": lista(set(xa) & set(xb), xa),
            "arquivos_alterados": sorted(n for n in va if va[n] != vb.get(n)),
            "mesma_politica": a.politica_versao == b.politica_versao,
            "variacao": {"ict": None if a.ict is None or b.ict is None else a.ict - b.ict,
                         "icv": None if a.icv is None or b.icv is None else a.icv - b.icv}}


# ------------------------------------------------------------------ revisão humana
def registrar_revisao(db: Session, avaliacao_id: int, *, alvo_tipo: str, alvo_chave: str, posicao: str, justificativa: str,
                      usuario: str, perfil: str = "") -> dict:
    av = obter(db, avaliacao_id)
    if av.resultado == "falha":
        raise QualidadeErro("Avaliação com falha não tem resultado para revisar.", 409)
    if alvo_tipo not in ("avaliacao", "unidade", "complementar"):
        raise QualidadeErro("Alvo da revisão inválido.")
    if posicao not in POSICOES:
        raise QualidadeErro("Posição inválida: use concordo, discordo, ressalva ou observacao.")
    justificativa = (justificativa or "").strip()
    if len(justificativa) < 5:
        raise QualidadeErro("Descreva a justificativa da revisão (ao menos 5 caracteres).")
    if not (usuario or "").strip():
        raise QualidadeErro("Usuário não identificado: a revisão precisa de autoria.", 401)
    alvo_chave = (alvo_chave or "").strip()
    s = av.snapshot
    if alvo_tipo == "unidade" and alvo_chave not in {u["chave"] for u in s.get("unidades") or []} | {u["chave"] for u in s.get("informativas") or []}:
        raise QualidadeErro("Unidade de avaliação não encontrada nesta avaliação.", 404)
    if alvo_tipo == "complementar" and alvo_chave not in {c["id"] for c in s.get("complementares") or []}:
        raise QualidadeErro("Verificação complementar não encontrada nesta avaliação.", 404)
    r = QualidadeRevisao(avaliacao_id=av.id, alvo_tipo=alvo_tipo, alvo_chave="" if alvo_tipo == "avaliacao" else alvo_chave[:80],
                         posicao=posicao, justificativa=justificativa[:4000], revisado_por=usuario.strip()[:120], perfil=(perfil or "")[:40],
                         criado_em=agora())
    db.add(r)
    db.commit()
    return revisoes_de(db, av.id)[-1]


# ------------------------------------------------------------------ entregáveis
def contagem_nc(s: dict) -> dict:
    """Não conformidades comprovadas do snapshot: a contagem gravada pelo Quality Gate ou, nas avaliações sem ela, a mesma
    contagem derivada do próprio conteúdo. Usada pela visão geral do QA, pela aba, pelo PDF e pelo Excel."""
    g = (s.get("gate") or {}).get("nao_conformidades_comprovadas")
    if g:
        return g
    nc = _nao_conformidades(s)
    por = {"regras": sum(1 for k in nc if k.startswith("R:")), "verificacoes_complementares": sum(1 for k in nc if k.startswith("C:")),
           "erros_tecnicos": sum(1 for k in nc if k.startswith("E:"))}
    return {**por, "total": len(nc)}


def situacao_do_documento(revisoes: int, emissao: dict | None) -> str:
    """Como o documento exportado se identifica: emissão formal, ou avaliação automatizada (revisada ou não) sem emissão."""
    if emissao:
        return f"Parecer {emissao['numero']} emitido formalmente"
    if revisoes:
        return f"Avaliação automatizada com {revisoes} revisão(ões) humana(s) registrada(s), NÃO EMITIDA FORMALMENTE"
    return "Avaliação automatizada NÃO REVISADA e NÃO EMITIDA FORMALMENTE"


def _meta(db: Session, av: QualidadeAvaliacao, emissao: dict | None = None) -> dict:
    revs = revisoes_de(db, av.id)
    return {"avaliacao": {"id": av.id, "sequencia": av.sequencia, "criado_em": _iso(av.criado_em), "snapshot_sha256": av.snapshot_sha256,
                          "origem": av.origem},
            "revisoes": revs, "emissao": emissao, "desatualizada": desatualizada(db, av),
            "situacao_documento": situacao_do_documento(len(revs), emissao), "nao_conformidades": contagem_nc(av.snapshot or {})}


def da_analise(db: Session, an: Analise) -> dict:
    """Qualidade e Conformidade da execução CONSULTADA (não a última do projeto), para a visão geral do QA. Só lê o que já
    está gravado: é a mesma avaliação que a aba do projeto, o PDF e o Excel usam — nada é recalculado aqui."""
    from . import motivo_indisponivel
    base = {"analise_id": an.id, "projeto_id": an.projeto_id, "avaliacao": None, "aviso": AVISO_CONSULTIVO}
    if not disponivel(db):
        return {**base, "situacao": "indisponivel", "mensagem": motivo_indisponivel(db)}
    if an.modo != "conformidade":
        return {**base, "situacao": "diagnostico", "mensagem": "Esta execução foi realizada em modo Diagnóstico. Os indicadores de conformidade e o Quality Gate estão "
                "disponíveis nas análises realizadas em modo Conformidade."}
    avs = list(db.scalars(select(QualidadeAvaliacao).where(QualidadeAvaliacao.analise_id == an.id).order_by(QualidadeAvaliacao.id)))
    if not avs:
        return {**base, "situacao": "anterior", "mensagem": "Esta execução é anterior à camada de Qualidade e Conformidade e não tem avaliação. "
                "Execute uma nova análise em modo Conformidade para obtê-la."}
    av = avs[-1]
    s = av.snapshot or {}
    if av.resultado == "falha":
        return {**base, "situacao": "falha", "avaliacao": resumo_dict(av), "erro": (s.get("falha") or {}).get("erro", ""),
                "mensagem": "A avaliação de qualidade desta execução falhou. A análise, os achados, a nota e a documentação não foram afetados."}
    revs, pars = revisoes_de(db, av.id), pareceres_de(db, av.id)
    g, ind, pol = s.get("gate") or {}, s.get("indicadores") or {}, s.get("politica")
    pe = ind.get("por_estado") or {}
    vigente = politica.vigente(db)
    return {**base, "situacao": "classificada" if av.resultado in RESULTADOS_DO_GATE else "sem_politica",
            "mensagem": "" if pol else "Ainda não há política do Quality Gate aprovada: os índices são provisórios e não há classificação.",
            "avaliacao": {**resumo_dict(av, len(pars), len(revs)),
                          "conformes": pe.get("conforme", 0), "nao_conformes": pe.get("nao_conforme", 0), "nao_avaliadas": pe.get("nao_avaliado", 0),
                          "parciais": pe.get("parcialmente_avaliado", 0), "erros_de_execucao": pe.get("erro_execucao", 0), "nao_aplicaveis": pe.get("nao_aplicavel", 0),
                          "nao_conformidades": contagem_nc(s)["total"],
                          "bloqueantes": len(g.get("bloqueantes") or []), "justificativa": " ".join(g.get("justificativas") or []),
                          "politica": None if not pol else {"versao": pol["versao"], "aprovada_por": pol.get("aprovada_por"), "aprovada_em": pol.get("aprovada_em"),
                                                            "limites": {"ict": pol["parametros"]["ict"], "icv": pol["parametros"]["icv"]}},
                          "revisao": {"quantidade": len(revs), "ultima": revs[-1] if revs else None,
                                      "texto": (f"{len(revs)} revisão(ões) registrada(s); a mais recente por {revs[-1]['revisado_por']}: {revs[-1]['posicao_texto']}"
                                                if revs else "Não revisada por uma pessoa")},
                          "pareceres_emitidos": pars, "parecer_vigente": pars[-1] if pars else None,
                          "situacao_documento": situacao_do_documento(len(revs), pars[-1] if pars else None),
                          "versoes_da_avaliacao": len(avs), "desatualizada": desatualizada(db, av),
                          "pode_reaplicar": vigente is not None and av.politica_id != vigente.id},
            "politica_vigente": vigente.versao if vigente else None}


def exportar(db: Session, avaliacao_id: int, formato: str) -> tuple[bytes, str]:
    """PRÉVIA do Parecer (pdf) ou da Matriz (xlsx): não é emissão formal e não é guardada."""
    av = obter(db, avaliacao_id)
    if av.resultado == "falha":
        raise QualidadeErro("Avaliação com falha não tem resultado para exportar.", 409)
    meta = _meta(db, av)
    base = f"projeto{av.projeto_id}_avaliacao{av.sequencia}"
    if formato == "pdf":
        from . import parecer_pdf
        return parecer_pdf.gerar(av.snapshot, meta), f"previa_parecer_{base}.pdf"
    from . import matriz_xlsx
    return matriz_xlsx.gerar(av.snapshot, meta), f"previa_matriz_{base}.xlsx"


def emitir(db: Session, avaliacao_id: int, *, conclusao: str, consideracoes: str, usuario: str, perfil: str = "") -> dict:
    """Emissão FORMAL: parecer numerado, com a conclusão de quem emite. Gera e guarda o PDF e o Excel do mesmo snapshot."""
    from ..storage import get_storage
    from . import matriz_xlsx, parecer_pdf
    av = obter(db, avaliacao_id)
    if av.resultado not in RESULTADOS_DO_GATE:
        raise QualidadeErro("Só avaliações classificadas pelo Quality Gate (com política aprovada) podem ter parecer emitido.", 409)
    if conclusao not in CONCLUSOES:
        raise QualidadeErro("Conclusão inválida: use ratifica, ratifica_com_ressalvas ou nao_ratifica.")
    consideracoes = (consideracoes or "").strip()
    if conclusao != "ratifica" and len(consideracoes) < 10:
        raise QualidadeErro("Descreva as considerações (ao menos 10 caracteres) quando a conclusão não for a ratificação simples.")
    if not (usuario or "").strip():
        raise QualidadeErro("Usuário não identificado: a emissão precisa de autoria.", 401)
    if _sha(av.snapshot) != av.snapshot_sha256:
        raise QualidadeErro("O conteúdo da avaliação não confere com o hash registrado: emissão recusada.", 409)
    quando = agora()
    seq = (db.scalar(select(func.count()).select_from(QualidadeParecer).where(QualidadeParecer.numero.like(f"PCT-{quando.year}-%"))) or 0) + 1
    numero = f"PCT-{quando.year}-{seq:04d}"
    emissao = {"numero": numero, "emitido_por": usuario.strip()[:120], "perfil": perfil or "", "emitido_em": _iso(quando),
               "conclusao": conclusao, "conclusao_texto": CONCLUSOES[conclusao], "consideracoes": consideracoes[:4000]}
    meta = _meta(db, av, emissao)
    pdf, xlsx = parecer_pdf.gerar(av.snapshot, meta), matriz_xlsx.gerar(av.snapshot, meta)
    st = get_storage()
    c_pdf = st.salvar_derivado(f"qualidade/pareceres/{numero}.pdf", pdf)
    c_xlsx = st.salvar_derivado(f"qualidade/pareceres/{numero}.xlsx", xlsx)
    p = QualidadeParecer(avaliacao_id=av.id, numero=numero, conclusao=conclusao, consideracoes=consideracoes[:4000],
                         revisoes_consideradas=[r["id"] for r in meta["revisoes"]], snapshot_sha256=av.snapshot_sha256,
                         pdf_sha256=hashlib.sha256(pdf).hexdigest(), xlsx_sha256=hashlib.sha256(xlsx).hexdigest(),
                         pdf_caminho=c_pdf, xlsx_caminho=c_xlsx, emitido_por=emissao["emitido_por"], perfil=(perfil or "")[:40], emitido_em=quando)
    db.add(p)
    db.commit()
    return parecer_dict(p)


def arquivo_do_parecer(db: Session, parecer_id: int, formato: str) -> tuple[bytes, str, QualidadeParecer]:
    from ..storage import get_storage
    _exigir(db)
    p = db.get(QualidadeParecer, parecer_id)
    if p is None:
        raise QualidadeErro("Parecer não encontrado.", 404)
    caminho, esperado = (p.pdf_caminho, p.pdf_sha256) if formato == "pdf" else (p.xlsx_caminho, p.xlsx_sha256)
    try:
        dados = get_storage().ler(caminho)
    except OSError as e:
        raise QualidadeErro("O arquivo do parecer não está no armazenamento.", 410) from e
    if hashlib.sha256(dados).hexdigest() != esperado:
        raise QualidadeErro("O arquivo guardado não confere com o hash registrado na emissão.", 409)
    return dados, f"{p.numero}.{'pdf' if formato == 'pdf' else 'xlsx'}", p
