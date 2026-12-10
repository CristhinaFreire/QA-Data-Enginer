"""Indicadores de Qualidade e Conformidade. Funções puras; os valores devolvidos NÃO são arredondados.

ICT — Índice de Conformidade Técnica: do que foi efetivamente verificado, quanto está conforme, ponderado pela
criticidade da regra.

    ICT = 100 × Σ peso(u) × [u conforme]  ÷  Σ peso(u) × [u conforme ou não conforme]

ICV — Índice de Cobertura das Verificações: das unidades aplicáveis, quantas foram efetivamente verificadas, SEM
ponderação por criticidade.

    ICV = 100 × Σ fração_verificada(u)  ÷  nº de unidades aplicáveis

    fração_verificada = 1 (conforme ou não conforme) · fração mensurada (parcialmente avaliado) · 0 (não avaliado, erro)

Regras comuns: unidades NÃO APLICÁVEIS ficam fora dos dois denominadores; regras INFORMATIVAS não entram em nenhum dos
dois (são apresentadas à parte); unidade parcialmente avaliada não entra no ICT (não há conclusão) e entra no ICV só
pela fração objetivamente mensurada. Sem unidade verificada com peso, o ICT é NÃO CALCULÁVEL (``None``) — nunca 0 nem 100.
"""
from __future__ import annotations

from collections import Counter

from . import ESTADOS

SEVERIDADES = ("critica", "alta", "media", "baixa", "info")


def fracao_verificada(u: dict) -> float:
    if u["estado"] in ("conforme", "nao_conforme"):
        return 1.0
    if u["estado"] == "parcialmente_avaliado" and isinstance(u.get("fracao"), (int, float)) and 0 < u["fracao"] < 1:
        return float(u["fracao"])
    return 0.0


def calcular(unidades: list[dict], pesos: dict) -> dict:
    """``unidades``: só as que compõem os indicadores (as informativas já ficam à parte no motor)."""
    oficiais = [u for u in unidades if not u.get("informativa")]
    peso = lambda u: float(pesos.get(u.get("severidade") or "media", 0))   # noqa: E731
    num = sum(peso(u) for u in oficiais if u["estado"] == "conforme")
    den = sum(peso(u) for u in oficiais if u["estado"] in ("conforme", "nao_conforme"))
    aplicaveis = [u for u in oficiais if u["estado"] != "nao_aplicavel"]
    verificadas = sum(fracao_verificada(u) for u in aplicaveis)
    por_estado = Counter(u["estado"] for u in oficiais)
    por_sev: dict[str, dict] = {}
    for u in oficiais:
        por_sev.setdefault(u.get("severidade") or "media", Counter())[u["estado"]] += 1
    return {
        "ict": (100.0 * num / den) if den > 0 else None,
        "icv": (100.0 * verificadas / len(aplicaveis)) if aplicaveis else None,
        "ict_base": {"peso_conforme": num, "peso_verificado": den,
                     "unidades_verificadas": sum(1 for u in oficiais if u["estado"] in ("conforme", "nao_conforme"))},
        "icv_base": {"verificadas": verificadas, "aplicaveis": len(aplicaveis)},
        "por_estado": {e: por_estado.get(e, 0) for e in ESTADOS},
        "por_severidade": {s: {e: por_sev.get(s, {}).get(e, 0) for e in ESTADOS} for s in SEVERIDADES if s in por_sev},
        "total_unidades": len(oficiais), "pesos": {s: pesos.get(s, 0) for s in SEVERIDADES},
    }
