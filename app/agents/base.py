"""Contrato comum dos agentes.

Cada agente é um módulo especializado e sem estado, acionado pelo orquestrador.
Recebe um `ContextoExecucao` compartilhado e devolve um `ResultadoAgente`.
O contrato é independente de transporte: no futuro, um agente pode ser executado
como processo/serviço separado (fila, MCP, subagente Claude) sem mudar o orquestrador.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from sqlalchemy.orm import Session

from ..config import Settings
from ..models import Analise, Projeto


@dataclass
class ContextoExecucao:
    db: Session
    settings: Settings
    projeto: Projeto
    analise: Analise | None = None
    modo: str = "diagnostico"
    # Simulação explícita (só no modo diagnóstico): exercita regras propostas inativas do padrão de
    # nomenclatura e revisões pendentes, rotuladas como simulação; nunca entra em nota nem gera nao_conforme.
    simular_propostas: bool = False
    # Escopo da execução: ids dos artefatos selecionados. None = projeto inteiro. Os agentes só recebem estes artefatos.
    escopo: frozenset[int] | None = None
    compartilhado: dict[str, Any] = field(default_factory=dict)  # resultados entre agentes


@dataclass
class ResultadoAgente:
    agente: str
    status: str = "ok"  # ok | aviso | erro | ignorado
    mensagens: list[str] = field(default_factory=list)
    dados: dict[str, Any] = field(default_factory=dict)
    duracao_ms: int = 0

    def log(self) -> dict:
        return {"agente": self.agente, "status": self.status, "mensagens": self.mensagens,
                "duracao_ms": self.duracao_ms}


class Agente(Protocol):
    nome: str
    descricao: str

    def executar(self, ctx: ContextoExecucao) -> ResultadoAgente: ...


def cronometrar(agente: Agente, ctx: ContextoExecucao) -> ResultadoAgente:
    ini = time.perf_counter()
    try:
        res = agente.executar(ctx)
    except Exception as e:  # um agente com falha não derruba a análise
        res = ResultadoAgente(agente.nome, "erro", [f"{type(e).__name__}: {e}"])
    res.duracao_ms = int((time.perf_counter() - ini) * 1000)
    return res
