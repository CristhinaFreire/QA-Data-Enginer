"""Motor de regras declarativas.

Uma regra do catálogo descreve *o que* verificar com um bloco `verificacao`
(tipo + parâmetros). Novos padrões são cadastrados sem alterar código, desde que
usem um dos tipos abaixo. Novos *tipos* são a única coisa que exige código.

Classificação dos resultados de regra:
  - regra aprovada  + violação  -> nao_conforme  (padrão oficial)
  - regra não aprovada + violação -> recomendacao (rotulada como "regra proposta – não oficial")
  - sem violações em objetos aplicáveis -> conforme
  - sem objetos aplicáveis / dados insuficientes -> nao_verificado
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..analysis.catalogo import Catalogo
from ..analysis.diagnosticos import DadosAnalise
from ..analysis.sql_lexer import limpar
from . import coleta

ALVOS_ORACLE = ["TABLE", "VIEW", "MATERIALIZED VIEW", "INDEX", "SEQUENCE", "PROCEDURE", "FUNCTION", "PACKAGE",
                "PACKAGE BODY", "TRIGGER", "SYNONYM", "COLUMN", "CONSTRAINT"]
ALVOS_ODI = ["ODI_MAPPING", "ODI_INTERFACE", "ODI_PACKAGE", "ODI_PROCEDURE", "ODI_VARIABLE", "ODI_SCENARIO",
             "ODI_DATASTORE", "ODI_KM", "ODI_FOLDER", "ODI_PROJECT", "ODI_MODEL", "ODI_LOADPLAN"]

TIPOS_VERIFICACAO: dict[str, dict] = {
    "nomenclatura": {
        "descricao": "Nome dos objetos do(s) tipo(s) alvo deve casar com a expressão regular.",
        "parametros": {"alvo": "lista de tipos de objeto", "padrao": "regex (sem diferenciar maiúsculas)",
                       "filtro": "regex opcional: só avalia objetos cujo nome casa", "max_tamanho": "inteiro opcional",
                       "filtro_esquema": "regex opcional sobre o esquema do objeto (vazio quando o DDL não qualifica)",
                       "filtro_tabela": "regex opcional sobre a tabela dona (COLUMN e CONSTRAINT)"},
        "obrigatorios": ["alvo", "padrao"],
        "exemplo": {"tipo": "nomenclatura", "alvo": ["TABLE"], "padrao": "^(ODS|STG|DIM|FAT|AGG|AUX)_[A-Z0-9_]+$", "max_tamanho": 30},
    },
    "colunas_obrigatorias": {
        "descricao": "Tabelas alvo devem conter colunas cujo nome casa com cada regex informada.",
        "parametros": {"colunas": "lista de regex de nome de coluna", "filtro": "regex opcional de nome da tabela",
                       "tipos_coluna": "mapa opcional coluna->tipo base esperado"},
        "obrigatorios": ["colunas"],
        "exemplo": {"tipo": "colunas_obrigatorias", "filtro": "^(DIM|FAT)_", "colunas": ["^DT_CARGA$"], "tipos_coluna": {"^DT_CARGA$": "DATE"}},
    },
    "padrao_proibido": {
        "descricao": "Expressão regular não pode ocorrer no código (comentários e strings são ignorados).",
        "parametros": {"padrao": "regex", "escopo": "lista: sql, odi (default ambos)"},
        "obrigatorios": ["padrao"],
        "exemplo": {"tipo": "padrao_proibido", "padrao": "\\bSELECT\\s+\\*", "escopo": ["sql", "odi"]},
    },
    "padrao_obrigatorio": {
        "descricao": "Cada programa alvo deve conter a expressão regular (comentários e strings ignorados).",
        "parametros": {"alvo": "lista: PROCEDURE, FUNCTION, PACKAGE BODY, TRIGGER, ODI_PROCEDURE", "padrao": "regex"},
        "obrigatorios": ["alvo", "padrao"],
        "exemplo": {"tipo": "padrao_obrigatorio", "alvo": ["PROCEDURE", "PACKAGE BODY"], "padrao": "\\bEXCEPTION\\b"},
    },
    "tipo_dado_proibido": {
        "descricao": "Colunas de tabelas não podem usar os tipos informados.",
        "parametros": {"tipos": "lista de tipos base (ex.: LONG, CHAR)", "filtro": "regex opcional de tabela"},
        "obrigatorios": ["tipos"],
        "exemplo": {"tipo": "tipo_dado_proibido", "tipos": ["LONG", "LONG RAW"]},
    },
    "comentario_obrigatorio": {
        "descricao": "Objetos devem ter COMMENT ON (tabela e/ou colunas).",
        "parametros": {"nivel": "tabela | coluna | ambos", "filtro": "regex opcional de tabela"},
        "obrigatorios": ["nivel"],
        "exemplo": {"tipo": "comentario_obrigatorio", "nivel": "tabela", "filtro": "^(DIM|FAT)_"},
    },
    "descricao_odi_obrigatoria": {
        "descricao": "Objetos ODI alvo devem possuir descrição preenchida.",
        "parametros": {"alvo": "lista de tipos ODI"},
        "obrigatorios": ["alvo"],
        "exemplo": {"tipo": "descricao_odi_obrigatoria", "alvo": ["ODI_MAPPING", "ODI_PACKAGE"]},
    },
    "constraint_nomeada": {
        "descricao": "Constraints dos tipos informados devem ter nome explícito (nada de SYS_C… gerado pelo Oracle).",
        "parametros": {"tipos": "lista opcional: PK, FK, UK, CK (default todos)", "filtro": "regex opcional de tabela"},
        "obrigatorios": [],
        "exemplo": {"tipo": "constraint_nomeada", "tipos": ["PK", "FK", "UK", "CK"]},
    },
    "nomenclatura_padrao": {
        "descricao": "Critério do Padrão de Nomenclatura · ODI e Oracle (proposta v0.1). Só avalia objetos com escopo comprovado "
                     "(novos, nos schemas do documento ou no ODI); sem evidência, registra aplicabilidade indeterminada.",
        "parametros": {"criterio": "identificador em app/rules/nomenclatura.py (CRITERIOS)",
                       "tipos": "opcional (programa_oracle): PACKAGE, PACKAGE BODY, PROCEDURE, FUNCTION, TRIGGER",
                       "fonte": "documento e seção de origem", "pendencias": "códigos PEND-* relacionados"},
        "obrigatorios": ["criterio"],
        "exemplo": {"tipo": "nomenclatura_padrao", "criterio": "odi_pasta", "fonte": {"id": "PNOM-0.1", "secao": "9"}},
    },
    "builtin": {
        "descricao": "Promove uma verificação diagnóstica embutida (código DIAG-*) a regra do catálogo.",
        "parametros": {"verificacao": "prefixo do código DIAG (ex.: DIAG-PLSQL-001)"},
        "obrigatorios": ["verificacao"],
        "exemplo": {"tipo": "builtin", "verificacao": "DIAG-PLSQL-001"},
    },
    "analise_contextual": {
        "descricao": "Critério CONTEXTUAL: não tem validador. É avaliado pela IA, quando a análise é executada com IA, sobre os "
                     "arquivos da execução. O resultado é risco potencial ou recomendação — nunca conformidade nem não conformidade.",
        "parametros": {"orientacao": "texto: o que observar e por quê (escreva entre aspas os termos que identificam o ponto de atenção)",
                       "tecnologia": "oracle | odi | documento | todas (padrão: todas) — define os arquivos e o agente que recebem a regra"},
        "obrigatorios": ["orientacao"],
        "exemplo": {"tipo": "analise_contextual", "tecnologia": "oracle",
                    "orientacao": "Observar junções sem condição explícita e o uso de \"SELECT DISTINCT\" para esconder duplicidade de linhas."},
    },
}

# Método de verificação da regra (derivado do critério; não é campo cadastrado):
#   deterministica — validador do código decide conformidade / não conformidade;
#   contextual     — tipo ``analise_contextual``: só a IA avalia, e só gera risco potencial ou recomendação;
#   hibrida        — validador decide; ``orientacao_ia`` (opcional em qualquer tipo determinístico) pede à IA um complemento,
#                    que nunca altera o resultado do validador.
METODOS = {"deterministica": "Determinística", "contextual": "Contextual com IA", "hibrida": "Híbrida"}
TECNOLOGIAS_CONTEXTUAL = ("oracle", "odi", "documento", "todas")
PARAMETRO_HIBRIDO = "orientacao_ia"


def metodo_verificacao(verif: dict | None) -> str:
    v = verif or {}
    if v.get("tipo") == "analise_contextual":
        return "contextual"
    return "hibrida" if str(v.get(PARAMETRO_HIBRIDO) or "").strip() else "deterministica"


def requisito(verif: dict) -> str:
    """Artefato necessário para que a regra possa ser avaliada."""
    tipo = verif.get("tipo")
    if tipo in ("nomenclatura", "descricao_odi_obrigatoria", "padrao_obrigatorio"):
        alvos = verif.get("alvo") or []
        partes = []
        if any(a in ALVOS_ODI for a in alvos):
            partes.append("XML ODI")
        if any(a in ("PROCEDURE", "FUNCTION", "PACKAGE", "PACKAGE BODY", "TRIGGER") for a in alvos):
            partes.append("SQL/PL-SQL")
        if any(a in ("TABLE", "VIEW", "MATERIALIZED VIEW", "INDEX", "SEQUENCE", "SYNONYM", "COLUMN", "CONSTRAINT") for a in alvos):
            partes.append("SQL/DDL ou consulta Oracle")
        return " ou ".join(partes) or "artefatos técnicos"
    return {"colunas_obrigatorias": "SQL/DDL ou consulta Oracle", "tipo_dado_proibido": "SQL/DDL ou consulta Oracle",
            "constraint_nomeada": "SQL/DDL ou consulta Oracle",
            "nomenclatura_padrao": "DDL/SQL ou XML ODI dos objetos e declaração de escopo (nomenclatura_qa)",
            "comentario_obrigatorio": "SQL/DDL (COMMENT ON) ou consulta Oracle",
            "padrao_proibido": "SQL/PL-SQL ou procedures ODI",
            "analise_contextual": "análise executada com IA (critério contextual: não é verificado pelo validador)",
            "builtin": "artefatos exigidos pela verificação " + str(verif.get("verificacao", ""))}.get(tipo, "artefatos técnicos")


class VerificacaoInvalida(ValueError):
    pass


def validar_verificacao(v: dict) -> dict:
    if not isinstance(v, dict) or "tipo" not in v:
        raise VerificacaoInvalida("A verificação precisa de um campo 'tipo'.")
    spec = TIPOS_VERIFICACAO.get(v["tipo"])
    if not spec:
        raise VerificacaoInvalida(f"Tipo de verificação desconhecido: {v['tipo']}. Válidos: {', '.join(TIPOS_VERIFICACAO)}")
    faltam = [p for p in spec["obrigatorios"] if not v.get(p)]
    if faltam:
        raise VerificacaoInvalida(f"Parâmetro(s) obrigatório(s) ausente(s): {', '.join(faltam)}")
    for chave_regex in ("padrao", "filtro", "filtro_esquema", "filtro_tabela"):
        if v.get(chave_regex):
            try:
                re.compile(v[chave_regex])
            except re.error as e:
                raise VerificacaoInvalida(f"Regex inválida em '{chave_regex}': {e}") from e
    for rx in v.get("colunas", []) or []:
        try:
            re.compile(rx)
        except re.error as e:
            raise VerificacaoInvalida(f"Regex inválida em 'colunas': {rx} ({e})") from e
    if v["tipo"] == "nomenclatura_padrao":
        from .nomenclatura import CRITERIOS
        if v["criterio"] not in CRITERIOS:
            raise VerificacaoInvalida(f"Critério de nomenclatura desconhecido: {v['criterio']}")
    if v["tipo"] == "analise_contextual":
        if not isinstance(v.get("orientacao"), str) or len(v["orientacao"].strip()) < 20:
            raise VerificacaoInvalida("Critério contextual: descreva em 'orientacao' o que deve ser observado (ao menos 20 caracteres).")
        if str(v.get("tecnologia") or "todas").lower() not in TECNOLOGIAS_CONTEXTUAL:
            raise VerificacaoInvalida(f"Tecnologia inválida para critério contextual: {v.get('tecnologia')}. Use: {', '.join(TECNOLOGIAS_CONTEXTUAL)}")
        if PARAMETRO_HIBRIDO in v:
            raise VerificacaoInvalida("Critério contextual usa 'orientacao'; 'orientacao_ia' é só para regras com validador (método híbrido).")
    elif PARAMETRO_HIBRIDO in v and (not isinstance(v[PARAMETRO_HIBRIDO], str) or len(v[PARAMETRO_HIBRIDO].strip()) < 20):
        raise VerificacaoInvalida("'orientacao_ia' (método híbrido): descreva o que a IA deve observar além do validador (ao menos 20 caracteres).")
    if "alvo" in v and isinstance(v["alvo"], str):
        v = {**v, "alvo": [v["alvo"]]}
    if v.get("alvo"):
        validos = set(ALVOS_ORACLE + ALVOS_ODI)
        inval = [a for a in v["alvo"] if a.upper() not in validos]
        if inval:
            raise VerificacaoInvalida(f"Alvo(s) inválido(s): {', '.join(inval)}")
        v = {**v, "alvo": [a.upper() for a in v["alvo"]]}
    return v


@dataclass
class ResultadoRegra:
    avaliados: int = 0
    violacoes: list[dict] = field(default_factory=list)  # {objeto, artefato_id, linha, evidencia}
    nao_verificado: str = ""
    itens: list = field(default_factory=list)  # nomenclatura_padrao: Resultado por objeto (4 estados)
    objetos: list[dict] = field(default_factory=list)  # QUAIS objetos foram avaliados: {objeto, artefato_id, linha}


def _conta(r: "ResultadoRegra", objeto: str, artefato_id=None, linha=None) -> None:
    """Um objeto avaliado: conta e registra qual foi (a contagem é a de sempre; a lista serve à Matriz de Conformidade)."""
    r.avaliados += 1
    r.objetos.append({"objeto": objeto or "", "artefato_id": artefato_id, "linha": linha})


def _rx(p: str):
    return re.compile(p, re.IGNORECASE)


def _objetos(cat: Catalogo, alvos: list[str]) -> list[dict]:
    out = []
    for o in cat.todos_oracle():
        if o["tipo"] in alvos:
            out.append(o)
    for tipo in alvos:
        if tipo in ALVOS_ODI:
            out.extend(cat.odi.get(tipo, {}).values())
    if "COLUMN" in alvos:
        for t in cat.tabelas.values():
            for c in t["colunas"].values():
                out.append({"tipo": "COLUMN", "nome": c["nome"], "tabela": t["nome"], "esquema": t.get("esquema") or "", "artefato_id": t["artefato_id"], "linha": t["linha"]})
    if "CONSTRAINT" in alvos:
        for t in cat.tabelas.values():
            for c in t["constraints"]:
                if c.get("nome"):
                    out.append({"tipo": "CONSTRAINT", "nome": c["nome"], "tabela": t["nome"], "subtipo": c["tipo"], "esquema": t.get("esquema") or "",
                                "artefato_id": c.get("artefato_id", t["artefato_id"]), "linha": c.get("linha", t["linha"])})
    return out


def avaliar(verif: dict, d: DadosAnalise, diag_achados: list[dict]) -> ResultadoRegra:
    """Avalia um critério. O resultado é o de sempre; quando há uma execução em curso, ele também é registrado no coletor
    (``coleta``), inclusive a falha do validador — que continua sendo propagada como antes."""
    try:
        r = _avaliar(verif, d, diag_achados)
    except Exception as e:
        coleta.registrar(verif, None, f"{type(e).__name__}: {e}")
        raise
    coleta.registrar(verif, r)
    return r


def _avaliar(verif: dict, d: DadosAnalise, diag_achados: list[dict]) -> ResultadoRegra:
    tipo = verif["tipo"]
    cat = d.catalogo
    r = ResultadoRegra()
    filtro = _rx(verif["filtro"]) if verif.get("filtro") else None

    def passa_filtro(nome: str) -> bool:
        return not filtro or bool(filtro.search(nome))

    if tipo == "nomenclatura":
        rx = _rx(verif["padrao"])
        maxt = verif.get("max_tamanho")
        f_esq = _rx(verif["filtro_esquema"]) if verif.get("filtro_esquema") else None
        f_tab = _rx(verif["filtro_tabela"]) if verif.get("filtro_tabela") else None
        for o in _objetos(cat, verif["alvo"]):
            if not passa_filtro(o["nome"]):
                continue
            if f_esq and not f_esq.search(o.get("esquema") or ""):
                continue
            if f_tab and not (o.get("tabela") and f_tab.search(o["tabela"])):
                continue
            _conta(r, f"{o['tabela']}.{o['nome']}" if o.get("tabela") else o["nome"], o.get("artefato_id"), o.get("linha"))
            problemas = []
            if not rx.search(o["nome"]):
                problemas.append(f"nome não casa com /{verif['padrao']}/")
            if maxt and len(o["nome"]) > int(maxt):
                problemas.append(f"{len(o['nome'])} caracteres (máx. {maxt})")
            if problemas:
                ref = f"{o['tabela']}.{o['nome']}" if o.get("tabela") else o["nome"]
                r.violacoes.append({"objeto": ref, "artefato_id": o.get("artefato_id"), "linha": o.get("linha"),
                                    "evidencia": f"{o['tipo']} {ref}: " + "; ".join(problemas)})
    elif tipo == "colunas_obrigatorias":
        tipos_esp = {k: v.upper() for k, v in (verif.get("tipos_coluna") or {}).items()}
        for t in cat.tabelas.values():
            if not passa_filtro(t["nome"]):
                continue
            _conta(r, t["nome"], t["artefato_id"], t["linha"])
            faltam, tipo_err = [], []
            for rxs in verif["colunas"]:
                rx = _rx(rxs)
                cols = [c for c in t["colunas"].values() if rx.search(c["nome"])]
                if not cols:
                    faltam.append(rxs)
                elif rxs in tipos_esp and not any(c["tipo_base"] == tipos_esp[rxs] for c in cols):
                    tipo_err.append(f"{cols[0]['nome']} é {cols[0]['tipo']} (esperado {tipos_esp[rxs]})")
            if faltam or tipo_err:
                ev = []
                if faltam:
                    ev.append("sem coluna para: " + ", ".join(faltam))
                if tipo_err:
                    ev.append("; ".join(tipo_err))
                r.violacoes.append({"objeto": t["nome"], "artefato_id": t["artefato_id"], "linha": t["linha"],
                                    "evidencia": f"TABLE {t['nome']}: " + " | ".join(ev)})
    elif tipo == "padrao_proibido":
        rx = _rx(verif["padrao"])
        escopo = verif.get("escopo") or ["sql", "odi"]
        for f in d.fontes:
            origem_odi = bool(f.objeto)
            if (origem_odi and "odi" not in escopo) or (not origem_odi and "sql" not in escopo):
                continue
            _conta(r, f.objeto or f.rotulo, f.artefato_id)
            for m in rx.finditer(f.tl.limpo):
                trecho = " ".join(f.tl.original[m.start():m.start() + 100].split())
                r.violacoes.append({"objeto": f.objeto or f.rotulo, "artefato_id": f.artefato_id,
                                    "linha": f.tl.linha_de(m.start()), "evidencia": f"{f.rotulo}: {trecho}"})
    elif tipo == "padrao_obrigatorio":
        rx = _rx(verif["padrao"])
        alvos = verif["alvo"]
        progs = [p for p in cat.programas.values() if p["tipo"] in alvos]
        for p in progs:
            if not passa_filtro(p["nome"]):
                continue
            fonte = next((f for f in d.fontes if f.artefato_id == p["artefato_id"] and not f.objeto), None)
            cmd = next((c for c in (fonte.comandos if fonte else []) if c.linha == p["linha"]), None)
            if cmd is None:
                continue
            _conta(r, p["nome"], p["artefato_id"], p["linha"])
            if not rx.search(cmd.limpo):
                r.violacoes.append({"objeto": p["nome"], "artefato_id": p["artefato_id"], "linha": p["linha"],
                                    "evidencia": f"{p['tipo']} {p['nome']} não contém /{verif['padrao']}/"})
        if "ODI_PROCEDURE" in alvos:
            for pr in cat.odi.get("ODI_PROCEDURE", {}).values():
                if not passa_filtro(pr["nome"]):
                    continue
                _conta(r, pr["nome"], pr["artefato_id"])
                txt = "\n".join(c.get("texto", "") for c in pr["detalhes"].get("comandos", []))
                if not rx.search(limpar(txt).limpo):
                    r.violacoes.append({"objeto": pr["nome"], "artefato_id": pr["artefato_id"], "linha": None,
                                        "evidencia": f"ODI_PROCEDURE {pr['nome']} não contém /{verif['padrao']}/"})
    elif tipo == "tipo_dado_proibido":
        proib = {t.upper() for t in verif["tipos"]}
        for t in cat.tabelas.values():
            if not passa_filtro(t["nome"]):
                continue
            _conta(r, t["nome"], t["artefato_id"], t["linha"])
            ruins = [f"{c['nome']} {c['tipo']}" for c in t["colunas"].values()
                     if c["tipo_base"] in proib or c["tipo"].upper() in proib]
            if ruins:
                r.violacoes.append({"objeto": t["nome"], "artefato_id": t["artefato_id"], "linha": t["linha"],
                                    "evidencia": f"TABLE {t['nome']}: " + ", ".join(ruins)})
    elif tipo == "comentario_obrigatorio":
        nivel = verif["nivel"]
        for t in cat.tabelas.values():
            if not passa_filtro(t["nome"]):
                continue
            _conta(r, t["nome"], t["artefato_id"], t["linha"])
            prob = []
            if nivel in ("tabela", "ambos") and not t.get("comentario"):
                prob.append("sem COMMENT ON TABLE")
            if nivel in ("coluna", "ambos"):
                sem = [c["nome"] for c in t["colunas"].values() if not c.get("comentario")]
                if sem:
                    prob.append(f"{len(sem)} coluna(s) sem comentário: " + ", ".join(sem[:8]) + ("…" if len(sem) > 8 else ""))
            if prob:
                r.violacoes.append({"objeto": t["nome"], "artefato_id": t["artefato_id"], "linha": t["linha"],
                                    "evidencia": f"TABLE {t['nome']}: " + "; ".join(prob)})
    elif tipo == "descricao_odi_obrigatoria":
        for o in _objetos(cat, verif["alvo"]):
            _conta(r, o["nome"], o.get("artefato_id"))
            if not (o["detalhes"].get("descricao") or "").strip():
                r.violacoes.append({"objeto": o["nome"], "artefato_id": o.get("artefato_id"), "linha": None,
                                    "evidencia": f"{o['tipo']} {o['nome']} sem descrição no export"})
    elif tipo == "constraint_nomeada":
        tipos = {t.upper() for t in (verif.get("tipos") or ["PK", "FK", "UK", "CK"])}
        for t in cat.tabelas.values():
            if not passa_filtro(t["nome"]):
                continue
            cons = [c for c in t["constraints"] if c["tipo"] in tipos]
            if not cons:
                continue
            _conta(r, t["nome"], t["artefato_id"], t["linha"])
            sem = [f"{c['tipo']}({', '.join(c.get('colunas', []))})" for c in cons if not c.get("nome")]
            if sem:
                r.violacoes.append({"objeto": t["nome"], "artefato_id": t["artefato_id"], "linha": t["linha"],
                                    "evidencia": f"TABLE {t['nome']}: constraint sem nome (o Oracle gera SYS_C…): " + ", ".join(sem)})
    elif tipo == "nomenclatura_padrao":
        from .nomenclatura import avaliar_criterio, contexto_de
        ctx = d.nomenclatura or contexto_de(cat, list(cat.artefatos.values()))
        r.itens = avaliar_criterio(verif["criterio"], verif, ctx)
        for res in r.itens:
            if res.estado in ("conforme", "divergente"):
                _conta(r, res.item.rotulo, res.item.artefato_id, res.item.linha)
            if res.estado == "divergente":
                r.violacoes.append({"objeto": res.item.rotulo, "artefato_id": res.item.artefato_id, "linha": res.item.linha,
                                    "evidencia": res.evidencia})
        if not r.itens:
            r.nao_verificado = f"Não verificável: nenhum objeto aplicável nos artefatos. Requer {requisito(verif)}."
        elif r.avaliados == 0:
            r.nao_verificado = "Nenhum objeto com escopo e metadados suficientes para concluir (ver itens indeterminados)."
    elif tipo == "analise_contextual":
        # sem validador: nada é avaliado aqui e nenhum achado é gerado; a IA (quando usada) registra riscos potenciais à parte
        r.nao_verificado = ("Critério contextual: não é verificado pelo validador. É avaliado pela IA quando a análise é executada "
                            "com IA; o resultado aparece em Análise contextual, como risco potencial ou recomendação.")
    elif tipo == "builtin":
        cod = verif["verificacao"].upper()
        rel = [a for a in diag_achados if a["codigo"].upper().startswith(cod)]
        aplicadas = [a for a in rel if a["classificacao"] in ("erro_comprovado", "recomendacao")]
        r.avaliados = (len(aplicadas) or 1) if rel else 0
        r.objetos = ([{"objeto": a["objeto"] or "", "artefato_id": a["artefato_id"], "linha": a["linha"]} for a in aplicadas]
                     or ([{"objeto": "(projeto)", "artefato_id": None, "linha": None}] if rel else []))
        for a in aplicadas:
            r.violacoes.append({"objeto": a["objeto"], "artefato_id": a["artefato_id"], "linha": a["linha"],
                                "evidencia": a["evidencia"]})
        if not rel:
            r.nao_verificado = f"A verificação {cod} não produziu resultados para este projeto (não aplicável ou inexistente)."
    if r.avaliados == 0 and not r.nao_verificado:
        r.nao_verificado = f"Não verificável: nenhum objeto aplicável nos artefatos. Requer {requisito(verif)}."
    return r
