"""Verificações técnicas objetivas (modo diagnóstico).

Funcionam sem nenhum padrão institucional aprovado. Cada verificação declara o que
consegue comprovar. Classificações:
  erro_comprovado – problema demonstrado por evidência nos artefatos;
  recomendacao    – melhoria sugerida com justificativa técnica;
  nao_verificado  – informação insuficiente para executar a validação;
  conforme        – verificação aplicável executada sem ocorrências.
Estas verificações NÃO representam padrões oficiais da QA Local.
"""
from __future__ import annotations

import csv
import io
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Callable

from ..models import Artefato
from . import sql_parser
from .catalogo import Catalogo, chave
from .sql_lexer import Comando, TextoLimpo, dividir_comandos, limpar

GRUPOS_TIPO = {
    "VARCHAR2": "char", "VARCHAR": "char", "CHAR": "char", "NVARCHAR2": "char", "NCHAR": "char",
    "NUMBER": "num", "INTEGER": "num", "INT": "num", "SMALLINT": "num", "DECIMAL": "num", "NUMERIC": "num",
    "FLOAT": "num", "BINARY_FLOAT": "num", "BINARY_DOUBLE": "num", "DATE": "date", "TIMESTAMP": "ts",
    "CLOB": "lob", "BLOB": "lob", "NCLOB": "lob", "RAW": "raw",
}
DATA_LITERAL = re.compile(r"^\s*\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}(\s+\d{1,2}:\d{2}(:\d{2})?)?\s*$")
NAO_COLUNAS = {"ROWNUM", "LEVEL", "ROWID", "SQLCODE", "SYSDATE", "NULL", "THEN", "ELSE", "AND", "OR", "WHEN", "IN"}


@dataclass
class FonteCodigo:
    rotulo: str
    artefato_id: int
    tl: TextoLimpo
    comandos: list[Comando]
    linha_base: int = 0
    objeto: str = ""


@dataclass
class DadosAnalise:
    catalogo: Catalogo
    fontes: list[FonteCodigo] = field(default_factory=list)
    documentos: list[dict] = field(default_factory=list)
    csvs: list[Artefato] = field(default_factory=list)
    mcp_habilitado: bool = False
    nomenclatura: object = None  # app.rules.nomenclatura.Contexto (declaração de escopo + itens documentais)


def montar_fontes(cat: Catalogo) -> list[FonteCodigo]:
    fontes = []
    for a in cat.artefatos.values():
        if a.tipo_detectado == "sql" and a.texto_extraido:
            tl = limpar(a.texto_extraido)
            fontes.append(FonteCodigo(a.nome_original, a.id, tl, dividir_comandos(tl)))
    for tipo in ("ODI_PROCEDURE", "ODI_KM"):
        for o in cat.odi.get(tipo, {}).values():
            if tipo == "ODI_KM":
                continue  # código de KM é genérico (templates); não analisado como SQL
            for cmd in o["detalhes"].get("comandos", []):
                if cmd.get("texto"):
                    tl = limpar(cmd["texto"])
                    fontes.append(FonteCodigo(f"{o['nome']} / {cmd.get('nome') or 'comando'}", o["artefato_id"], tl,
                                              dividir_comandos(tl), objeto=o["nome"]))
    for o in cat.odi.get("ODI_VARIABLE", {}).values():
        q = o["detalhes"].get("consulta_refresh")
        if q:
            tl = limpar(q)
            fontes.append(FonteCodigo(f"Variável {o['nome']} (refresh)", o["artefato_id"], tl, dividir_comandos(tl), objeto=o["nome"]))
    return fontes


def achado(codigo, titulo, classificacao, severidade, *, objeto="", artefato_id=None, linha=None, evidencia="",
           justificativa="", recomendacao="") -> dict:
    return {"origem": "diagnostico", "codigo": codigo, "titulo": titulo, "classificacao": classificacao,
            "severidade": severidade, "objeto": objeto, "artefato_id": artefato_id, "linha": linha,
            "evidencia": evidencia, "justificativa": justificativa, "recomendacao": recomendacao}


def _trecho(texto: str, ini: int, tam: int = 220) -> str:
    t = " ".join(texto[ini:ini + tam].split())
    return t + ("…" if len(texto) - ini > tam else "")


def _linha(f: FonteCodigo, pos: int) -> int:
    return f.tl.linha_de(pos)


def _comando_em(f: FonteCodigo, pos: int) -> Comando | None:
    for c in f.comandos:
        if c.inicio <= pos < c.inicio + len(c.limpo) + 1:
            return c
    return None


def _nome_objeto(f: FonteCodigo, pos: int) -> str:
    if f.objeto:
        return f.objeto
    c = _comando_em(f, pos)
    if c:
        m = re.match(r"\s*CREATE\s+(OR\s+REPLACE\s+)?(\w+\s+)*?(PROCEDURE|FUNCTION|PACKAGE\s+BODY|PACKAGE|TRIGGER|VIEW|TABLE)\s+"
                     + sql_parser.NOME_Q, c.limpo, re.IGNORECASE)
        if m:
            return chave(sql_parser.norm(m.group(4)))
    return ""


def _fim_sentenca(L: str, ini: int) -> int:
    nivel = 0
    for i in range(ini, len(L)):
        ch = L[i]
        if ch == "(":
            nivel += 1
        elif ch == ")":
            nivel -= 1
            if nivel < 0:
                return i
        elif ch == ";" and nivel <= 0:
            return i
    return len(L)


# =============================================================== verificações
def v_lexico(d: DadosAnalise):
    out, n = [], 0
    for f in d.fontes:
        n += 1
        for p in f.tl.problemas:
            out.append(achado("DIAG-LEX-001", "Erro léxico: " + p.mensagem, "erro_comprovado", "critica",
                              objeto=f.rotulo, artefato_id=f.artefato_id, linha=p.linha,
                              evidencia=f"{f.rotulo}, linha {p.linha}: " + p.mensagem,
                              justificativa="O analisador não encontrou o delimitador de fechamento até o fim do texto; o Oracle rejeitaria o comando.",
                              recomendacao="Fechar o literal/comentário ou remover o trecho incompleto."))
    return out, n


def v_parenteses(d: DadosAnalise):
    out, n = [], 0
    for f in d.fontes:
        for c in f.comandos:
            n += 1
            saldo = c.limpo.count("(") - c.limpo.count(")")
            if saldo:
                out.append(achado("DIAG-SQL-001", "Parênteses desbalanceados", "erro_comprovado", "critica",
                                  objeto=_nome_objeto(f, c.inicio) or f.rotulo, artefato_id=f.artefato_id, linha=c.linha,
                                  evidencia=f"Saldo de parênteses = {saldo:+d} (fora de strings e comentários). Início: {_trecho(c.original, 0, 160)}",
                                  justificativa="Um comando com parênteses sem par não é sintaticamente válido (ORA-00907/ORA-00933).",
                                  recomendacao="Revisar a abertura/fechamento de subconsultas, listas de colunas e chamadas de função."))
    return out, n


def _inserts(f: FonteCodigo):
    L = f.tl.limpo
    for m in re.finditer(r"\bINSERT\s+(?:ALL\s+)?INTO\b", L, re.IGNORECASE):
        fim = _fim_sentenca(L, m.start())
        cmd = Comando(f.tl.original[m.start():fim], L[m.start():fim], m.start(), _linha(f, m.start()), False)
        det = sql_parser._insert_detalhe(cmd)
        if det:
            yield det, cmd


def v_insert(d: DadosAnalise):
    out, n = [], 0
    cat = d.catalogo
    for f in d.fontes:
        for det, cmd in _inserts(f):
            cols_ddl = cat.colunas(det["tabela"])
            alvo = det["tabela"]
            nome = _nome_objeto(f, cmd.inicio) or f.rotulo
            if det["colunas"] is not None and det["qtd_valores"] is not None:
                n += 1
                if len(det["colunas"]) != det["qtd_valores"]:
                    out.append(achado("DIAG-SQL-002", f"INSERT em {alvo}: quantidade de colunas difere da de valores",
                                      "erro_comprovado", "critica", objeto=nome, artefato_id=f.artefato_id, linha=cmd.linha,
                                      evidencia=f"{len(det['colunas'])} coluna(s) declarada(s) × {det['qtd_valores']} expressão(ões) em {det['fonte']}. Trecho: {_trecho(cmd.original, 0)}",
                                      justificativa="O Oracle exige correspondência posicional (ORA-00913 too many values / ORA-00947 not enough values).",
                                      recomendacao="Alinhar a lista de colunas com a lista de expressões do VALUES/SELECT."))
            elif det["colunas"] is None and cols_ddl is not None and det["qtd_valores"] is not None:
                n += 1
                if len(cols_ddl) != det["qtd_valores"]:
                    out.append(achado("DIAG-SQL-002", f"INSERT sem lista de colunas em {alvo} não corresponde à DDL",
                                      "erro_comprovado", "alta", objeto=nome, artefato_id=f.artefato_id, linha=cmd.linha,
                                      evidencia=f"Tabela tem {len(cols_ddl)} coluna(s) na DDL do projeto; o comando fornece {det['qtd_valores']}.",
                                      justificativa="Sem lista explícita o Oracle usa todas as colunas na ordem da tabela.",
                                      recomendacao="Declarar a lista de colunas explicitamente no INSERT."))
            if det["colunas"] and cols_ddl is not None:
                n += 1
                faltam = [c for c in det["colunas"] if c not in cols_ddl]
                if faltam:
                    t = cat.tabelas[chave(alvo)]
                    out.append(achado("DIAG-SQL-003", f"INSERT referencia coluna(s) inexistente(s) em {alvo}",
                                      "erro_comprovado", "critica", objeto=nome, artefato_id=f.artefato_id, linha=cmd.linha,
                                      evidencia=f"Coluna(s) {', '.join(faltam)} não constam na DDL de {alvo} ({cat.local(t)}).",
                                      justificativa="Coluna inexistente gera ORA-00904 (invalid identifier).",
                                      recomendacao="Corrigir o nome da coluna ou atualizar a DDL versionada no projeto."))
            if det.get("select_estrela"):
                out.append(achado("DIAG-SQL-005", f"INSERT … SELECT * em {alvo}", "recomendacao", "media",
                                  objeto=nome, artefato_id=f.artefato_id, linha=cmd.linha, evidencia=_trecho(cmd.original, 0),
                                  justificativa="SELECT * acopla a carga à ordem física das colunas da origem; mudanças na origem quebram ou corrompem a carga silenciosamente.",
                                  recomendacao="Listar explicitamente as colunas da origem e do destino."))
    return out, n


def v_dml_sem_where(d: DadosAnalise):
    out, n = [], 0
    for f in d.fontes:
        L = f.tl.limpo
        for m in re.finditer(r"(?<![\w.])(UPDATE|DELETE)\b(?!\s+SET\b)", L, re.IGNORECASE):
            # ignora UPDATE dentro de MERGE (WHEN MATCHED THEN UPDATE) e FOR UPDATE
            antes = L[max(0, m.start() - 25):m.start()].upper()
            if re.search(r"(THEN|FOR)\s*$", antes):
                continue
            fim = _fim_sentenca(L, m.start())
            sent = L[m.start():fim]
            if m.group(1).upper() == "UPDATE" and not re.search(r"\bSET\b", sent, re.IGNORECASE):
                continue
            n += 1
            if not re.search(r"\bWHERE\b", sent, re.IGNORECASE):
                alvo = (re.match(r"(?:UPDATE|DELETE)\s+(?:FROM\s+)?" + sql_parser.NOME_Q, sent, re.IGNORECASE) or [None, "?"])[1]
                out.append(achado("DIAG-SQL-004", f"{m.group(1).upper()} sem cláusula WHERE em {sql_parser.norm(alvo)}",
                                  "recomendacao", "alta", objeto=_nome_objeto(f, m.start()) or f.rotulo,
                                  artefato_id=f.artefato_id, linha=_linha(f, m.start()),
                                  evidencia=_trecho(f.tl.original, m.start()),
                                  justificativa="Afeta todas as linhas da tabela. Se for recarga completa intencional, DELETE total gera undo/redo excessivo e mantém a tabela bloqueada.",
                                  recomendacao="Confirmar a intenção; para recarga total avaliar TRUNCATE (ou troca de partição); caso contrário, restringir com WHERE."))
    return out, n


def v_select_estrela_view(d: DadosAnalise):
    out, n = [], 0
    for v in d.catalogo.views.values():
        n += 1
        if v["detalhes"].get("select_estrela"):
            out.append(achado("DIAG-SQL-005", f"View {v['nome']} usa SELECT *", "recomendacao", "media",
                              objeto=v["nome"], artefato_id=v["artefato_id"], linha=v["linha"],
                              evidencia=f"Definida em {d.catalogo.local(v)} com SELECT * / alias.*",
                              justificativa="Em Oracle a lista de colunas de uma view é fixada na criação; colunas novas na tabela base não aparecem e a view pode ficar inválida.",
                              recomendacao="Declarar explicitamente as colunas da view."))
    return out, n


def v_conversao_implicita(d: DadosAnalise):
    out, n = [], 0
    tipos_col: dict[str, set[str]] = defaultdict(set)
    for t in d.catalogo.tabelas.values():
        for c in t["colunas"].values():
            tipos_col[c["nome"]].add(GRUPOS_TIPO.get(c["tipo_base"], c["tipo_base"]))
    for f in d.fontes:
        L, O = f.tl.limpo, f.tl.original
        for m in re.finditer(r"(?:\b\w+\.)?(\w+)\s*(=|<>|!=|>=|<=|>|<)\s*'", L):
            ini_lit = m.end() - 1
            fim_lit = O.find("'", ini_lit + 1)
            literal = O[ini_lit + 1:fim_lit] if fim_lit != -1 else ""
            col = m.group(1).upper()
            if col in NAO_COLUNAS:
                continue
            n += 1
            grupos = tipos_col.get(col, set())
            if DATA_LITERAL.match(literal) and (not grupos or grupos & {"date", "ts"}):
                out.append(achado("DIAG-SQL-006", f"Comparação de {col} com literal de data em texto", "recomendacao", "media",
                                  objeto=_nome_objeto(f, m.start()) or f.rotulo, artefato_id=f.artefato_id,
                                  linha=_linha(f, m.start()), evidencia=_trecho(O, m.start(), 120),
                                  justificativa="A conversão implícita depende de NLS_DATE_FORMAT da sessão; o mesmo código pode falhar (ORA-01843/ORA-01861) ou filtrar errado em outro ambiente.",
                                  recomendacao=f"Usar TO_DATE('{literal}', '<formato>') ou literal ANSI DATE 'AAAA-MM-DD'."))
        for m in re.finditer(r"(?:\b\w+\.)?(\w+)\s*(=|<>|!=|>=|<=|>|<)\s*(-?\d+(?:\.\d+)?)\b(?!\s*\.)", L):
            col = m.group(1).upper()
            if col in NAO_COLUNAS or col.isdigit():
                continue
            grupos = tipos_col.get(col)
            if not grupos:
                continue
            n += 1
            if grupos <= {"char"}:
                out.append(achado("DIAG-SQL-007", f"Coluna textual {col} comparada a número", "recomendacao", "alta",
                                  objeto=_nome_objeto(f, m.start()) or f.rotulo, artefato_id=f.artefato_id,
                                  linha=_linha(f, m.start()), evidencia=_trecho(O, m.start(), 120),
                                  justificativa=f"{col} é VARCHAR2/CHAR nas DDLs do projeto. O Oracle aplica TO_NUMBER na coluna: invalida o uso de índice e gera ORA-01722 se houver valor não numérico.",
                                  recomendacao=f"Comparar com literal texto ('{m.group(3)}') ou corrigir o tipo da coluna."))
    return out, n


def v_not_in(d: DadosAnalise):
    out, n = [], 0
    for f in d.fontes:
        for m in re.finditer(r"\bNOT\s+IN\s*\(\s*SELECT\b", f.tl.limpo, re.IGNORECASE):
            n += 1
            out.append(achado("DIAG-SQL-008", "NOT IN com subconsulta", "recomendacao", "baixa",
                              objeto=_nome_objeto(f, m.start()) or f.rotulo, artefato_id=f.artefato_id,
                              linha=_linha(f, m.start()), evidencia=_trecho(f.tl.original, m.start(), 160),
                              justificativa="Se a subconsulta retornar algum NULL, NOT IN não retorna nenhuma linha (lógica de três valores).",
                              recomendacao="Usar NOT EXISTS ou garantir NOT NULL na coluna da subconsulta."))
    return out, n


def v_excecoes(d: DadosAnalise):
    out, n = [], 0
    for f in d.fontes:
        L = f.tl.limpo
        for m in re.finditer(r"\bWHEN\s+OTHERS\s+THEN\b", L, re.IGNORECASE):
            n += 1
            prox = re.search(r"\bEND\b|\bWHEN\b", L[m.end():], re.IGNORECASE)
            corpo = L[m.end(): m.end() + (prox.start() if prox else len(L))]
            nome = _nome_objeto(f, m.start()) or f.rotulo
            if re.fullmatch(r"\s*NULL\s*;\s*", corpo, re.IGNORECASE):
                out.append(achado("DIAG-PLSQL-001", "Exceção silenciada (WHEN OTHERS THEN NULL)", "recomendacao", "alta",
                                  objeto=nome, artefato_id=f.artefato_id, linha=_linha(f, m.start()),
                                  evidencia=_trecho(f.tl.original, m.start(), 80),
                                  justificativa="Qualquer erro é descartado sem registro: a carga termina como sucesso com dados incompletos.",
                                  recomendacao="Registrar o erro (SQLCODE/SQLERRM, DBMS_UTILITY.FORMAT_ERROR_BACKTRACE) e propagar com RAISE."))
            elif not re.search(r"\bRAISE(_APPLICATION_ERROR)?\b", corpo, re.IGNORECASE):
                out.append(achado("DIAG-PLSQL-002", "WHEN OTHERS sem RAISE", "recomendacao", "media",
                                  objeto=nome, artefato_id=f.artefato_id, linha=_linha(f, m.start()),
                                  evidencia=_trecho(f.tl.original, m.start(), 160),
                                  justificativa="O erro é tratado mas não propagado; o orquestrador (ODI/scheduler) não identifica a falha.",
                                  recomendacao="Após registrar o erro, relançar com RAISE ou RAISE_APPLICATION_ERROR."))
    return out, n


def v_commit_loop(d: DadosAnalise):
    out, n = [], 0
    for f in d.fontes:
        L = f.tl.limpo
        tokens = list(re.finditer(r"\bEND\s+LOOP\b|\bLOOP\b|\bCOMMIT\b", L, re.IGNORECASE))
        prof = 0
        for t in tokens:
            tok = " ".join(t.group(0).upper().split())
            if tok == "END LOOP":
                prof = max(0, prof - 1)
            elif tok == "LOOP":
                prof += 1
            else:
                n += 1
                if prof > 0:
                    out.append(achado("DIAG-PLSQL-003", "COMMIT dentro de LOOP", "recomendacao", "media",
                                      objeto=_nome_objeto(f, t.start()) or f.rotulo, artefato_id=f.artefato_id,
                                      linha=_linha(f, t.start()), evidencia=_trecho(f.tl.original, t.start(), 60),
                                      justificativa="Commits por linha degradam desempenho, aumentam risco de ORA-01555 e deixam a carga parcialmente gravada em caso de falha.",
                                      recomendacao="Preferir processamento em conjunto (SQL set-based/BULK) com COMMIT ao final ou por lote controlado."))
    return out, n


def v_sql_dinamico(d: DadosAnalise):
    out, n = [], 0
    for f in d.fontes:
        L = f.tl.limpo
        for m in re.finditer(r"\bEXECUTE\s+IMMEDIATE\b", L, re.IGNORECASE):
            n += 1
            fim = _fim_sentenca(L, m.start())
            if "||" in L[m.start():fim]:
                out.append(achado("DIAG-PLSQL-004", "SQL dinâmico montado por concatenação", "recomendacao", "media",
                                  objeto=_nome_objeto(f, m.start()) or f.rotulo, artefato_id=f.artefato_id,
                                  linha=_linha(f, m.start()), evidencia=_trecho(f.tl.original, m.start(), 160),
                                  justificativa="Concatenação de valores impede reuso de plano (hard parse) e expõe a injeção de SQL.",
                                  recomendacao="Usar variáveis de ligação (USING) e DBMS_ASSERT para nomes de objetos."))
    return out, n


def v_pk(d: DadosAnalise):
    out, n = [], 0
    for t in d.catalogo.tabelas.values():
        if t["detalhes"].get("ctas") or "TEMPORARY" in t["detalhes"].get("modificador", ""):
            continue
        n += 1
        if not any(c["tipo"] == "PK" for c in t["constraints"]):
            out.append(achado("DIAG-MOD-001", f"Tabela {t['nome']} sem chave primária", "recomendacao", "media",
                              objeto=t["nome"], artefato_id=t["artefato_id"], linha=t["linha"],
                              evidencia=f"Nenhuma PRIMARY KEY inline, out-of-line ou via ALTER TABLE nos scripts do projeto ({d.catalogo.local(t)}).",
                              justificativa="Sem PK não há garantia de unicidade e a tabela não pode ser referenciada por FK; duplicidades na carga passam despercebidas.",
                              recomendacao="Definir PK (natural ou surrogate) ou documentar por que a tabela não a possui (ex.: staging transitória)."))
    return out, n


def v_integridade(d: DadosAnalise):
    out, n = [], 0
    cat = d.catalogo
    for t in cat.tabelas.values():
        for c in t["constraints"]:
            faltam = [col for col in c.get("colunas", []) if col not in t["colunas"]]
            if c["tipo"] in ("PK", "UK", "FK"):
                n += 1
                if faltam and t["colunas"]:
                    out.append(achado("DIAG-MOD-006", f"Constraint {c.get('nome') or c['tipo']} em {t['nome']} usa coluna inexistente",
                                      "erro_comprovado", "critica", objeto=t["nome"], artefato_id=c.get("artefato_id", t["artefato_id"]),
                                      linha=c.get("linha", t["linha"]), evidencia=f"Coluna(s) {', '.join(faltam)} não existem na DDL de {t['nome']}.",
                                      justificativa="ORA-00904: invalid identifier ao criar a constraint.",
                                      recomendacao="Corrigir o nome da coluna na constraint."))
            if c["tipo"] != "FK":
                continue
            ref = cat.tabelas.get(chave(c.get("ref_tabela", "")))
            rotulo = c.get("nome") or f"FK {t['nome']}({', '.join(c['colunas'])})"
            if ref is None:
                out.append(achado("DIAG-MOD-003", f"{rotulo}: tabela referenciada {c.get('ref_tabela')} fora do projeto",
                                  "nao_verificado", "baixa", objeto=t["nome"], artefato_id=c.get("artefato_id", t["artefato_id"]),
                                  linha=c.get("linha", t["linha"]),
                                  evidencia=f"Referencia {c.get('ref_tabela')}, cuja DDL não foi fornecida.",
                                  justificativa="Sem a DDL da tabela pai (ou consulta ao dicionário via MCP) não é possível validar tipos e chave referenciada.",
                                  recomendacao="Incluir a DDL da tabela referenciada no projeto."))
                continue
            pk = next((x["colunas"] for x in ref["constraints"] if x["tipo"] == "PK"), [])
            ref_cols = c.get("ref_colunas") or pk
            faltam_ref = [x for x in ref_cols if x not in ref["colunas"]]
            if faltam_ref:
                out.append(achado("DIAG-MOD-006", f"{rotulo}: coluna(s) referenciada(s) inexistente(s) em {ref['nome']}",
                                  "erro_comprovado", "critica", objeto=t["nome"], artefato_id=c.get("artefato_id", t["artefato_id"]),
                                  linha=c.get("linha", t["linha"]), evidencia=f"{', '.join(faltam_ref)} não existem em {ref['nome']} ({cat.local(ref)}).",
                                  justificativa="ORA-00904 ao criar a FK.", recomendacao="Corrigir as colunas referenciadas."))
                continue
            chaves_ref = [x["colunas"] for x in ref["constraints"] if x["tipo"] in ("PK", "UK")]
            if not ref_cols or sorted(ref_cols) not in [sorted(k) for k in chaves_ref]:
                out.append(achado("DIAG-MOD-004", f"{rotulo}: {ref['nome']}({', '.join(ref_cols) or '?'}) não é PK/UK",
                                  "erro_comprovado", "critica", objeto=t["nome"], artefato_id=c.get("artefato_id", t["artefato_id"]),
                                  linha=c.get("linha", t["linha"]),
                                  evidencia=f"Chaves únicas declaradas em {ref['nome']}: {chaves_ref or 'nenhuma'} ({cat.local(ref)}).",
                                  justificativa="ORA-02270: no matching unique or primary key for this column-list.",
                                  recomendacao=f"Criar PK/UK em {ref['nome']} sobre a(s) coluna(s) referenciada(s) ou ajustar a FK."))
            for col_f, col_r in zip(c.get("colunas", []), ref_cols):
                cf, cr = t["colunas"].get(col_f), ref["colunas"].get(col_r)
                if cf and cr and GRUPOS_TIPO.get(cf["tipo_base"]) != GRUPOS_TIPO.get(cr["tipo_base"]):
                    out.append(achado("DIAG-MOD-002", f"{rotulo}: tipos incompatíveis {col_f} ({cf['tipo']}) × {ref['nome']}.{col_r} ({cr['tipo']})",
                                      "erro_comprovado", "critica", objeto=t["nome"], artefato_id=c.get("artefato_id", t["artefato_id"]),
                                      linha=c.get("linha", t["linha"]), evidencia=f"{t['nome']}.{col_f} {cf['tipo']} referencia {ref['nome']}.{col_r} {cr['tipo']}.",
                                      justificativa="ORA-02267: column type incompatible with referenced column type.",
                                      recomendacao="Alinhar o tipo de dado da coluna filha ao da coluna referenciada."))
    for i in cat.indices.values():
        t = cat.tabelas.get(chave(i["detalhes"].get("tabela", "")))
        if not t:
            continue
        n += 1
        faltam = [c for c in i["detalhes"].get("colunas", []) if c not in t["colunas"]]
        if faltam:
            out.append(achado("DIAG-MOD-005", f"Índice {i['nome']} usa coluna inexistente em {t['nome']}", "erro_comprovado", "alta",
                              objeto=i["nome"], artefato_id=i["artefato_id"], linha=i["linha"],
                              evidencia=f"Coluna(s) {', '.join(faltam)} não existem na DDL de {t['nome']} ({cat.local(t)}).",
                              justificativa="ORA-00904 ao criar o índice.", recomendacao="Corrigir o nome da coluna indexada."))
    return out, n


def v_duplicados(d: DadosAnalise):
    out = []
    for dup in d.catalogo.duplicados:
        out.append(achado("DIAG-MOD-007", f"{dup['tipo']} {dup['nome']} definido mais de uma vez" + (" com definições diferentes" if dup["divergente"] else ""),
                          "recomendacao", "media" if dup["divergente"] else "baixa", objeto=dup["nome"],
                          evidencia="Locais: " + "; ".join(dup["locais"]),
                          justificativa="Definições concorrentes tornam incerto qual versão está implantada.",
                          recomendacao="Manter uma única definição versionada por objeto."))
    total = len(d.catalogo.todos_oracle())
    return out, total


def v_referencias(d: DadosAnalise):
    cat = d.catalogo
    ctes = set()
    for f in d.fontes:
        ctes |= {m.group(1).upper() for m in re.finditer(r"(?:\bWITH|,)\s+(\w+)\s+AS\s*\(", f.tl.limpo, re.IGNORECASE)}
    locais: dict[str, list[tuple[str, int | None, int | None]]] = defaultdict(list)

    def add(nome, onde, art, linha):
        k = chave(nome)
        if k and k not in ctes:
            locais[k].append((onde, art, linha))

    for r in cat.referencias:
        add(r["tabela"], cat.local(r), r["artefato_id"], r.get("linha"))
    for op in cat.operacoes:
        add(op["tabela"], f"{op['operacao']} em {op['origem']}", op["artefato_id"], op.get("linha"))
        for t in op.get("le_de", []):
            add(t, f"leitura em {op['origem']}", op["artefato_id"], op.get("linha"))
    for v in cat.views.values():
        for t in v["detalhes"].get("le_de", []):
            add(t, f"view {v['nome']}", v["artefato_id"], v["linha"])
    for p in cat.programas.values():
        for t in p["detalhes"].get("le_de", []):
            add(t, f"{p['tipo'].lower()} {p['nome']}", p["artefato_id"], p["linha"])
    for m in cat.odi.get("ODI_MAPPING", {}).values():
        for t in m["detalhes"].get("fontes", []) + ([m["detalhes"]["alvo"]] if m["detalhes"].get("alvo") else []):
            add(t, f"mapping ODI {m['nome']}", m["artefato_id"], None)
    for f in d.fontes:
        if not f.objeto:
            continue  # scripts já estão em cat.referencias/operacoes
        for op, alvo, pos in sql_parser._dml(f.tl.limpo):
            add(alvo, f"{op} em {f.rotulo}", f.artefato_id, None)
        for t, pos in sql_parser.tabelas_lidas(f.tl.limpo):
            add(t, f"leitura em {f.rotulo}", f.artefato_id, None)
    out = []
    for nome, ls in sorted(locais.items()):
        if cat.existe(nome) or cat.existe_em_odi(nome) or chave(nome) in cat.programas:
            continue
        exemplos = "; ".join(sorted({l[0] for l in ls})[:5])
        out.append(achado("DIAG-REF-001", f"Objeto {nome} referenciado sem definição disponível", "nao_verificado", "media",
                          objeto=nome, artefato_id=ls[0][1], linha=ls[0][2],
                          evidencia=f"{len(ls)} referência(s): {exemplos}",
                          justificativa=("A DDL não está entre os artefatos e a consulta ao dicionário Oracle (MCP) está desabilitada; não é possível confirmar existência, colunas ou tipos."
                                         if not d.mcp_habilitado else "Objeto não encontrado nos artefatos; confirmar no dicionário de dados."),
                          recomendacao="Anexar a DDL do objeto ao projeto ou habilitar a consulta somente leitura ao dicionário."))
    return out, len(locais)


def v_odi(d: DadosAnalise):
    out, n = [], 0
    cat = d.catalogo
    for p in cat.odi.get("ODI_PACKAGE", {}).values():
        passos = p["detalhes"].get("passos", [])
        if not passos:
            continue
        n += 1
        if not any(s.get("proximo_ko") for s in passos):
            out.append(achado("DIAG-ODI-002", f"Package {p['nome']} sem fluxo de falha (KO)", "recomendacao", "media",
                              objeto=p["nome"], artefato_id=p["artefato_id"],
                              evidencia=f"{len(passos)} passo(s); nenhum possui próximo passo em caso de erro.",
                              justificativa="Falhas encerram o package sem notificação ou registro específico do processo.",
                              recomendacao="Adicionar passo de tratamento/notificação no caminho KO dos passos críticos."))
    for v in cat.odi.get("ODI_VARIABLE", {}).values():
        n += 1
        det = v["detalhes"]
        if not det.get("consulta_refresh") and not det.get("valor_padrao"):
            out.append(achado("DIAG-ODI-003", f"Variável {v['nome']} sem consulta de refresh e sem valor padrão", "recomendacao", "baixa",
                              objeto=v["nome"], artefato_id=v["artefato_id"], evidencia="Campos de refresh e DefV vazios no export.",
                              justificativa="Variável pode ser avaliada vazia em execução, alterando filtros de carga incremental.",
                              recomendacao="Definir consulta de refresh ou valor padrão, ou remover a variável se não utilizada."))
    for pr in cat.odi.get("ODI_PROCEDURE", {}).values():
        for c in pr["detalhes"].get("comandos", []):
            n += 1
            if c.get("ignora_erros"):
                out.append(achado("DIAG-ODI-004", f"Procedure {pr['nome']}: comando '{c.get('nome')}' ignora erros", "recomendacao", "media",
                                  objeto=pr["nome"], artefato_id=pr["artefato_id"], evidencia=_trecho(c.get("texto", ""), 0, 160),
                                  justificativa="Erros deste comando não interrompem a execução nem aparecem como falha no Operator.",
                                  recomendacao="Desmarcar 'Ignore Errors' ou justificar e registrar o motivo na documentação."))
    for m in cat.odi.get("ODI_MAPPING", {}).values():
        n += 1
        if m["detalhes"].get("alvo_inferido"):
            out.append(achado("DIAG-ODI-006", f"Mapping {m['nome']}: alvo inferido por heurística", "nao_verificado", "baixa",
                              objeto=m["nome"], artefato_id=m["artefato_id"],
                              evidencia=f"Alvo assumido: {m['detalhes'].get('alvo')} (último datastore do mapping).",
                              justificativa="O export não marcou explicitamente o componente alvo.",
                              recomendacao="Confirmar o datastore alvo no ODI Studio."))
    for ds in cat.odi.get("ODI_DATASTORE", {}).values():
        t = cat.tabelas.get(chave(ds["nome"])) or cat.tabelas.get(chave(ds["detalhes"].get("recurso", "")))
        if not t or not ds["detalhes"].get("colunas"):
            continue
        n += 1
        odi_cols = {c["nome"].upper(): c for c in ds["detalhes"]["colunas"]}
        so_odi = sorted(set(odi_cols) - set(t["colunas"]))
        so_ddl = sorted(set(t["colunas"]) - set(odi_cols))
        tipos = [f"{k} (ODI {odi_cols[k]['tipo']} × DDL {t['colunas'][k]['tipo']})" for k in odi_cols
                 if k in t["colunas"] and odi_cols[k]["tipo"] and GRUPOS_TIPO.get(odi_cols[k]["tipo"].upper().split("(")[0]) != GRUPOS_TIPO.get(t["colunas"][k]["tipo_base"])]
        if so_odi or so_ddl or tipos:
            partes = []
            if so_odi:
                partes.append("só no modelo ODI: " + ", ".join(so_odi))
            if so_ddl:
                partes.append("só na DDL: " + ", ".join(so_ddl))
            if tipos:
                partes.append("tipos divergentes: " + "; ".join(tipos))
            out.append(achado("DIAG-ODI-005", f"Datastore ODI {ds['nome']} diverge da DDL Oracle", "recomendacao", "alta",
                              objeto=ds["nome"], artefato_id=ds["artefato_id"], evidencia=" | ".join(partes) + f" (DDL em {cat.local(t)})",
                              justificativa="Modelo ODI desatualizado em relação ao banco gera erros de mapeamento ou perda silenciosa de colunas.",
                              recomendacao="Fazer reverse-engineering do datastore no ODI ou corrigir a DDL versionada."))
    return out, n


def v_documentacao(d: DadosAnalise):
    """Documento × objetos entregues. Só compara um objeto citado quando o tipo de artefato que o
    definiria foi enviado (ex.: tabela só é comparada se há SQL/DDL; mapping só se há XML ODI).
    Sem esse artefato, a pendência é tratada pela análise documental (verificações dependentes)."""
    from .documental import REQUISITO_POR_TIPO
    cat = d.catalogo
    tem = {"sql": bool(cat.todos_oracle()), "odi": bool(cat.todos_odi())}
    conhecidos = {chave(o["nome"]) for o in cat.todos_oracle() + cat.todos_odi()}
    colunas = {c for t in cat.tabelas.values() for c in t["colunas"]}
    out, n = [], 0
    for doc in d.documentos:
        tipos = doc.get("mencoes_tipo", {})
        for nome, linha in doc.get("mencoes", {}).items():
            k = chave(nome)
            familia = REQUISITO_POR_TIPO.get(tipos.get(nome, ""), (None, None, None))[2]
            if k in colunas or not familia or not tem.get(familia):
                continue
            n += 1
            if k not in conhecidos:
                out.append(achado("DIAG-DOC-001", f"{nome} citado na documentação e não encontrado nos artefatos", "nao_verificado", "media",
                                  objeto=nome, artefato_id=doc["artefato_id"], linha=linha,
                                  evidencia=f"{doc['nome']}, linha {linha} ({tipos.get(nome, '?').lower()})",
                                  justificativa="Divergência entre documentação e objetos entregues: o objeto pode faltar no pacote, ter sido renomeado ou a documentação estar desatualizada.",
                                  recomendacao="Confirmar o nome do objeto e anexar sua definição, ou corrigir a documentação."))
    return out, n


def v_dados(d: DadosAnalise):
    out, n = [], 0
    cat = d.catalogo
    for a in d.csvs:
        meta = a.metadados or {}
        texto = a.texto_extraido or ""
        if not texto:
            continue
        n += 1
        linhas = list(csv.reader(io.StringIO(texto), delimiter=meta.get("delimitador", ",")))
        if not linhas:
            continue
        cab = [c.strip().upper() for c in linhas[0]]
        dados = linhas[1:]
        alvo = next((t for k, t in cat.tabelas.items() if k in a.nome_original.upper()), None)
        pk = next((c["colunas"] for c in alvo["constraints"] if c["tipo"] == "PK"), None) if alvo else None
        if pk and all(c in cab for c in pk):
            idx = [cab.index(c) for c in pk]
            vistos, dup = set(), defaultdict(int)
            for r in dados:
                k = tuple(r[i] if i < len(r) else "" for i in idx)
                if k in vistos:
                    dup[k] += 1
                vistos.add(k)
            if dup:
                ex = "; ".join(f"{dict(zip(pk, k))} (+{q})" for k, q in list(dup.items())[:5])
                out.append(achado("DIAG-DADOS-001", f"Duplicidade da chave {', '.join(pk)} em {a.nome_original}", "erro_comprovado", "alta",
                                  objeto=alvo["nome"], artefato_id=a.id,
                                  evidencia=f"{sum(dup.values())} linha(s) repetem a PK de {alvo['nome']}. Exemplos: {ex}",
                                  justificativa=f"Os dados violariam a PRIMARY KEY de {alvo['nome']} (ORA-00001).",
                                  recomendacao="Deduplicar na origem/staging ou revisar a granularidade da chave."))
            continue
        q = meta.get("linhas_duplicadas", 0)
        if q:
            out.append(achado("DIAG-DADOS-002", f"Linhas totalmente duplicadas em {a.nome_original}", "recomendacao", "media",
                              objeto=a.nome_original, artefato_id=a.id, evidencia=f"{q} linha(s) idênticas a outra(s) em {len(dados)}.",
                              justificativa="Duplicidades exatas costumam indicar extração repetida ou junção multiplicadora.",
                              recomendacao="Confirmar a granularidade esperada do arquivo e a regra de unicidade."))
    if cat.tabelas:
        out.append(achado("DIAG-DADOS-900", "Verificações sobre dados do banco não executadas", "nao_verificado", "info",
                          objeto="(projeto)",
                          evidencia="Duplicidades, órfãos de FK e reconciliação origem × destino exigem consulta aos dados.",
                          justificativa="Integração MCP Oracle desabilitada nesta etapa (somente leitura, sob autorização).",
                          recomendacao="Habilitar a consulta somente leitura quando autorizado ou anexar extrações de amostra (CSV)."))
    return out, n


@dataclass
class Verificacao:
    codigo: str
    titulo: str
    categoria: str
    fn: Callable[[DadosAnalise], tuple[list[dict], int]]
    requer: str = ""


VERIFICACOES: list[Verificacao] = [
    Verificacao("DIAG-LEX-001", "Integridade léxica (strings, comentários, identificadores)", "sql", v_lexico, "SQL/PL-SQL ou procedures ODI"),
    Verificacao("DIAG-SQL-001", "Balanceamento de parênteses", "sql", v_parenteses, "SQL/PL-SQL ou procedures ODI"),
    Verificacao("DIAG-SQL-002/003", "Consistência de INSERT (colunas × valores × DDL)", "sql", v_insert, "SQL de carga + DDL da tabela"),
    Verificacao("DIAG-SQL-004", "UPDATE/DELETE sem WHERE", "sql", v_dml_sem_where, "SQL/PL-SQL ou procedures ODI"),
    Verificacao("DIAG-SQL-005", "SELECT * em views", "sql", v_select_estrela_view, "DDL de views ou SQL de carga"),
    Verificacao("DIAG-SQL-006/007", "Conversões implícitas arriscadas", "sql", v_conversao_implicita, "SQL/PL-SQL (+ DDL para tipos)"),
    Verificacao("DIAG-SQL-008", "NOT IN com subconsulta", "sql", v_not_in, "SQL/PL-SQL"),
    Verificacao("DIAG-PLSQL-001/002", "Tratamento de exceções", "oracle", v_excecoes, "PL/SQL ou procedures ODI"),
    Verificacao("DIAG-PLSQL-003", "COMMIT dentro de LOOP", "oracle", v_commit_loop, "PL/SQL"),
    Verificacao("DIAG-PLSQL-004", "SQL dinâmico por concatenação", "oracle", v_sql_dinamico, "PL/SQL"),
    Verificacao("DIAG-MOD-001", "Tabelas com chave primária", "modelagem", v_pk, "DDL (SQL) ou consulta Oracle"),
    Verificacao("DIAG-MOD-002..006", "Integridade de constraints e índices", "modelagem", v_integridade, "DDL (SQL) ou consulta Oracle"),
    Verificacao("DIAG-MOD-007", "Definições duplicadas", "modelagem", v_duplicados, "SQL/DDL"),
    Verificacao("DIAG-REF-001", "Referências a objetos sem definição", "oracle", v_referencias, "SQL/PL-SQL ou XML ODI"),
    Verificacao("DIAG-ODI", "Estrutura ODI (packages, variáveis, procedures, datastores)", "odi", v_odi, "XML ODI"),
    Verificacao("DIAG-DOC-001", "Documentação × objetos", "documentacao", v_documentacao, "Documento + SQL/DDL ou XML ODI"),
    Verificacao("DIAG-DADOS", "Dados fornecidos e verificações de dados", "qualidade", v_dados, "Amostra CSV ou consulta Oracle (MCP)"),
]


def executar(d: DadosAnalise) -> tuple[list[dict], list[dict]]:
    """Executa todas as verificações. Retorna (achados, resumo_por_verificacao)."""
    todos, resumo = [], []
    for v in VERIFICACOES:
        try:
            achados, verificados = v.fn(d)
        except Exception as e:  # uma verificação com defeito não invalida as demais
            achados, verificados = [achado(v.codigo, f"Falha interna na verificação '{v.titulo}'", "nao_verificado", "info",
                                           evidencia=f"{type(e).__name__}: {e}")], 0
        problemas = [a for a in achados if a["classificacao"] != "conforme"]
        nao_verif = [a for a in problemas if a["classificacao"] == "nao_verificado"]
        comprovados = verificados - len(nao_verif)  # itens efetivamente verificados com evidência
        if comprovados > 0 and not [a for a in problemas if a["classificacao"] in ("erro_comprovado", "recomendacao")]:
            achados.append(achado(v.codigo, v.titulo, "conforme", "info", objeto="(projeto)",
                                  evidencia=f"{comprovados} item(ns) verificado(s) sem ocorrências comprovadas ou recomendações.",
                                  justificativa="Verificação técnica objetiva executada."))
        todos += achados
        if verificados:
            situacao = "aplicada" if comprovados > 0 else "nao_verificada"
        else:
            situacao = "aplicada" if achados else "nao_executada"
        resumo.append({"codigo": v.codigo, "titulo": v.titulo, "categoria": v.categoria, "itens_verificados": max(comprovados, 0),
                       "situacao": situacao, "ocorrencias": len(problemas), "requer": v.requer})
    return todos, resumo
