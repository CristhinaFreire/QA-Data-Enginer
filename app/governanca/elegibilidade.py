"""Padrões e Regras → QA: quais regras valem como CONFORMIDADE numa análise, e com qual conteúdo.

Elegibilidade é CALCULADA a cada análise; não existe botão de publicar nem de ativar. Uma regra entra como conformidade
quando, ao mesmo tempo:

  1. tem uma versão APROVADA (avaliação registrada no histórico, última decisão para aquele conteúdo);
  2. tem validador no código;
  3. essa versão tem VALIDAÇÃO TÉCNICA aprovada (casos positivos e negativos executados e registrados);
  4. a implementação atual do validador é a mesma que foi validada (assinatura do código);
  5. o critério executado é o da versão aprovada — o CONTEÚDO guardado na própria avaliação, não a linha atual da regra.

O ponto 5 é o que dá versão operacional de verdade: se a regra for alterada depois, a versão aprovada e validada continua
sendo a executada, a partir da cópia do conteúdo gravada na avaliação, até que a nova versão seja aprovada e validada.

Os campos antigos ``status`` e ``ativa`` não são usados para decidir conformidade e não são alterados aqui. Regra pendente
ou rejeitada nunca vira conformidade. Só leitura: este módulo não grava nada.
"""
from __future__ import annotations

import hashlib
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

from . import integridade, validadores

EV_AVALIACAO = "avaliacao"
EV_VALIDACAO = "validacao_tecnica"
RAIZ_APP = Path(__file__).resolve().parent.parent
# Arquivos cujo código decide o resultado de uma verificação: motor, critérios, diagnósticos, leitura dos artefatos.
ARQUIVOS_DA_IMPLEMENTACAO = ("rules/engine.py", "rules/nomenclatura.py", "analysis/diagnosticos.py", "analysis/catalogo.py",
                             "analysis/sql_lexer.py", "analysis/sql_parser.py", "analysis/odi_parser.py",
                             "ingestion/detectors.py", "ingestion/extractors.py")
# Regra de conformidade × diagnóstico embutido que aponta a mesma ocorrência (além das regras do tipo "builtin").
SOBREPOSICOES = {"SQL-001": ("DIAG-SQL-005",)}
ROTULO_CONFORMIDADE = "Regra aprovada (aprovação declarada) e validada por testes — critério de conformidade"


@lru_cache(maxsize=1)
def _registro() -> dict:
    return validadores.registro()


@lru_cache(maxsize=1)
def hash_da_implementacao() -> str:
    """SHA-256 do código que executa as verificações (finais de linha normalizados). Muda se qualquer um desses arquivos mudar."""
    h = hashlib.sha256()
    for rel in ARQUIVOS_DA_IMPLEMENTACAO:
        h.update(rel.encode())
        h.update((RAIZ_APP / rel).read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def assinatura_do_validador(verificacao: dict | None) -> dict | None:
    """Identificação do validador da regra e da implementação atual. ``None`` se a regra não tem validador no código."""
    reg = _registro()
    chaves, falta = validadores.validadores_da_regra(verificacao, reg)
    if falta or not chaves:
        return None
    return {"validadores": [{"chave": k, "hash_codigo": reg[k].hash_codigo} for k in chaves], "implementacao": hash_da_implementacao()}


def aprovacoes_vigentes(eventos: list[dict]) -> list[dict]:
    """Avaliações "aprovada" que continuam valendo (são a ÚLTIMA decisão registrada para aquele conteúdo), da mais nova para a mais antiga."""
    ultima_por_hash: dict[str, dict] = {}
    for e in eventos:
        if e["evento"] == EV_AVALIACAO and (e["snapshot"] or {}).get("hash_conteudo"):
            ultima_por_hash[e["snapshot"]["hash_conteudo"]] = e
    vigentes = [e for e in ultima_por_hash.values() if (e["snapshot"] or {}).get("decisao") == "aprovada"]
    return sorted(vigentes, key=lambda e: e["id"], reverse=True)


def validacao_do_conteudo(eventos: list[dict], hash_conteudo: str, assinatura: dict | None) -> dict:
    """Situação da validação técnica de um conteúdo: vigente, ou por que não."""
    ultimas = [e for e in eventos if e["evento"] == EV_VALIDACAO and (e["snapshot"] or {}).get("hash_conteudo") == hash_conteudo]
    if assinatura is None:
        return {"vigente": False, "motivo": "a regra não tem validador no código", "evento": None}
    if not ultimas:
        return {"vigente": False, "motivo": "a verificação automática desta versão ainda não foi executada", "evento": None}
    e = ultimas[-1]
    s = e["snapshot"] or {}
    if s.get("resultado") != "aprovada":
        return {"vigente": False, "evento": e, "motivo": ("a aplicação ainda não comprova o validador deste critério" if s.get("categoria") == "aguardando_aplicacao"
                                                          else "a última verificação automática deste conteúdo falhou")}
    if s.get("assinatura") != assinatura:
        return {"vigente": False, "motivo": "o código do validador mudou depois da verificação (a aplicação foi atualizada): a verificação precisa ser executada de novo", "evento": e}
    return {"vigente": True, "motivo": "", "evento": e}


def versao_em_execucao(eventos: list[dict], hash_atual: str) -> dict | None:
    """A versão que o QA usa como conformidade: a aprovação vigente mais recente cujo conteúdo tem validação técnica vigente.

    Se a última decisão sobre o conteúdo ATUAL da regra foi "rejeitada", nada é executado como conformidade."""
    ultima_do_atual = None
    for e in eventos:
        if e["evento"] == EV_AVALIACAO and (e["snapshot"] or {}).get("hash_conteudo") == hash_atual:
            ultima_do_atual = e
    if ultima_do_atual is not None and (ultima_do_atual["snapshot"] or {}).get("decisao") == "rejeitada":
        return None
    for ap in aprovacoes_vigentes(eventos):
        s = ap["snapshot"] or {}
        conteudo = s.get("conteudo_avaliado")
        if not integridade.tem_conteudo(conteudo) or integridade.hash_conteudo(conteudo) != s["hash_conteudo"]:
            continue  # sem a cópia íntegra do conteúdo aprovado não há o que executar
        assinatura = assinatura_do_validador(conteudo.get("verificacao"))
        val = validacao_do_conteudo(eventos, s["hash_conteudo"], assinatura)
        if not val["vigente"]:
            continue
        vs = val["evento"]["snapshot"]
        return {"conteudo": conteudo, "hash_conteudo": s["hash_conteudo"], "versao": s.get("versao", ap["versao"]),
                "conteudo_e_o_atual": s["hash_conteudo"] == hash_atual,
                "aprovacao": {"evento_id": ap["id"], "declarado_por": s.get("declarado_por") or ap["alterado_por"], "tipo": "declarada",
                              "quando": str(ap["criado_em"])},
                "validacao_tecnica": {"evento_id": val["evento"]["id"], "quando": str(val["evento"]["criado_em"]),
                                      "casos": len(vs.get("casos") or []), "positivos": vs.get("positivos"), "negativos": vs.get("negativos"),
                                      "implementacao": assinatura["implementacao"]},
                "validadores": [v["chave"] for v in assinatura["validadores"]]}
    return None


# ------------------------------------------------------------------ uso pelo QA (lê pela sessão da análise; não grava)
def _eventos_por_regra(db) -> dict[int, list[dict]]:
    from sqlalchemy import select

    from ..models import RegraVersao
    out: dict[int, list[dict]] = {}
    q = select(RegraVersao).where(RegraVersao.evento.in_((EV_AVALIACAO, EV_VALIDACAO))).order_by(RegraVersao.id)
    for v in db.scalars(q):
        out.setdefault(v.regra_id, []).append({"id": v.id, "regra_id": v.regra_id, "versao": v.versao, "evento": v.evento,
                                               "snapshot": v.snapshot, "alterado_por": v.alterado_por, "criado_em": v.criado_em})
    return out


def _como_regra(r, ex: dict) -> SimpleNamespace:
    """Objeto com os mesmos atributos que o QA lê de uma regra, preenchido com o CONTEÚDO APROVADO."""
    c = ex["conteudo"]
    try:
        quando = datetime.fromisoformat(ex["aprovacao"]["quando"])
    except ValueError:
        quando = None
    return SimpleNamespace(
        id=r.id, codigo=r.codigo, titulo=c.get("titulo") or r.titulo, descricao=c.get("descricao") or "",
        versao=ex["versao"], status="aprovada", severidade=c.get("severidade") or r.severidade,
        justificativa=c.get("justificativa") or "", exemplo_conforme=c.get("exemplo_conforme") or "",
        verificacao=c["verificacao"], ativa=True, responsavel_aprovacao=f"{ex['aprovacao']['declarado_por']} (aprovação declarada)",
        aprovado_em=quando, rotulo_oficial=ROTULO_CONFORMIDADE,
        evidencia={"origem": "conformidade", "hash_conteudo": ex["hash_conteudo"], "criterio": c["verificacao"],
                   "validadores": ex["validadores"], "aprovacao": ex["aprovacao"], "validacao_tecnica": ex["validacao_tecnica"],
                   "conteudo_e_o_atual": ex["conteudo_e_o_atual"]})


def regras_em_conformidade(db) -> list[SimpleNamespace]:
    from sqlalchemy import select

    from ..models import Regra
    from ..rules import service
    eventos = _eventos_por_regra(db)
    if not eventos:
        return []
    out = []
    for r in db.scalars(select(Regra).where(Regra.id.in_(list(eventos))).order_by(Regra.codigo)):
        ex = versao_em_execucao(eventos[r.id], integridade.hash_conteudo(service.snapshot(r)))
        if ex is not None:
            out.append(_como_regra(r, ex))
    return out


def aplicar(db, regras_do_diagnostico: list) -> list:
    """Lista final de regras da análise: as elegíveis entram como conformidade (uma vez, com o conteúdo aprovado) e tomam o
    lugar da mesma regra na seleção do diagnóstico; as demais ficam como estavam."""
    conformes = regras_em_conformidade(db)
    if not conformes:
        return regras_do_diagnostico
    ids = {r.id for r in conformes}
    restantes = [r for r in regras_do_diagnostico if r.id not in ids]
    return sorted(restantes + conformes, key=lambda r: r.codigo)


def deduplicar(diag: list[dict], achados_regra: list[dict], regras: list) -> list[dict]:
    """Quando uma regra de CONFORMIDADE e um diagnóstico embutido apontam a mesma ocorrência, fica só o achado da regra,
    com a indicação de que o diagnóstico também a identificou. Sem regra de conformidade, nada muda."""
    cobre: dict[str, tuple] = {}
    for r in regras:
        if not getattr(r, "evidencia", None):
            continue
        v = r.verificacao or {}
        codigos = SOBREPOSICOES.get(r.codigo, ()) + ((str(v.get("verificacao", "")).upper(),) if v.get("tipo") == "builtin" else ())
        if codigos:
            cobre[r.codigo] = tuple(c for c in codigos if c)
    if not cobre:
        return diag
    remover: set[int] = set()
    anterior: dict[tuple, int] = {}  # (regra, artefato) -> linha da ocorrência anterior da mesma regra
    for a in sorted(achados_regra, key=lambda x: (str(x.get("codigo")), x.get("artefato_id") or 0, x.get("linha") or 0)):
        if a.get("classificacao") != "nao_conforme" or a.get("codigo") not in cobre:
            continue
        chave = (a["codigo"], a.get("artefato_id"))
        linha_a, desde = a.get("linha"), anterior.get(chave, 0)
        candidatos = []
        for i, d in enumerate(diag):
            if i in remover or not str(d.get("codigo", "")).upper().startswith(cobre[a["codigo"]]) or d.get("artefato_id") != a.get("artefato_id"):
                continue
            linha_d = d.get("linha")
            if (linha_d is not None and linha_d == linha_a) or (d.get("objeto") and d.get("objeto") == a.get("objeto")):
                candidatos.append((0, i))        # mesma linha ou mesmo objeto
            elif linha_d is not None and linha_a is not None and desde < linha_d <= linha_a:
                candidatos.append((linha_a - linha_d, i))  # o diagnóstico marca o início do comando que contém a ocorrência
        if candidatos:
            _, i = min(candidatos)
            remover.add(i)
            a["justificativa"] = (a.get("justificativa", "") + f" Ocorrência também identificada pelo diagnóstico técnico {diag[i]['codigo']}; "
                                  "apresentada uma única vez, como conformidade.").strip()
        if linha_a is not None:
            anterior[chave] = linha_a
    return [d for i, d in enumerate(diag) if i not in remover]
