"""Consultas FIXAS ao dicionário de dados (metadados), com variáveis de ligação.

Não existe SQL livre: a plataforma só executa estes modelos, e cada um passa por
``app.integrations.oracle_mcp.validar_somente_leitura`` (restrito às visões ALL_* permitidas) no carregamento
do módulo e antes de cada execução. Consultas a dados de negócio não existem nesta versão.
A proteção definitiva é a permissão do usuário Oracle (somente leitura do dicionário), não o filtro.
"""
from __future__ import annotations

from dataclasses import dataclass

from ...integrations.oracle_mcp import validar_somente_leitura


@dataclass(frozen=True)
class Consulta:
    nome: str
    sql: str
    binds: tuple[str, ...]


_MODELOS = [
    Consulta("contar_objetos", "SELECT COUNT(*) AS QTD FROM ALL_OBJECTS WHERE OWNER = :dono", ("dono",)),
    Consulta("objeto", "SELECT OWNER, OBJECT_NAME, OBJECT_TYPE, STATUS, LAST_DDL_TIME FROM ALL_OBJECTS "
                       "WHERE OWNER = :dono AND OBJECT_NAME = :nome AND OBJECT_TYPE <> 'PACKAGE BODY'", ("dono", "nome")),
    Consulta("nomes_esquema", "SELECT OBJECT_NAME, OBJECT_TYPE FROM ALL_OBJECTS WHERE OWNER = :dono AND OBJECT_TYPE IN "
                              "('TABLE', 'VIEW', 'MATERIALIZED VIEW', 'SYNONYM', 'PROCEDURE', 'FUNCTION', 'PACKAGE', 'SEQUENCE')",
             ("dono",)),
    Consulta("colunas", "SELECT COLUMN_NAME, DATA_TYPE, CHAR_LENGTH, DATA_PRECISION, DATA_SCALE, NULLABLE, COLUMN_ID "
                        "FROM ALL_TAB_COLUMNS WHERE OWNER = :dono AND TABLE_NAME = :nome ORDER BY COLUMN_ID", ("dono", "nome")),
    Consulta("restricoes", "SELECT c.CONSTRAINT_NAME, c.CONSTRAINT_TYPE, c.R_OWNER, c.R_CONSTRAINT_NAME, cc.COLUMN_NAME, cc.POSITION "
                           "FROM ALL_CONSTRAINTS c JOIN ALL_CONS_COLUMNS cc ON cc.OWNER = c.OWNER AND cc.CONSTRAINT_NAME = c.CONSTRAINT_NAME "
                           "WHERE c.OWNER = :dono AND c.TABLE_NAME = :nome AND c.CONSTRAINT_TYPE IN ('P', 'U', 'R') "
                           "ORDER BY c.CONSTRAINT_NAME, cc.POSITION", ("dono", "nome")),
    Consulta("dependencias", "SELECT REFERENCED_OWNER, REFERENCED_NAME, REFERENCED_TYPE FROM ALL_DEPENDENCIES "
                             "WHERE OWNER = :dono AND NAME = :nome AND REFERENCED_OWNER NOT IN ('SYS', 'PUBLIC')", ("dono", "nome")),
    Consulta("definicao_view", "SELECT TEXT_LENGTH, TEXT FROM ALL_VIEWS WHERE OWNER = :dono AND VIEW_NAME = :nome", ("dono", "nome")),
]

for _c in _MODELOS:                   # falha na importação se algum modelo deixar de ser somente leitura
    validar_somente_leitura(_c.sql, restringir_dicionario=True)

MODELOS = {c.nome: c for c in _MODELOS}
