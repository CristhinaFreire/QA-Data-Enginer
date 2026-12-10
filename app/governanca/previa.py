"""Prévia (somente leitura) da carga inicial de governança.

Monta, a partir do banco, o que a rotina de inicialização gravará quando as tabelas de governança existirem.
Enquanto a migração estiver suspensa, o resultado é apenas um documento: NADA é gravado no banco.

Garantias (conferidas por ``verificacoes`` e pelos testes):
  * uma linha por regra existente, todas com status institucional ``proposta`` (o status atual fica registrado
    como ``status_legado``, sem promoção);
  * a habilitação técnica (``ativa``) é copiada sem alteração;
  * nenhuma regra é criada: as candidatas da auditoria não entram;
  * nenhuma aprovação, homologação, decisão ou publicação é produzida;
  * o resultado é determinístico: duas execuções sobre o mesmo banco dão o mesmo ``hash_plano``.
"""
from __future__ import annotations

import json
import sqlite3

from . import integridade, validadores

STATUS_INSTITUCIONAL_INICIAL = "proposta"
STATUS_PROIBIDOS = {"aprovada", "aprovada_tecnicamente", "homologada", "publicada", "vigente"}
TABELAS_GOVERNANCA = ("regras_governanca", "versoes_integridade", "fontes_documentais", "regras_fontes", "regras_relacoes",
                      "validadores", "regras_validadores", "calibracoes", "analises_rastreabilidade", "achados_rastreabilidade")
EVENTOS_REVISAO = ("revisao_proposta", "revisao_aceita", "revisao_rejeitada")
NAO_CONFERIDA = "não conferida por pessoa"


def _json(texto):
    return json.loads(texto) if isinstance(texto, (str, bytes)) else texto


def _regras(conn: sqlite3.Connection) -> list[dict]:
    cur = conn.execute("SELECT id, codigo, titulo, descricao, categoria, status, severidade, justificativa, evidencias, "
                       "exemplo_conforme, exemplo_nao_conforme, verificacao, ativa, versao, origem FROM regras ORDER BY id")
    cols = [c[0] for c in cur.description]
    out = []
    for linha in cur.fetchall():
        r = dict(zip(cols, linha))
        r["verificacao"] = _json(r["verificacao"]) or {}
        r["ativa"] = bool(r["ativa"])
        out.append(r)
    return out


def _eventos(conn: sqlite3.Connection) -> list[dict]:
    cur = conn.execute("SELECT id, regra_id, versao, evento, snapshot, alterado_por, motivo, criado_em "
                       "FROM regras_versoes ORDER BY id")
    cols = [c[0] for c in cur.description]
    out = []
    for linha in cur.fetchall():
        e = dict(zip(cols, linha))
        e["snapshot"] = _json(e["snapshot"])
        out.append(e)
    return out


def _revisoes_pendentes(eventos: list[dict]) -> dict[int, int]:
    propostas, decididas = {}, set()
    for e in eventos:
        if e["evento"] not in EVENTOS_REVISAO:
            continue
        chave = (e["regra_id"], (e["snapshot"] or {}).get("revisao"))
        if e["evento"] == "revisao_proposta":
            propostas[chave] = e["regra_id"]
        else:
            decididas.add(chave)
    out: dict[int, int] = {}
    for chave, rid in propostas.items():
        if chave not in decididas:
            out[rid] = out.get(rid, 0) + 1
    return out


def montar(conn: sqlite3.Connection, apontamentos: dict | None = None) -> dict:
    """Plano da carga inicial. ``conn`` é usada só para SELECT."""
    ap = apontamentos if apontamentos is not None else validadores.apontamentos_auditoria()
    corr, parciais = ap.get("correspondencias") or {}, ap.get("cobertura_parcial") or {}
    reg = validadores.registro()
    regras, eventos = _regras(conn), _eventos(conn)
    por_id = {r["id"]: r for r in regras}
    pendentes = _revisoes_pendentes(eventos)
    existentes = [t for t in TABELAS_GOVERNANCA
                  if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone()]

    regras_gov, regras_val = [], []
    for r in regras:
        regras_gov.append({
            "regra_id": r["id"], "codigo": r["codigo"], "status_institucional": STATUS_INSTITUCIONAL_INICIAL,
            "status_legado": r["status"], "habilitada_diagnostico": r["ativa"], "versao_atual": r["versao"],
            "hash_conteudo_atual": integridade.hash_conteudo(r), "categoria": r["categoria"], "origem_cadastro": r["origem"],
            "agente_relacionado": "QA", "responsavel_tecnico": None, "revisoes_pendentes": pendentes.get(r["id"], 0)})
        sit = validadores.situacao_da_regra(r["codigo"], r["verificacao"], reg, parciais)
        regras_val.append({"regra_id": r["id"], "codigo": r["codigo"], "versao": r["versao"], **sit})

    versoes = []
    for e in eventos:
        snap = e["snapshot"]
        versoes.append({
            "regra_versao_id": e["id"], "regra_id": e["regra_id"], "codigo": por_id[e["regra_id"]]["codigo"],
            "versao": e["versao"], "evento": e["evento"], "hash_evento": integridade.hash_evento(e),
            "hash_conteudo": integridade.hash_conteudo(snap) if integridade.tem_conteudo(snap) else None,
            "origem_evento": "sistema" if e["alterado_por"] == "sistema" else "pessoa (identidade não verificada)"})

    fontes: dict[str, dict] = {}
    regras_fontes = []
    for e in eventos:
        if e["evento"] != "vinculo_fonte":
            continue
        f = (e["snapshot"] or {}).get("fonte") or {}
        fid = str(f.get("id") or "")
        if fid and fid not in fontes:
            fontes[fid] = {"chave": fid, "titulo": f.get("titulo") or f.get("documento") or fid,
                           "versao_documento": f.get("versao"), "data_documento": f.get("data"), "sha256": f.get("sha256"),
                           "situacao_na_origem": f.get("status") or f.get("situacao") or "não declarada",
                           "registro": "catálogo da aplicação"}
        rid = e["regra_id"]
        diverge = pendentes.get(rid, 0) > 0
        regras_fontes.append({
            "regra_id": rid, "codigo": por_id[rid]["codigo"], "versao": e["versao"], "fonte": fid,
            "secao": str(f.get("secao") or ""), "relacao_registrada": (e["snapshot"] or {}).get("relacao"),
            "correspondencia": "parcial" if diverge else "não verificada",
            "nota": ("Há revisão proposta pendente: o texto atual difere do documento. " if diverge else "")
                    + ((e["snapshot"] or {}).get("nota") or ""),
            "registro": "catálogo da aplicação", "conferencia": NAO_CONFERIDA, "evento_id": e["id"]})
    for r in regras:
        c = corr.get(r["codigo"])
        if not c or c["correspondencia"] == "sem_fonte":
            continue
        for ref in c["referencias"]:
            chave = "DocAgente:" + ref["documento"]
            fontes.setdefault(chave, {"chave": chave, "titulo": ref["documento"], "versao_documento": None,
                                      "data_documento": None, "sha256": None, "situacao_na_origem": "não declarada",
                                      "registro": "auditoria de 23/11/2026"})
            regras_fontes.append({
                "regra_id": r["id"], "codigo": r["codigo"], "versao": r["versao"], "fonte": chave, "secao": ref["secao"],
                "relacao_registrada": None, "correspondencia": c["correspondencia"], "nota": "",
                "registro": "auditoria de 23/11/2026", "conferencia": NAO_CONFERIDA, "evento_id": None})
    com_fonte = {x["regra_id"] for x in regras_fontes}
    sem_fonte = [{"regra_id": r["id"], "codigo": r["codigo"],
                  "apontamento": "sem fonte identificada pela auditoria" if (corr.get(r["codigo"]) or {}).get("correspondencia") == "sem_fonte"
                  else "fonte não verificada"} for r in regras if r["id"] not in com_fonte]

    usados = sorted({k for x in regras_val for k in x["validadores"]})
    plano = {
        "regras_governanca": regras_gov,
        "versoes_integridade": versoes,
        "fontes_documentais": [fontes[k] for k in sorted(fontes)],
        "regras_fontes": regras_fontes,
        "regras_sem_fonte": sem_fonte,
        "validadores": [reg[k].dict() for k in sorted(reg)],
        "regras_validadores": regras_val,
    }
    verificacoes = {
        "uma_linha_por_regra": len(regras_gov) == len(regras) == len({x["regra_id"] for x in regras_gov}),
        "todas_como_proposta": all(x["status_institucional"] == STATUS_INSTITUCIONAL_INICIAL for x in regras_gov),
        "nenhum_status_de_aprovacao": not any(x["status_institucional"] in STATUS_PROIBIDOS for x in regras_gov),
        "habilitacao_preservada": all(x["habilitada_diagnostico"] == por_id[x["regra_id"]]["ativa"] for x in regras_gov),
        "um_hash_por_evento": len(versoes) == len(eventos) == len({x["regra_versao_id"] for x in versoes}),
        "conteudo_atual_confere_com_historico": _confere_historico(regras_gov, versoes),
        "vinculos_apontam_para_regras_existentes": all(x["regra_id"] in por_id for x in regras_fontes + regras_val),
        "vinculos_apontam_para_fontes_do_plano": all(x["fonte"] in fontes for x in regras_fontes),
        "validadores_usados_existem_no_registro": all(k in reg for k in usados),
        "nenhum_validador_calibrado": not any(x["situacao"] == "calibrado" for x in regras_val),
        "nenhuma_regra_criada": {x["codigo"] for x in regras_gov} == {r["codigo"] for r in regras},
        "nenhuma_aprovacao_ou_publicacao": not ({"decisoes", "pareceres", "publicacoes_catalogo", "publicacao_itens"} & set(plano)),
    }
    return {
        "algoritmo_hash": integridade.ALGORITMO,
        "modo": "prévia — nada foi gravado",
        "origem_apontamentos": ap.get("origem"),
        "base": {"user_version": conn.execute("PRAGMA user_version").fetchone()[0], "regras": len(regras),
                 "eventos_historico": len(eventos), "tabelas_governanca_existentes": existentes},
        "resumo": {
            "regras": len(regras_gov),
            "habilitadas_no_diagnostico": sum(1 for x in regras_gov if x["habilitada_diagnostico"]),
            "desabilitadas": sum(1 for x in regras_gov if not x["habilitada_diagnostico"]),
            "por_status_institucional": _contar(regras_gov, "status_institucional"),
            "por_status_legado": _contar(regras_gov, "status_legado"),
            "eventos_com_hash": len(versoes), "eventos_por_tipo": _contar(versoes, "evento"),
            "fontes": len(fontes), "vinculos_regra_fonte": len(regras_fontes),
            "vinculos_por_correspondencia": _contar(regras_fontes, "correspondencia"),
            "regras_sem_fonte": len(sem_fonte),
            "validadores_no_codigo": len(reg), "validadores_usados_por_regras": len(usados),
            "validadores_sem_regra": len(reg) - len(usados),
            "regras_por_situacao_do_validador": _contar(regras_val, "situacao"),
            "regras_com_revisao_pendente": len(pendentes), "revisoes_pendentes": sum(pendentes.values()),
        },
        "verificacoes": verificacoes,
        "plano": plano,
        "hash_plano": integridade.hash_conjunto([plano[k] for k in sorted(plano)]),
    }


def _contar(itens: list[dict], campo: str) -> dict:
    out: dict = {}
    for x in itens:
        out[str(x[campo])] = out.get(str(x[campo]), 0) + 1
    return dict(sorted(out.items()))


def _confere_historico(regras_gov: list[dict], versoes: list[dict]) -> bool:
    """O conteúdo atual de cada regra tem de ser o do último evento de conteúdo do seu histórico."""
    ultimo: dict[int, str] = {}
    for v in versoes:
        if v["hash_conteudo"]:
            ultimo[v["regra_id"]] = v["hash_conteudo"]
    return all(ultimo.get(x["regra_id"]) == x["hash_conteudo_atual"] for x in regras_gov)


def divergencias_historico(conn: sqlite3.Connection, hashes_guardados: dict[int, str]) -> list[int]:
    """Ids de eventos do histórico cujo hash atual difere do guardado (ou que sumiram). Detecta adulteração."""
    atuais = {e["id"]: integridade.hash_evento(e) for e in _eventos(conn)}
    return sorted(i for i, h in hashes_guardados.items() if atuais.get(i) != h)
