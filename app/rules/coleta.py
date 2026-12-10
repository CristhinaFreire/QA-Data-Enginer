"""Coletor de resultados individuais do motor de regras (MVP 1.1 — Qualidade e Conformidade, autorizado em 30/11/2026).

O motor (``engine.avaliar``) já sabia QUANTOS objetos avaliou; para a Matriz de Conformidade é preciso saber QUAIS.
Durante uma execução, o orquestrador liga o coletor; cada chamada do motor registra aqui o critério avaliado e o
resultado (objetos avaliados, violações, itens por estado) — ou o erro, quando o validador falha. Fora de uma execução
o coletor está desligado e nada é guardado. Os agentes não mudam e o resultado da avaliação não é alterado: o coletor
só observa. Mesmo mecanismo da declaração de escopo (``nomenclatura.DECLARACAO_DA_EXECUCAO``).
"""
from __future__ import annotations

from contextvars import ContextVar

COLETOR: ContextVar[list | None] = ContextVar("qa_coletor_de_resultados", default=None)


def registrar(verificacao: dict | None, resultado, erro: str = "") -> None:
    destino = COLETOR.get()
    if destino is not None:
        destino.append({"verificacao": verificacao, "resultado": resultado, "erro": erro})


def ligar() -> tuple[list, object]:
    """(lista onde os resultados serão registrados, marcador para ``desligar``)."""
    destino: list = []
    return destino, COLETOR.set(destino)


def desligar(marcador) -> None:
    COLETOR.reset(marcador)
