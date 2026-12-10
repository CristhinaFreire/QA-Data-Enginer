"""Controles de segurança do acesso Oracle (camada da aplicação — complementa as permissões do banco)."""
from __future__ import annotations

import json
import re

from ...integrations.oracle_mcp import OperacaoNaoPermitida, validar_somente_leitura
from ..contratos import IntegracaoErro
from .consultas import MODELOS, Consulta

IDENTIFICADOR = re.compile(r"^[A-Z][A-Z0-9_$#]{0,127}$")


def identificador(valor: str, rotulo: str = "identificador") -> str:
    v = (valor or "").strip().strip('"').upper()
    if not IDENTIFICADOR.match(v):
        raise IntegracaoErro(f"{rotulo.capitalize()} Oracle inválido: {valor!r}.", "entrada")
    return v


def preparar(nome_consulta: str, binds: dict, esquemas_permitidos: tuple[str, ...]) -> tuple[Consulta, dict]:
    """Valida modelo, esquema e identificadores. Nenhum SQL fora de ``MODELOS`` é aceito."""
    c = MODELOS.get(nome_consulta)
    if not c:
        raise IntegracaoErro(f"Consulta não permitida: {nome_consulta}.", "bloqueado")
    try:
        validar_somente_leitura(c.sql, restringir_dicionario=True)
    except OperacaoNaoPermitida as e:
        raise IntegracaoErro(str(e), "bloqueado") from e
    if set(binds) != set(c.binds):
        raise IntegracaoErro("Parâmetros da consulta não conferem com o modelo.", "entrada")
    limpos = {k: identificador(v, k) for k, v in binds.items()}
    if "dono" in limpos and limpos["dono"] not in esquemas_permitidos:
        raise IntegracaoErro(f"Esquema {limpos['dono']} fora dos esquemas permitidos para este ambiente.", "bloqueado")
    return c, limpos


def limitar(linhas: list[dict], max_linhas: int, max_bytes: int) -> tuple[list[dict], bool]:
    truncado = len(linhas) > max_linhas
    linhas = linhas[:max_linhas]
    tamanho = len(json.dumps(linhas, default=str))
    while linhas and tamanho > max_bytes:
        linhas, truncado = linhas[: max(1, len(linhas) // 2)] if len(linhas) > 1 else [], True
        tamanho = len(json.dumps(linhas, default=str))
    return linhas, truncado


def sql_com_literais(c: Consulta, binds: dict) -> str:
    """Para transportes sem variáveis de ligação (MCP): só identificadores JÁ validados viram literais."""
    sql = c.sql
    for k, v in binds.items():
        if not IDENTIFICADOR.match(v):
            raise IntegracaoErro("Identificador inválido.", "entrada")
        sql = sql.replace(f":{k}", "'" + v.replace("'", "''") + "'")
    validar_somente_leitura(sql, restringir_dicionario=True)
    return sql
