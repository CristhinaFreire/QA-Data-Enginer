"""Descoberta de Padrões: identifica convenções recorrentes nos artefatos existentes.

Cada achado é classificado como:
  convencao_observada – o que os artefatos efetivamente fazem (estatística, não juízo);
  boa_pratica         – recomendação técnica geral, independente da QA Local;
  possivel_problema   – ocorrência com risco técnico.
A relação com padrões institucionais é informada separadamente em `cobertura`
(regra existente e seu status). Sugestões de regra NUNCA são aprovadas automaticamente:
ao serem aceitas viram regras com status "proposta".
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..analysis import catalogo as cat_mod
from ..analysis.diagnosticos import montar_fontes
from ..integrations.llm import obter_provedor
from ..models import Artefato, ObjetoTecnico, Regra

RX_TEC = re.compile(r"^(DT|DAT|DH|USR|USU|ID|NM|NR|FL|IND|COD|CD)_?(CARGA|ATUALIZACAO|ALTERACAO|INCLUSAO|INSERCAO|EXTRACAO|PROCESSAMENTO|LOTE|EXECUCAO|ORIGEM|SISTEMA_ORIGEM|ATIVO|EXCLUIDO|USUARIO)", re.I)


def _pct(a: int, b: int) -> str:
    return f"{a}/{b} ({round(100 * a / b) if b else 0}%)"


def _prefixo(nome: str) -> str:
    return nome.split("_", 1)[0] + "_" if "_" in nome else "(sem prefixo)"


def _regra_sugerida(codigo, titulo, categoria, severidade, verificacao, justificativa, evidencias) -> dict:
    return {"codigo": codigo, "titulo": titulo, "categoria": categoria, "severidade": severidade,
            "verificacao": verificacao, "justificativa": justificativa, "evidencias": evidencias}


def _achado(tipo, categoria, titulo, descricao, frequencia="", evidencias=None, sugestao=None) -> dict:
    return {"tipo": tipo, "categoria": categoria, "titulo": titulo, "descricao": descricao, "frequencia": frequencia,
            "evidencias": (evidencias or [])[:12], "sugestao_regra": sugestao, "cobertura": None}


VOCABULARIO = {"ODS", "STG", "DIM", "FAT", "FT", "DM", "AGG", "AUX", "TMP", "LOG", "HST", "BKP", "VW", "MV", "IDX", "BIX",
               "UK", "PK", "FK", "CK", "PRC", "PKG", "FNC", "FN", "SP", "TRG", "SEQ", "MAP", "INT", "VAR", "SCN", "LKP", "REF"}


def _prefixos(objs: list[dict], rotulo: str, categoria: str, alvo: list[str], cod: str, min_objs: int = 2) -> list[dict]:
    """Prefixo é convenção se pertence ao vocabulário usual ou se repete em 2+ objetos (até 6 caracteres)."""
    if len(objs) < min_objs:
        return []
    cont = Counter(_prefixo(o["nome"]) for o in objs)
    dominantes = [(p, q) for p, q in cont.most_common()
                  if p != "(sem prefixo)" and len(p) <= 7 and (p.rstrip("_").upper() in VOCABULARIO or q >= 2)]
    cobertos = sum(q for p, q in dominantes)
    if not dominantes:
        return []
    validos = {p for p, _ in dominantes}
    fora = [o["nome"] for o in objs if _prefixo(o["nome"]) not in validos]
    prefs = [p.rstrip("_") for p, _ in dominantes]
    desc = f"Prefixos usados em {rotulo}: " + ", ".join(f"{p} ({q})" for p, q in dominantes) + "."
    out = [_achado("convencao_observada", categoria, f"Nomenclatura de {rotulo} por prefixo", desc,
                   _pct(cobertos, len(objs)), [o["nome"] for o in objs],
                   _regra_sugerida(cod, f"Prefixo padronizado para {rotulo}", categoria, "baixa",
                                   {"tipo": "nomenclatura", "alvo": alvo, "padrao": f"^({'|'.join(sorted(set(prefs)))})_[A-Z0-9_]+$"},
                                   f"Convenção observada em {_pct(cobertos, len(objs))} dos(as) {rotulo} analisados(as).",
                                   ", ".join(o["nome"] for o in objs[:15])))]
    if fora:
        out.append(_achado("possivel_problema", categoria, f"{rotulo[0].upper() + rotulo[1:]} fora da convenção predominante",
                           "Objetos sem prefixo identificável, divergindo dos demais.", _pct(len(fora), len(objs)), fora))
    return out


def descobrir(db: Session, projetos_ids: list[int]) -> dict:
    arts = list(db.scalars(select(Artefato).where(Artefato.projeto_id.in_(projetos_ids))))
    objs = list(db.scalars(select(ObjetoTecnico).where(ObjetoTecnico.projeto_id.in_(projetos_ids))))
    cat = cat_mod.construir(arts, objs)
    A: list[dict] = []
    tabelas = list(cat.tabelas.values())

    # --- nomenclatura
    A += _prefixos(tabelas, "tabelas", "oracle", ["TABLE"], "DESC-NOM-TAB")
    A += _prefixos(list(cat.views.values()), "views", "oracle", ["VIEW", "MATERIALIZED VIEW"], "DESC-NOM-VW")
    A += _prefixos(list(cat.indices.values()), "índices", "oracle", ["INDEX"], "DESC-NOM-IDX")
    A += _prefixos([p for p in cat.programas.values() if p["tipo"] != "ANONYMOUS BLOCK"], "programas PL/SQL", "oracle",
                   ["PROCEDURE", "FUNCTION", "PACKAGE", "PACKAGE BODY"], "DESC-NOM-PRG")
    for tipo, rot, cod in (("ODI_MAPPING", "mappings ODI", "DESC-NOM-MAP"), ("ODI_PACKAGE", "packages ODI", "DESC-NOM-PKG"),
                           ("ODI_PROCEDURE", "procedures ODI", "DESC-NOM-OPR"), ("ODI_VARIABLE", "variáveis ODI", "DESC-NOM-VAR")):
        A += _prefixos(list(cat.odi.get(tipo, {}).values()), rot, "odi", [tipo], cod)
    cons = [{"nome": c["nome"]} for t in tabelas for c in t["constraints"] if c.get("nome")]
    A += _prefixos(cons, "constraints", "modelagem", ["CONSTRAINT"], "DESC-NOM-CON")
    colunas = [c for t in tabelas for c in t["colunas"].values()]
    if len(colunas) >= 5:
        cont = Counter(_prefixo(c["nome"]) for c in colunas)
        top = [(p, q) for p, q in cont.most_common(10) if p != "(sem prefixo)"]
        if top:
            A.append(_achado("convencao_observada", "modelagem", "Prefixos semânticos de colunas",
                             "Prefixos mais usados em nomes de colunas: " + ", ".join(f"{p} ({q})" for p, q in top) + ".",
                             _pct(sum(q for _, q in top), len(colunas))))

    # --- campos técnicos / auditoria
    if len(tabelas) >= 2:
        freq: Counter = Counter()
        onde: dict[str, list[str]] = defaultdict(list)
        for t in tabelas:
            for c in t["colunas"]:
                if RX_TEC.match(c):
                    freq[c] += 1
                    onde[c].append(t["nome"])
        for col, q in freq.most_common(6):
            if q < 2:
                continue
            tipos = Counter(t["colunas"][col]["tipo_base"] for t in tabelas if col in t["colunas"])
            tipo_dom = tipos.most_common(1)[0][0]
            sem = [t["nome"] for t in tabelas if col not in t["colunas"]]
            A.append(_achado("convencao_observada", "modelagem", f"Campo técnico {col}",
                             f"Coluna de controle presente em várias tabelas; tipo predominante {tipo_dom}."
                             + (f" Ausente em: {', '.join(sem[:8])}." if sem else ""),
                             _pct(q, len(tabelas)), onde[col],
                             _regra_sugerida(f"DESC-AUD-{col[:20]}", f"Coluna técnica {col} obrigatória", "modelagem", "media",
                                             {"tipo": "colunas_obrigatorias", "colunas": [f"^{col}$"], "tipos_coluna": {f"^{col}$": tipo_dom}},
                                             f"Campo técnico observado em {_pct(q, len(tabelas))} das tabelas.", ", ".join(onde[col][:15]))))
            if len(tipos) > 1:
                A.append(_achado("possivel_problema", "modelagem", f"Tipos diferentes para {col}",
                                 "A mesma coluna técnica usa tipos distintos: " + ", ".join(f"{k} ({v})" for k, v in tipos.items()) + ".", ""))

    # --- tipos de dados
    if colunas:
        tipos = Counter(c["tipo_base"] for c in colunas)
        A.append(_achado("convencao_observada", "modelagem", "Distribuição de tipos de dados",
                         ", ".join(f"{k} ({v})" for k, v in tipos.most_common()) + ".", f"{len(colunas)} colunas"))
        obsoletos = [f"{t['nome']}.{c['nome']} {c['tipo']}" for t in tabelas for c in t["colunas"].values() if c["tipo_base"] in ("LONG",)]
        if obsoletos:
            A.append(_achado("possivel_problema", "modelagem", "Tipo LONG em uso", "Tipo depreciado pela Oracle; preferir CLOB.",
                             str(len(obsoletos)), obsoletos,
                             _regra_sugerida("DESC-TIP-LONG", "Proibir tipo LONG", "modelagem", "alta",
                                             {"tipo": "tipo_dado_proibido", "tipos": ["LONG", "LONG RAW"]},
                                             "Tipo LONG é depreciado e restringe operações.", "; ".join(obsoletos[:10]))))
        chars = [f"{t['nome']}.{c['nome']} {c['tipo']}" for t in tabelas for c in t["colunas"].values() if c["tipo_base"] == "CHAR" and c["tipo"] not in ("CHAR", "CHAR(1)")]
        if chars:
            A.append(_achado("possivel_problema", "modelagem", "CHAR com tamanho > 1", "CHAR completa com espaços e causa erros de comparação; preferir VARCHAR2.", str(len(chars)), chars))
        sem_prec = [f"{t['nome']}.{c['nome']}" for t in tabelas for c in t["colunas"].values() if c["tipo"] == "NUMBER"]
        if sem_prec:
            A.append(_achado("boa_pratica", "modelagem", "NUMBER sem precisão", "Definir precisão/escala documenta o domínio e evita armazenamento excessivo.",
                             _pct(len(sem_prec), len(colunas)), sem_prec))

    # --- estratégias de carga e incremental
    fontes = montar_fontes(cat)
    estrategias: Counter = Counter()
    exemplos: dict[str, list[str]] = defaultdict(list)
    padroes = {
        "MERGE (upsert)": r"\bMERGE\s+INTO\b",
        "INSERT direct-path (/*+ APPEND */)": None,
        "TRUNCATE + INSERT (recarga total)": r"\bTRUNCATE\s+TABLE\b",
        "DELETE total + INSERT": r"\bDELETE\s+FROM\s+[\w.$#\"]+\s*;",
        "Filtro incremental por data de atualização": r"\b(DT|DAT|DH)_?(ATUALIZACAO|ALTERACAO|CARGA)\w*\s*(>|>=)",
        "Variável ODI em filtro (#VAR)": r"#\w*VAR_\w+|#\w+\.\w+",
        "BULK COLLECT / FORALL": r"\b(BULK\s+COLLECT|FORALL)\b",
    }
    for f in fontes:
        for nome, rx in padroes.items():
            if rx is None:
                hit = re.search(r"/\*\+[^*]*\bAPPEND\b", f.tl.original, re.I)
            else:
                hit = re.search(rx, f.tl.limpo if "#" not in rx else f.tl.original, re.I)
            if hit:
                estrategias[nome] += 1
                exemplos[nome].append(f.rotulo)
    kms = Counter(m["detalhes"].get("km") for m in cat.odi.get("ODI_MAPPING", {}).values() if m["detalhes"].get("km"))
    for k, q in kms.items():
        estrategias[f"KM {k}"] += q
        exemplos[f"KM {k}"].append("mappings ODI")
    if estrategias:
        A.append(_achado("convencao_observada", "qualidade", "Estratégias de carga utilizadas",
                         "; ".join(f"{k}: {v} fonte(s)" for k, v in estrategias.most_common()) + ".", f"{len(fontes)} fontes de código",
                         [f"{k} → {', '.join(sorted(set(v))[:4])}" for k, v in exemplos.items()]))
    if estrategias.get("DELETE total + INSERT"):
        A.append(_achado("boa_pratica", "sql", "Recarga total com DELETE",
                         "Para recarga completa, TRUNCATE ou troca de partição evitam geração massiva de undo/redo.",
                         str(estrategias["DELETE total + INSERT"]), exemplos["DELETE total + INSERT"]))

    # --- tratamento de erros
    progs = [p for p in cat.programas.values() if p["tipo"] in ("PROCEDURE", "FUNCTION", "PACKAGE BODY", "ANONYMOUS BLOCK")]
    if progs:
        com_exc = [p["nome"] for p in progs if p["detalhes"].get("tem_exception")]
        com_log = [p["nome"] for p in progs if p["detalhes"].get("log_erro")]
        A.append(_achado("convencao_observada", "oracle", "Tratamento de exceções em PL/SQL",
                         f"Programas com bloco EXCEPTION: {_pct(len(com_exc), len(progs))}; com registro de erro (SQLERRM/log): {_pct(len(com_log), len(progs))}.",
                         _pct(len(com_exc), len(progs)), [p["nome"] for p in progs]))
        silenc = []
        for f in fontes:
            for m in re.finditer(r"\bWHEN\s+OTHERS\s+THEN\s+NULL\s*;", f.tl.limpo, re.I):
                silenc.append(f"{f.rotulo}:{f.tl.linha_de(m.start())}")
        if silenc:
            A.append(_achado("possivel_problema", "qualidade", "Exceções silenciadas (WHEN OTHERS THEN NULL)",
                             "Erros descartados sem registro nem propagação.", str(len(silenc)), silenc,
                             _regra_sugerida("DESC-ERR-SILENCIO", "Proibir WHEN OTHERS THEN NULL", "qualidade", "alta",
                                             {"tipo": "builtin", "verificacao": "DIAG-PLSQL-001"},
                                             "Ocorrências encontradas nos artefatos analisados.", "; ".join(silenc[:10]))))
        A.append(_achado("boa_pratica", "oracle", "Registrar e propagar erros em rotinas de carga",
                         "Capturar SQLCODE/SQLERRM e DBMS_UTILITY.FORMAT_ERROR_BACKTRACE em tabela de log e relançar (RAISE) para que o ODI marque a falha.", "",
                         None, _regra_sugerida("DESC-ERR-EXC", "Rotinas de carga devem ter bloco EXCEPTION", "oracle", "media",
                                               {"tipo": "padrao_obrigatorio", "alvo": ["PROCEDURE", "PACKAGE BODY"], "padrao": "\\bEXCEPTION\\b"},
                                               "Boa prática técnica; não observada de forma consistente.", "")))
    pk_packages = [p for p in cat.odi.get("ODI_PACKAGE", {}).values() if p["detalhes"].get("passos")]
    if pk_packages:
        ko = [p["nome"] for p in pk_packages if any(s.get("proximo_ko") for s in p["detalhes"]["passos"])]
        A.append(_achado("convencao_observada", "odi", "Tratamento de falha em packages ODI",
                         f"Packages com caminho KO definido: {_pct(len(ko), len(pk_packages))}.", _pct(len(ko), len(pk_packages)),
                         [p["nome"] for p in pk_packages]))

    # --- constraints e relacionamentos
    if tabelas:
        com_pk = [t["nome"] for t in tabelas if any(c["tipo"] == "PK" for c in t["constraints"])]
        fks = [c for t in tabelas for c in t["constraints"] if c["tipo"] == "FK"]
        A.append(_achado("convencao_observada", "modelagem", "Chaves primárias e estrangeiras",
                         f"Tabelas com PK: {_pct(len(com_pk), len(tabelas))}; FKs declaradas: {len(fks)}.", _pct(len(com_pk), len(tabelas))))
        sem_pk = [t["nome"] for t in tabelas if t["nome"] not in com_pk]
        if sem_pk:
            A.append(_achado("possivel_problema", "modelagem", "Tabelas sem chave primária", "Sem garantia de unicidade.",
                             _pct(len(sem_pk), len(tabelas)), sem_pk))
        part = [t["nome"] for t in tabelas if t["detalhes"].get("particionamento")]
        if part:
            A.append(_achado("convencao_observada", "oracle", "Particionamento", "Tabelas particionadas: " + ", ".join(part), _pct(len(part), len(tabelas))))

    # --- documentação
    if tabelas:
        com_tab = [t["nome"] for t in tabelas if t.get("comentario")]
        com_col = sum(1 for c in colunas if c.get("comentario"))
        A.append(_achado("convencao_observada", "documentacao", "Documentação no dicionário (COMMENT ON)",
                         f"Tabelas comentadas: {_pct(len(com_tab), len(tabelas))}; colunas comentadas: {_pct(com_col, len(colunas))}.",
                         _pct(len(com_tab), len(tabelas)), None,
                         _regra_sugerida("DESC-DOC-COMMENT", "COMMENT ON obrigatório em tabelas", "documentacao", "media",
                                         {"tipo": "comentario_obrigatorio", "nivel": "tabela"},
                                         "Comentários alimentam o dicionário de dados e a documentação automática.", "")))
    odi_objs = cat.odi.get("ODI_MAPPING", {}).values()
    if odi_objs:
        com_desc = [m["nome"] for m in odi_objs if m["detalhes"].get("descricao")]
        A.append(_achado("convencao_observada", "documentacao", "Descrição em mappings ODI",
                         f"Mappings com descrição: {_pct(len(com_desc), len(list(odi_objs)))}.", ""))

    _marcar_cobertura(db, A)
    prov = obter_provedor()
    ok, motivo = prov.disponivel()
    return {"estatisticas": {"artefatos": len(arts), "tabelas": len(tabelas), "views": len(cat.views),
                             "programas": len(cat.programas), "objetos_odi": len(cat.todos_odi()), "colunas": len(colunas),
                             "fontes_codigo": len(fontes), "ia": {"disponivel": ok, "motivo": motivo},
                             "por_tipo": dict(Counter(a["tipo"] for a in A))},
            "achados": A}


def _marcar_cobertura(db: Session, achados: list[dict]) -> None:
    regras = list(db.scalars(select(Regra)))
    for a in achados:
        s = a.get("sugestao_regra")
        if not s:
            continue
        v = s["verificacao"]
        for r in regras:
            rv = r.verificacao or {}
            if rv.get("tipo") != v.get("tipo"):
                continue
            mesmo_alvo = set(rv.get("alvo") or []) & set(v.get("alvo") or []) if v.get("alvo") else True
            mesmo_builtin = v.get("tipo") != "builtin" or rv.get("verificacao") == v.get("verificacao")
            mesmas_cols = v.get("tipo") != "colunas_obrigatorias" or rv.get("colunas") == v.get("colunas")
            if mesmo_alvo and mesmo_builtin and mesmas_cols:
                a["cobertura"] = {"regra_id": r.id, "codigo": r.codigo, "status": r.status, "oficial": r.status == "aprovada"}
                if r.status == "aprovada":
                    break
