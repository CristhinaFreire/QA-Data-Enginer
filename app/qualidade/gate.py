"""Quality Gate: classificação CONSULTIVA de uma avaliação pela política vigente. Funções puras.

Ordem (vale a primeira condição atendida; os índices são comparados SEM arredondamento):
  1. não apto ............. existe não conformidade BLOQUEANTE comprovada;
  2. inconclusivo ......... ICT não calculável, ICV abaixo do mínimo, ou verificação bloqueante sem conclusão suficiente;
  3. não apto ............. ICT abaixo do mínimo (com cobertura suficiente);
  4. apto com ressalvas ... ICT abaixo do desejável, ICV abaixo do desejável, não conformidade não bloqueante ou limitação relevante;
  5. apto ................. limites desejáveis atendidos, sem não conformidade comprovada, bloqueante pendente ou limitação relevante.

Criticidade e bloqueio são conceitos distintos: uma regra crítica não é bloqueante por ser crítica. O bloqueio é o que a
política aprovada define — lista de regras, severidades (se a política quiser), gatilhos e diagnósticos.
O resultado não autoriza implantação nem altera situação no origem externa.
"""
from __future__ import annotations

from . import AVISO_CONSULTIVO


def marcar_bloqueio(unidades: list[dict], complementares: list[dict], erros: list[dict], politica: dict | None) -> None:
    """Preenche ``bloqueante`` de cada item conforme a política (sem política, nada é bloqueante)."""
    b = (politica or {}).get("bloqueio") or {}
    regras, sevs = {str(x).upper() for x in b.get("regras") or []}, set(b.get("severidades") or [])
    gat, diag = {str(x).upper() for x in b.get("gatilhos") or []}, [str(x).upper() for x in b.get("diagnosticos") or []]
    for u in unidades:
        u["bloqueante"] = str(u.get("regra_codigo", "")).upper() in regras or (u.get("severidade") in sevs)
    for c in complementares:
        c["bloqueante"] = str(c.get("gatilho", "")).upper() in gat
    for e in erros:
        e["bloqueante"] = any(str(e.get("codigo", "")).upper().startswith(d) for d in diag)


def _f(v: float | None) -> str:
    return "não calculável" if v is None else f"{v:.1f}".replace(".", ",") + "%"


def classificar(*, indicadores: dict, unidades: list[dict], complementares: list[dict], erros: list[dict], limitacoes: list[dict],
                politica: dict | None) -> dict:
    """``erros``: erros técnicos comprovados do diagnóstico que não estão cobertos por regra nem por verificação complementar.
    ``complementares``: só as que contam por si (as cobertas por uma unidade não conforme já foram descontadas)."""
    ict, icv = indicadores["ict"], indicadores["icv"]
    nc = [u for u in unidades if u["estado"] == "nao_conforme"]
    conf = [c for c in complementares if c["veredito"] == "confirmada" and not c.get("coberta_por_unidade")]
    inconc = [c for c in complementares if c["veredito"] == "inconclusiva"]
    bloq = ([{"tipo": "regra", "codigo": u["regra_codigo"], "objeto": u["objeto"], "artefato": u["artefato_nome"], "chave": u["chave"]} for u in nc if u["bloqueante"]]
            + [{"tipo": "verificacao_complementar", "codigo": c["gatilho"], "objeto": c["alvo"].get("objeto"), "artefato": c["alvo"].get("artefato_nome"),
                "chave": c["id"]} for c in conf if c["bloqueante"]]
            + [{"tipo": "erro_comprovado", "codigo": e["codigo"], "objeto": e.get("objeto"), "artefato": e.get("artefato_nome"),
                "chave": str(e.get("achado_id") or "")} for e in erros if e.get("bloqueante")])
    pend = ([f"regra bloqueante {u['regra_codigo']} em {u['objeto']}: {u['estado'].replace('_', ' ')}" for u in unidades
             if u["bloqueante"] and u["estado"] in ("nao_avaliado", "parcialmente_avaliado", "erro_execucao")]
            + [f"verificação bloqueante {c['gatilho']} em {c['alvo'].get('objeto')}: inconclusiva" for c in inconc if c["bloqueante"]])
    relevantes = [x for x in limitacoes if x.get("relevante")]
    n_nc = len(nc) + len(conf) + len(erros)
    base = {"bloqueantes": bloq, "consultivo": AVISO_CONSULTIVO, "pendencias_bloqueantes": pend,
            "nao_conformidades_comprovadas": {"regras": len(nc), "verificacoes_complementares": len(conf), "erros_tecnicos": len(erros), "total": n_nc}}
    if not politica:
        return {**base, "resultado": "sem_gate", "etapa": 0, "ressalvas": [], "justificativas": [
            "Não há política do Quality Gate aprovada: os indicadores são apresentados com os pesos iniciais, sem classificação."]}
    lim_ict, lim_icv = politica["ict"], politica["icv"]

    if bloq:
        return {**base, "resultado": "nao_apto", "etapa": 1, "ressalvas": [],
                "justificativas": [f"Há {len(bloq)} não conformidade(s) bloqueante(s) comprovada(s): "
                                   + "; ".join(f"{b['codigo']} em {b['objeto'] or b['artefato'] or '(projeto)'}" for b in bloq[:5])
                                   + ("…" if len(bloq) > 5 else "") + "."]}
    motivos = []
    if ict is None:
        motivos.append("O ICT não é calculável: nenhuma unidade elegível foi efetivamente verificada.")
    if icv is None:
        motivos.append("O ICV não é calculável: não há unidade de avaliação aplicável.")
    elif icv < lim_icv["minimo"]:
        motivos.append(f"A cobertura (ICV {_f(icv)}) está abaixo do mínimo de {_f(float(lim_icv['minimo']))}.")
    if pend:
        motivos.append("Há verificação bloqueante sem conclusão suficiente: " + "; ".join(pend[:5]) + ("…" if len(pend) > 5 else "") + ".")
    if motivos:
        return {**base, "resultado": "inconclusivo", "etapa": 2, "justificativas": motivos, "ressalvas": []}
    if ict < lim_ict["minimo"]:
        return {**base, "resultado": "nao_apto", "etapa": 3, "ressalvas": [],
                "justificativas": [f"O ICT ({_f(ict)}) está abaixo do mínimo de {_f(float(lim_ict['minimo']))}, com cobertura suficiente (ICV {_f(icv)})."]}
    ressalvas = []
    if ict < lim_ict["desejavel"]:
        ressalvas.append(f"ICT {_f(ict)} abaixo do desejável ({_f(float(lim_ict['desejavel']))}).")
    if icv < lim_icv["desejavel"]:
        ressalvas.append(f"ICV {_f(icv)} abaixo do desejável ({_f(float(lim_icv['desejavel']))}).")
    if n_nc:
        ressalvas.append(f"{n_nc} não conformidade(s) comprovada(s) não bloqueante(s).")
    if relevantes:
        ressalvas.append(f"{len(relevantes)} limitação(ões) relevante(s): " + "; ".join(x["descricao"] for x in relevantes[:3])
                         + ("…" if len(relevantes) > 3 else ""))
    if ressalvas:
        return {**base, "resultado": "apto_com_ressalvas", "etapa": 4, "justificativas": ressalvas, "ressalvas": ressalvas}
    return {**base, "resultado": "apto", "etapa": 5, "ressalvas": [],
            "justificativas": [f"ICT {_f(ict)} e ICV {_f(icv)} atendem aos limites desejáveis, sem não conformidade comprovada, "
                               "verificação bloqueante pendente ou limitação relevante."]}
