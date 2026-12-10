"""Regras do catálogo que NÃO entraram numa análise, com o motivo. Só leitura; não muda critério nem achado.

O QA já registra as regras utilizadas (``analises.regras_utilizadas``). Aqui fica o complemento, para o usuário não
precisar adivinhar por que uma regra aprovada não gerou resultado: pendente de aprovação, sem validador, sem casos de
teste, validação reprovada ou desatualizada.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .governanca import elegibilidade, integridade, validacao_tecnica
from .models import Regra, RegraVersao
from .rules import service

MOTIVOS = {
    "pendente_de_aprovacao": "pendente de aprovação e desligada do diagnóstico",
    "rejeitada": "versão atual rejeitada",
    "sem_validador": "aprovada, sem validador compatível com o critério",
    "sem_casos_de_teste": "aprovada, sem casos de teste para a validação técnica",
    "validacao_reprovada": "aprovada, com validação técnica reprovada",
    "aguardando_validacao": "aprovada, aguardando validação técnica",
    "descontinuada": "descontinuada",
    "fora_do_modo": "não se aplica ao modo desta análise",
}


def nao_utilizadas(db: Session, utilizadas: list[dict]) -> dict:
    usadas = {u.get("id") for u in utilizadas or []}
    eventos: dict[int, list[dict]] = {}
    q = select(RegraVersao).where(RegraVersao.evento.in_((elegibilidade.EV_AVALIACAO, elegibilidade.EV_VALIDACAO))).order_by(RegraVersao.id)
    for v in db.scalars(q):
        eventos.setdefault(v.regra_id, []).append({"id": v.id, "regra_id": v.regra_id, "versao": v.versao, "evento": v.evento,
                                                   "snapshot": v.snapshot, "alterado_por": v.alterado_por, "criado_em": v.criado_em})
    itens = []
    for r in db.scalars(select(Regra).order_by(Regra.codigo)):
        if r.id in usadas:
            continue
        conteudo = service.snapshot(r)
        h = integridade.hash_conteudo(conteudo)
        evs = eventos.get(r.id, [])
        ultima = next((e for e in reversed(evs) if e["evento"] == elegibilidade.EV_AVALIACAO
                       and (e["snapshot"] or {}).get("hash_conteudo") == h), None)
        decisao = (ultima["snapshot"] or {}).get("decisao") if ultima else None
        if r.status == "descontinuada":
            motivo = "descontinuada"
        elif decisao == "rejeitada":
            motivo = "rejeitada"
        elif decisao != "aprovada":
            motivo = "pendente_de_aprovacao" if not r.ativa else "fora_do_modo"
        else:
            assinatura = elegibilidade.assinatura_do_validador(r.verificacao)
            val = elegibilidade.validacao_do_conteudo(evs, h, assinatura)
            if assinatura is None:
                motivo = "sem_validador"
            elif val["evento"] is not None and (val["evento"]["snapshot"] or {}).get("resultado") == "reprovada":
                motivo = "validacao_reprovada"
            elif not validacao_tecnica.suficientes(r.codigo, conteudo):
                motivo = "sem_casos_de_teste"
            else:
                motivo = "aguardando_validacao"
        itens.append({"id": r.id, "codigo": r.codigo, "titulo": r.titulo, "versao": r.versao, "motivo": motivo,
                      "motivo_texto": MOTIVOS[motivo]})
    por_motivo: dict[str, int] = {}
    for i in itens:
        por_motivo[i["motivo"]] = por_motivo.get(i["motivo"], 0) + 1
    return {"total": len(itens), "por_motivo": por_motivo, "itens": itens}
