"""Fonte de metadados Oracle via MCP — SOMENTE LEITURA.

Nesta etapa a integração está desabilitada (MCP_ORACLE_HABILITADO=false) e nenhuma
conexão é aberta. O que já existe:
  * a interface `FonteMetadadosOracle`, que o Agente Oracle usará para completar o
    catálogo com o dicionário de dados (ALL_TABLES, ALL_TAB_COLUMNS, ALL_CONSTRAINTS…);
  * o guarda `validar_somente_leitura`, que bloqueia qualquer comando que não seja
    consulta e restringe as consultas a visões de dicionário permitidas.
A implementação real (cliente MCP para DBPROD/DBGER) depende de autorização explícita.
"""
from __future__ import annotations

import re
from typing import Protocol

from ..analysis.sql_lexer import limpar

VISOES_PERMITIDAS = {
    "ALL_TABLES", "ALL_TAB_COLUMNS", "ALL_CONSTRAINTS", "ALL_CONS_COLUMNS", "ALL_INDEXES", "ALL_IND_COLUMNS",
    "ALL_VIEWS", "ALL_OBJECTS", "ALL_DEPENDENCIES", "ALL_TAB_COMMENTS", "ALL_COL_COMMENTS", "ALL_SOURCE",
    "ALL_SEQUENCES", "ALL_SYNONYMS", "ALL_TAB_PARTITIONS", "ALL_PART_TABLES", "ALL_MVIEWS",
}
PROIBIDAS = re.compile(r"\b(INSERT|UPDATE|DELETE|MERGE|CREATE|ALTER|DROP|TRUNCATE|GRANT|REVOKE|EXECUTE|EXEC|CALL|BEGIN|DECLARE|"
                       r"COMMIT|ROLLBACK|LOCK|RENAME|FLASHBACK|PURGE|DBMS_\w+|UTL_\w+)\b", re.IGNORECASE)


class OperacaoNaoPermitida(PermissionError):
    pass


def validar_somente_leitura(sql: str, restringir_dicionario: bool = True) -> str:
    limpo = limpar(sql).limpo.strip().rstrip(";").strip()
    if not re.match(r"^(SELECT|WITH)\b", limpo, re.IGNORECASE):
        raise OperacaoNaoPermitida("Somente consultas SELECT/WITH são permitidas.")
    if ";" in limpo:
        raise OperacaoNaoPermitida("Múltiplos comandos não são permitidos.")
    if PROIBIDAS.search(limpo) or re.search(r"\bFOR\s+UPDATE\b", limpo, re.IGNORECASE):
        raise OperacaoNaoPermitida("Comando contém palavra-chave de escrita/execução não permitida.")
    if restringir_dicionario:
        refs = {m.upper() for m in re.findall(r"\b(?:FROM|JOIN)\s+(?:SYS\.)?(\w+)", limpo, re.IGNORECASE)}
        fora = refs - VISOES_PERMITIDAS
        if fora:
            raise OperacaoNaoPermitida(f"Consulta fora das visões de dicionário permitidas: {', '.join(sorted(fora))}")
    return sql


class FonteMetadadosOracle(Protocol):
    def disponivel(self) -> tuple[bool, str]: ...

    def colunas_tabela(self, ambiente: str, esquema: str, tabela: str) -> list[dict]: ...


class FonteDesabilitada:
    def disponivel(self) -> tuple[bool, str]:
        return False, "Integração MCP Oracle desabilitada nesta etapa (requer autorização)."

    def colunas_tabela(self, ambiente: str, esquema: str, tabela: str) -> list[dict]:
        raise OperacaoNaoPermitida("Integração MCP Oracle desabilitada.")


def obter_fonte() -> FonteMetadadosOracle:
    return FonteDesabilitada()
