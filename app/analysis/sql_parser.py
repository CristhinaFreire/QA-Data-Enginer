"""Extração de metadados de scripts SQL / DDL / PL-SQL Oracle.

Abordagem deliberadamente conservadora: o que não é reconhecido com segurança é
registrado como "não reconhecido", nunca inventado.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .sql_lexer import Comando, TextoLimpo, dividir_comandos, dividir_topo, fecha_parentese, limpar

IDENT = r'(?:"[^"]+"|[A-Za-z][\w$#]*)'
NOME_Q = rf"({IDENT}(?:\s*\.\s*{IDENT})?)"

PALAVRAS_RESERVADAS = {
    "SELECT", "WHERE", "GROUP", "ORDER", "HAVING", "UNION", "MINUS", "INTERSECT", "CONNECT", "START",
    "DUAL", "TABLE", "LATERAL", "THE", "ON", "SET", "VALUES", "AS", "WITH", "LEFT", "RIGHT", "INNER",
    "OUTER", "FULL", "CROSS", "JOIN", "NATURAL", "PARTITION", "SAMPLE", "FETCH", "OFFSET", "FOR", "IN",
    "NOT", "AND", "OR", "WHEN", "THEN", "ELSE", "END", "MATCHED", "USING", "INTO", "FROM", "BULK",
    "COLLECT", "LOG", "ERRORS", "RETURNING", "PIVOT", "UNPIVOT", "MODEL", "LOOP", "IS", "NULL",
}

TIPOS_ORACLE = {
    "VARCHAR2", "NVARCHAR2", "VARCHAR", "CHAR", "NCHAR", "NUMBER", "INTEGER", "INT", "SMALLINT", "FLOAT",
    "BINARY_FLOAT", "BINARY_DOUBLE", "DATE", "TIMESTAMP", "CLOB", "NCLOB", "BLOB", "BFILE", "LONG", "RAW",
    "ROWID", "UROWID", "XMLTYPE", "DECIMAL", "NUMERIC", "REAL", "DOUBLE", "INTERVAL", "BOOLEAN", "JSON",
}


def norm(nome: str) -> str:
    nome = re.sub(r"\s+", "", nome or "")
    partes = [p[1:-1] if p.startswith('"') else p.upper() for p in nome.split(".")]
    return ".".join(partes)


def separar(nome_q: str) -> tuple[str, str]:
    n = norm(nome_q)
    if "." in n:
        e, o = n.split(".", 1)
        return e, o
    return "", n


@dataclass
class ResultadoSQL:
    objetos: list[dict] = field(default_factory=list)
    constraints_alter: list[dict] = field(default_factory=list)
    comentarios: list[dict] = field(default_factory=list)
    operacoes: list[dict] = field(default_factory=list)  # DML: INSERT/MERGE/UPDATE/DELETE/TRUNCATE
    referencias: list[dict] = field(default_factory=list)  # leitura (FROM/JOIN/USING)
    consultas: list[dict] = field(default_factory=list)
    nao_reconhecidos: list[dict] = field(default_factory=list)
    problemas_lexicos: list[dict] = field(default_factory=list)
    total_comandos: int = 0

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


# ------------------------------------------------------------- utilitários
def _literal_original(cmd: Comando, ini_rel: int) -> str:
    """Recupera o texto de um literal '...' a partir da posição na versão limpa."""
    j = cmd.limpo.find("'", ini_rel)
    if j == -1:
        return ""
    k = j + 1
    while k < len(cmd.original):
        if cmd.original[k] == "'":
            if k + 1 < len(cmd.original) and cmd.original[k + 1] == "'":
                k += 2
                continue
            break
        k += 1
    return cmd.original[j + 1:k].replace("''", "'")


def _linha(cmd: Comando, rel: int) -> int:
    return cmd.linha + cmd.limpo.count("\n", 0, rel)


def tabelas_lidas(limpo: str) -> list[tuple[str, int]]:
    """Identifica tabelas/views em cláusulas FROM, JOIN e USING (posição relativa)."""
    achados: list[tuple[str, int]] = []
    for m in re.finditer(r"\bJOIN\s+" + NOME_Q, limpo, re.IGNORECASE):
        achados.append((m.group(1), m.start(1)))
    for m in re.finditer(r"\bUSING\s+" + NOME_Q, limpo, re.IGNORECASE):
        achados.append((m.group(1), m.start(1)))
    for m in re.finditer(r"\bFROM\b", limpo, re.IGNORECASE):
        ini = m.end()
        # lista FROM até a próxima cláusula no mesmo nível
        nivel, i = 0, ini
        while i < len(limpo):
            c = limpo[i]
            if c == "(":
                nivel += 1
            elif c == ")":
                if nivel == 0:
                    break
                nivel -= 1
            elif c == ";" and nivel == 0:
                break
            elif nivel == 0 and re.match(
                r"\b(WHERE|GROUP|ORDER|HAVING|UNION|MINUS|INTERSECT|CONNECT|START|JOIN|LEFT|RIGHT|INNER|FULL|CROSS|NATURAL|FETCH|FOR|WHEN|RETURNING|LOG|INTO|PIVOT|UNPIVOT)\b",
                limpo[i:], re.IGNORECASE) and (i == 0 or not (limpo[i - 1].isalnum() or limpo[i - 1] == "_")):
                break
            i += 1
        trecho = limpo[ini:i]
        for parte, off in dividir_topo(trecho):
            pm = re.match(r"\s*" + NOME_Q, parte)
            if pm and not parte.strip().startswith("("):
                achados.append((pm.group(1), ini + off + pm.start(1)))
    saida = []
    for nome, pos in achados:
        n = norm(nome)
        if n.split(".")[-1] in PALAVRAS_RESERVADAS:
            continue
        saida.append((n, pos))
    return saida


def _parse_colunas(corpo: str) -> tuple[list[dict], list[dict]]:
    colunas, constraints = [], []
    for item, _ in dividir_topo(corpo):
        it = " ".join(item.split())
        if not it:
            continue
        up = it.upper()
        nome_cons = ""
        mc = re.match(r"CONSTRAINT\s+(" + IDENT + r")\s+(.*)$", it, re.IGNORECASE)
        if mc:
            nome_cons, it, up = norm(mc.group(1)), mc.group(2), mc.group(2).upper()
        if re.match(r"(PRIMARY\s+KEY|UNIQUE|FOREIGN\s+KEY|CHECK)\b", up):
            constraints.append(_parse_constraint(nome_cons, it))
            continue
        m = re.match(r"(" + IDENT + r")\s+([A-Za-z_][\w ]*?)(\s*\([^)]*\))?(\s+.*)?$", it)
        if not m:
            continue
        nome = norm(m.group(1))
        tipo_base = m.group(2).strip().upper().split()[0]
        resto = (m.group(4) or "")
        tipo = tipo_base + (m.group(3) or "").replace(" ", "")
        if tipo_base not in TIPOS_ORACLE:
            tipo = (m.group(2).strip().upper() + (m.group(3) or "")).strip()
        elif tipo_base == "LONG" and re.match(r"\s+RAW\b", resto, re.IGNORECASE):
            tipo = "LONG RAW"  # só o texto exibido; tipo_base continua LONG (diagnósticos e regras não mudam)
        col = {
            "nome": nome, "tipo": tipo, "tipo_base": tipo_base,
            "nulo": not re.search(r"\bNOT\s+NULL\b", resto, re.IGNORECASE),
            "default": None,
        }
        md = re.search(r"\bDEFAULT\s+(.+?)(?=\s+(NOT\s+NULL|NULL|CONSTRAINT|PRIMARY|UNIQUE|REFERENCES|CHECK)\b|$)", resto, re.IGNORECASE)
        if md:
            col["default"] = md.group(1).strip()
        mpk = re.search(r"(?:\bCONSTRAINT\s+(" + IDENT + r")\s+)?\bPRIMARY\s+KEY\b", resto, re.IGNORECASE)
        if mpk:
            constraints.append({"tipo": "PK", "nome": norm(mpk.group(1)) if mpk.group(1) else "", "colunas": [nome]})
            col["nulo"] = False
        mr = re.search(r"(?:\bCONSTRAINT\s+(" + IDENT + r")\s+)?\bREFERENCES\s+" + NOME_Q + r"\s*(\(([^)]*)\))?", resto, re.IGNORECASE)
        if mr:
            constraints.append({"tipo": "FK", "nome": norm(mr.group(1)) if mr.group(1) else "", "colunas": [nome],
                                "ref_tabela": norm(mr.group(2)),
                                "ref_colunas": [norm(c) for c in (mr.group(4) or "").split(",") if c.strip()]})
        colunas.append(col)
    return colunas, constraints


def _parse_constraint(nome: str, texto: str) -> dict:
    up = texto.upper()
    cols = lambda s: [norm(c) for c in s.split(",") if c.strip()]  # noqa: E731
    if up.startswith("PRIMARY"):
        m = re.search(r"\(([^)]*)\)", texto)
        return {"tipo": "PK", "nome": nome, "colunas": cols(m.group(1)) if m else []}
    if up.startswith("UNIQUE"):
        m = re.search(r"\(([^)]*)\)", texto)
        return {"tipo": "UK", "nome": nome, "colunas": cols(m.group(1)) if m else []}
    if up.startswith("FOREIGN"):
        m = re.search(r"FOREIGN\s+KEY\s*\(([^)]*)\)\s*REFERENCES\s+" + NOME_Q + r"\s*(\(([^)]*)\))?", texto, re.IGNORECASE)
        if m:
            return {"tipo": "FK", "nome": nome, "colunas": cols(m.group(1)), "ref_tabela": norm(m.group(2)),
                    "ref_colunas": cols(m.group(4) or "")}
        return {"tipo": "FK", "nome": nome, "colunas": [], "ref_tabela": "", "ref_colunas": []}
    return {"tipo": "CHECK", "nome": nome, "expressao": texto[5:].strip()}


# ------------------------------------------------------------- comandos
def _create(cmd: Comando, r: ResultadoSQL) -> bool:
    L = cmd.limpo
    m = re.match(r"\s*CREATE\s+(OR\s+REPLACE\s+)?(EDITIONABLE\s+|NONEDITIONABLE\s+)?(FORCE\s+|NOFORCE\s+)?"
                 r"(GLOBAL\s+TEMPORARY\s+|PRIVATE\s+TEMPORARY\s+|UNIQUE\s+|BITMAP\s+|PUBLIC\s+)?"
                 r"(TABLE|VIEW|MATERIALIZED\s+VIEW|INDEX|SEQUENCE|PROCEDURE|FUNCTION|PACKAGE\s+BODY|PACKAGE|TRIGGER|SYNONYM|TYPE\s+BODY|TYPE)\s+"
                 + NOME_Q, L, re.IGNORECASE)
    if not m:
        return False
    tipo = " ".join(m.group(5).upper().split())
    esquema, nome = separar(m.group(6))
    det: dict = {"modificador": (m.group(4) or "").strip().upper(), "or_replace": bool(m.group(1))}
    pos = m.end()
    if tipo == "TABLE":
        resto = L[pos:]
        ma = re.match(r"\s*AS\s+", resto, re.IGNORECASE) or re.match(r"\s*(\([^)]*\))?\s*AS\s+SELECT", resto, re.IGNORECASE)
        abre = L.find("(", pos)
        if ma and (abre == -1 or abre > pos + ma.end()):
            det["ctas"] = True
            det["colunas"], det["constraints"] = [], []
            det["le_de"] = [t for t, _ in tabelas_lidas(L[pos:])]
        elif abre != -1:
            fecha = fecha_parentese(L, abre)
            corpo = L[abre + 1:fecha] if fecha != -1 else L[abre + 1:]
            det["colunas"], det["constraints"] = _parse_colunas(corpo)
            pos_fim = fecha + 1 if fecha != -1 else len(L)
            mp = re.search(r"\bPARTITION\s+BY\s+(RANGE|LIST|HASH)\s*\(([^)]*)\)", L[pos_fim:], re.IGNORECASE)
            if mp:
                det["particionamento"] = {"tipo": mp.group(1).upper(), "colunas": [norm(c) for c in mp.group(2).split(",")]}
            mt = re.search(r"\bTABLESPACE\s+(" + IDENT + ")", L[pos_fim:], re.IGNORECASE)
            if mt:
                det["tablespace"] = norm(mt.group(1))
            det["compress"] = bool(re.search(r"\bCOMPRESS\b", L[pos_fim:], re.IGNORECASE))
    elif tipo in ("VIEW", "MATERIALIZED VIEW"):
        mas = re.search(r"\bAS\b", L[pos:], re.IGNORECASE)
        sel = L[pos + mas.end():] if mas else ""
        det["le_de"] = sorted({t for t, _ in tabelas_lidas(sel)})
        det["select_estrela"] = bool(re.search(r"\bSELECT\s+(DISTINCT\s+)?(\w+\.)?\*", sel, re.IGNORECASE))
        mcols = re.match(r"\s*\(([^)]*)\)\s*AS\b", L[pos:], re.IGNORECASE)
        if mcols:
            det["colunas_declaradas"] = [norm(c) for c in mcols.group(1).split(",") if c.strip()]
        det["sql"] = cmd.original[:4000]
    elif tipo == "INDEX":
        mi = re.search(r"\bON\s+" + NOME_Q + r"\s*\(([^)]*)\)", L[pos:], re.IGNORECASE)
        if mi:
            det["tabela"] = norm(mi.group(1))
            det["colunas"] = [norm(c.split()[0]) for c in mi.group(2).split(",") if c.strip()]
        det["unico"] = "UNIQUE" in det["modificador"]
    elif tipo in ("PROCEDURE", "FUNCTION", "PACKAGE BODY", "TRIGGER", "PACKAGE", "TYPE", "TYPE BODY"):
        det.update(analisar_plsql(cmd))
        if tipo == "TRIGGER":
            mt = re.search(r"\bON\s+" + NOME_Q, L, re.IGNORECASE)
            if mt:
                det["tabela"] = norm(mt.group(1))
    elif tipo == "SYNONYM":
        ms = re.search(r"\bFOR\s+" + NOME_Q, L[pos:], re.IGNORECASE)
        if ms:
            det["alvo"] = norm(ms.group(1))
    r.objetos.append({"tipo": tipo, "esquema": esquema, "nome": nome, "linha": cmd.linha, "detalhes": det})
    return True


_PALAVRAS_DECL = {"CURSOR", "TYPE", "SUBTYPE", "PRAGMA", "PROCEDURE", "FUNCTION", "BEGIN", "END", "EXCEPTION",
                  "IS", "AS", "DECLARE", "RETURN", "CREATE", "PACKAGE", "BODY", "TRIGGER", "WHEN", "IF"}
_RX_IDENT_ORIG = re.compile(r'"[^"]+"|[A-Za-z][\w$#]*')


def _ident_original(cmd: Comando, ini: int) -> tuple[str, int] | None:
    """Identificador na posição `ini` do texto limpo, com a grafia ORIGINAL (caixa preservada)."""
    m = _RX_IDENT_ORIG.match(cmd.original, ini)
    return (m.group(0), m.end()) if m else None


def declaracoes_plsql(cmd: Comando) -> list[dict]:
    """Parâmetros e variáveis declarados em programas PL/SQL, com a grafia original.

    Aproximação léxica: parâmetros entre parênteses do cabeçalho de PROCEDURE/FUNCTION;
    variáveis nas seções declarativas (entre IS/AS do cabeçalho ou DECLARE e o BEGIN seguinte).
    """
    L = cmd.limpo
    out: list[dict] = []
    vistos: set[tuple[str, str, int]] = set()

    def add(nome: str, tipo: str, pos: int):
        k = (nome, tipo, pos)
        if k not in vistos:
            vistos.add(k)
            out.append({"nome": nome, "tipo": tipo, "linha": _linha(cmd, pos)})

    regioes: list[int] = []
    for m in re.finditer(r"\b(PROCEDURE|FUNCTION)\s+(" + IDENT + r")", L, re.IGNORECASE):
        p = m.end()
        while p < len(L) and L[p].isspace():
            p += 1
        if p < len(L) and L[p] == "(":
            fe = fecha_parentese(L, p)
            if fe != -1:
                for item, off in dividir_topo(L[p + 1:fe]):
                    ini = p + 1 + off + (len(item) - len(item.lstrip()))
                    r_ = _ident_original(cmd, ini)
                    if r_ and r_[0].upper() not in _PALAVRAS_DECL:
                        add(r_[0], "parametro", ini)
                p = fe + 1
        mr = re.match(r"\s*(RETURN\s+[\w$#.%]+\s*)?(DETERMINISTIC\s+|PIPELINED\s+|RESULT_CACHE\s+)*(IS|AS)\b", L[p:], re.IGNORECASE)
        if mr:
            regioes.append(p + mr.end())
    for m in re.finditer(r"\bPACKAGE\s+(BODY\s+)?" + IDENT + r"(\s*\.\s*" + IDENT + r")?\s+(IS|AS)\b|\bDECLARE\b", L, re.IGNORECASE):
        regioes.append(m.end())
    for ini_reg in regioes:
        fim = len(L)
        mb = re.search(r"\b(BEGIN|PROCEDURE|FUNCTION|END)\b", L[ini_reg:], re.IGNORECASE)
        if mb:
            fim = ini_reg + mb.start()
        trecho, pos = L[ini_reg:fim], ini_reg
        for stmt, off in dividir_topo(trecho, ";"):
            s = stmt.lstrip()
            if not s:
                continue
            md = re.match(r"([A-Za-z][\w$#]*)\s+(CONSTANT\s+)?([A-Za-z][\w$#.%]*)", s)
            if not md or md.group(1).upper() in _PALAVRAS_DECL or md.group(3).upper() == "EXCEPTION":
                continue
            ini = pos + off + (len(stmt) - len(s))
            r_ = _ident_original(cmd, ini)
            if r_:
                add(r_[0], "variavel", ini)
    return out


def analisar_plsql(cmd: Comando) -> dict:
    """Características de um bloco PL/SQL usadas por QA e descoberta."""
    L = cmd.limpo
    ops = []
    for op, alvo, rel in _dml(L):
        ops.append({"operacao": op, "tabela": alvo, "linha": _linha(cmd, rel)})
    return {
        "operacoes": ops,
        "declaracoes": declaracoes_plsql(cmd),
        "le_de": sorted({t for t, _ in tabelas_lidas(L)}),
        "tem_exception": bool(re.search(r"\bEXCEPTION\b", L, re.IGNORECASE)),
        "when_others": bool(re.search(r"\bWHEN\s+OTHERS\b", L, re.IGNORECASE)),
        "raise": bool(re.search(r"\b(RAISE|RAISE_APPLICATION_ERROR)\b", L, re.IGNORECASE)),
        "commit": len(re.findall(r"\bCOMMIT\b", L, re.IGNORECASE)),
        "execute_immediate": bool(re.search(r"\bEXECUTE\s+IMMEDIATE\b", L, re.IGNORECASE)),
        "log_erro": bool(re.search(r"\b(LOG_ERRO|PRC_LOG|SQLERRM|DBMS_UTILITY\.FORMAT_ERROR)", L, re.IGNORECASE)),
        "linhas": cmd.original.count("\n") + 1,
    }


def _dml(L: str) -> list[tuple[str, str, int]]:
    res = []
    for m in re.finditer(r"\bINSERT\s+(/\*.*?\*/\s*)?(ALL\s+)?INTO\s+" + NOME_Q, L, re.IGNORECASE | re.DOTALL):
        res.append(("INSERT", norm(m.group(3)), m.start()))
    for m in re.finditer(r"\bMERGE\s+(/\*.*?\*/\s*)?INTO\s+" + NOME_Q, L, re.IGNORECASE | re.DOTALL):
        res.append(("MERGE", norm(m.group(2)), m.start()))
    for m in re.finditer(r"(?<![\w.])UPDATE\s+(/\*.*?\*/\s*)?" + NOME_Q + r"(\s+\w+)?\s+SET\b", L, re.IGNORECASE | re.DOTALL):
        res.append(("UPDATE", norm(m.group(2)), m.start()))
    for m in re.finditer(r"\bDELETE\s+(/\*.*?\*/\s*)?(FROM\s+)?" + NOME_Q, L, re.IGNORECASE | re.DOTALL):
        alvo = norm(m.group(3))
        if alvo.split(".")[-1] not in PALAVRAS_RESERVADAS:
            res.append(("DELETE", alvo, m.start()))
    for m in re.finditer(r"\bTRUNCATE\s+TABLE\s+" + NOME_Q, L, re.IGNORECASE):
        res.append(("TRUNCATE", norm(m.group(1)), m.start()))
    return res


def _insert_detalhe(cmd: Comando) -> dict | None:
    L = cmd.limpo
    m = re.match(r"\s*INSERT\s+(/\*.*?\*/\s*)?INTO\s+" + NOME_Q + r"\s*(\w+\s*)?", L, re.IGNORECASE | re.DOTALL)
    if not m:
        return None
    pos = m.end()
    det: dict = {"tabela": norm(m.group(2)), "colunas": None, "qtd_valores": None, "fonte": None,
                 "append": bool(re.search(r"/\*\+[^*]*\bAPPEND\b", cmd.original[:400], re.IGNORECASE))}
    if L[pos:pos + 1] == "(":
        fecha = fecha_parentese(L, pos)
        if fecha != -1:
            det["colunas"] = [norm(c) for c, _ in dividir_topo(L[pos + 1:fecha]) if c.strip()]
            pos = fecha + 1
    resto = L[pos:]
    mv = re.match(r"\s*VALUES\s*\(", resto, re.IGNORECASE)
    if mv:
        abre = pos + mv.end() - 1
        fecha = fecha_parentese(L, abre)
        if fecha != -1:
            det["qtd_valores"] = len(dividir_topo(L[abre + 1:fecha]))
            det["fonte"] = "VALUES"
    else:
        ms = re.match(r"\s*(WITH\b.*?\)\s*)?SELECT\s+(DISTINCT\s+|ALL\s+|/\*.*?\*/\s*)?", resto, re.IGNORECASE | re.DOTALL)
        if ms:
            ini = pos + ms.end()
            fm = None
            nivel = 0
            for i in range(ini, len(L)):
                if L[i] == "(":
                    nivel += 1
                elif L[i] == ")":
                    nivel -= 1
                elif nivel == 0 and re.match(r"\bFROM\b", L[i:i + 5], re.IGNORECASE) and not (L[i - 1].isalnum() or L[i - 1] == "_"):
                    fm = i
                    break
            lista = L[ini:fm] if fm else L[ini:]
            det["fonte"] = "SELECT"
            if "*" not in lista.replace("/*", "").replace("*/", "") or re.search(r"COUNT\s*\(\s*\*", lista, re.IGNORECASE):
                det["qtd_valores"] = len(dividir_topo(lista))
            else:
                det["select_estrela"] = True
    return det


def _alter(cmd: Comando, r: ResultadoSQL) -> bool:
    L = cmd.limpo
    m = re.match(r"\s*ALTER\s+TABLE\s+" + NOME_Q + r"\s+ADD\s+(CONSTRAINT\s+(" + IDENT + r")\s+)?(.*)$",
                 L, re.IGNORECASE | re.DOTALL)
    if not m:
        return bool(re.match(r"\s*ALTER\b", L, re.IGNORECASE))
    corpo = " ".join(m.group(4).split())
    if re.match(r"\(?\s*(PRIMARY|UNIQUE|FOREIGN|CHECK)", corpo, re.IGNORECASE):
        c = _parse_constraint(norm(m.group(3) or ""), corpo.lstrip("(").rstrip(")") if corpo.startswith("(") else corpo)
        c.update({"tabela": norm(m.group(1)), "linha": cmd.linha})
        r.constraints_alter.append(c)
    return True


def _comment(cmd: Comando, r: ResultadoSQL) -> bool:
    m = re.match(r"\s*COMMENT\s+ON\s+(TABLE|COLUMN|MATERIALIZED\s+VIEW)\s+([\w$#\".]+)\s+IS\s+", cmd.limpo, re.IGNORECASE)
    if not m:
        return False
    alvo = norm(m.group(2))
    texto = _literal_original(cmd, m.end())
    item = {"nivel": m.group(1).upper().split()[0], "texto": texto, "linha": cmd.linha}
    if item["nivel"] == "COLUMN":
        partes = alvo.split(".")
        item["tabela"], item["coluna"] = ".".join(partes[:-1]), partes[-1]
    else:
        item["tabela"] = alvo
    r.comentarios.append(item)
    return True


def analisar_script(texto: str) -> ResultadoSQL:
    tl: TextoLimpo = limpar(texto)
    r = ResultadoSQL()
    r.problemas_lexicos = [p.__dict__ for p in tl.problemas]
    comandos = dividir_comandos(tl)
    r.total_comandos = len(comandos)
    for cmd in comandos:
        L = cmd.limpo.lstrip()
        palavra = (re.match(r"(\w+)", L) or [None, ""])[1].upper() if L else ""
        if palavra == "CREATE":
            if not _create(cmd, r):
                r.nao_reconhecidos.append({"linha": cmd.linha, "trecho": cmd.original[:160]})
            continue
        if palavra == "ALTER":
            _alter(cmd, r)
            continue
        if palavra == "COMMENT":
            _comment(cmd, r)
            continue
        if palavra in ("INSERT", "MERGE", "UPDATE", "DELETE", "TRUNCATE"):
            for op, alvo, rel in _dml(cmd.limpo)[:1]:
                item = {"operacao": op, "tabela": alvo, "linha": _linha(cmd, rel),
                        "tem_where": bool(re.search(r"\bWHERE\b", cmd.limpo, re.IGNORECASE)),
                        "le_de": sorted({t for t, _ in tabelas_lidas(cmd.limpo) if t != alvo}),
                        "trecho": cmd.original[:300]}
                if op == "INSERT":
                    item["insert"] = _insert_detalhe(cmd)
                r.operacoes.append(item)
            for t, rel in tabelas_lidas(cmd.limpo):
                r.referencias.append({"tabela": t, "linha": _linha(cmd, rel), "contexto": palavra})
            continue
        if palavra in ("SELECT", "WITH"):
            tabs = tabelas_lidas(cmd.limpo)
            r.consultas.append({"linha": cmd.linha, "tabelas": sorted({t for t, _ in tabs}), "trecho": cmd.original[:300]})
            for t, rel in tabs:
                r.referencias.append({"tabela": t, "linha": _linha(cmd, rel), "contexto": "SELECT"})
            continue
        if palavra in ("DECLARE", "BEGIN"):
            det = analisar_plsql(cmd)
            r.objetos.append({"tipo": "ANONYMOUS BLOCK", "esquema": "", "nome": f"BLOCO_L{cmd.linha}",
                              "linha": cmd.linha, "detalhes": det})
            continue
        if palavra in ("GRANT", "REVOKE", "DROP", "SET", "PROMPT", "EXEC", "EXECUTE", "COMMIT", "ROLLBACK", "SPOOL", "WHENEVER", "DEFINE"):
            continue
        r.nao_reconhecidos.append({"linha": cmd.linha, "trecho": cmd.original[:160]})
    return r
