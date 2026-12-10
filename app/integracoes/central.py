"""Estado e teste de conexão dos quatro módulos (central de integrações). Nunca expõe credenciais."""
from __future__ import annotations

import time

from . import auditoria, configuracao
from .contratos import MODULOS, NOMES, IntegracaoErro
from .escopo import MODULOS_DISPONIVEIS, exigir_oracle


def _cfg(modulo: str):
    return {"jira": configuracao.jira, "sharepoint": configuracao.sharepoint, "ia": configuracao.ia,
            "oracle": configuracao.oracle}[modulo]()


def _ambiente(modulo: str, cfg) -> str:
    if cfg.modo == "simulado":
        return {"jira": "jira.simulado.invalid (sintético)", "sharepoint": "SharePoint simulado (sintético)",
                "ia": "provedor simulado local", "oracle": "dicionário simulado (DW_DEMO sintético)"}[modulo]
    if modulo == "sharepoint" and getattr(cfg, "copia_local", False):
        return f"cópia local sincronizada pelo OneDrive · {cfg.url_biblioteca or '—'}"
    return {"jira": f"https://{getattr(cfg, 'site', '')}", "sharepoint": ", ".join(getattr(cfg, "sites_permitidos", ())) or "—",
            "ia": f"{getattr(cfg, 'provedor', '')} · {getattr(cfg, 'modelo', '')}",
            "oracle": f"{getattr(cfg, 'transporte', '')} · {', '.join(getattr(cfg, 'ambientes', {}) or [])}"}[modulo]


def estado(modulo: str) -> dict:
    if modulo not in MODULOS:
        raise IntegracaoErro("Módulo desconhecido.", "entrada")
    if modulo not in MODULOS_DISPONIVEIS:
        exigir_oracle()
    cfg = _cfg(modulo)
    local = modulo == "sharepoint" and getattr(cfg, "copia_local", False)
    pend = cfg.pendencias() if (cfg.modo == "ativo" or local) else []
    ult = auditoria.ultima(modulo, "testar_conexao")
    if cfg.modo == "desabilitado":
        st, msg = "desabilitado", "Módulo desligado. Nenhuma chamada é feita."
    elif cfg.modo == "simulado":
        st, msg = "simulado", "Respostas controladas com dados sintéticos — não representa conexão real."
    elif pend:
        st, msg = "erro", "Configuração incompleta: " + ", ".join(pend)
    elif ult and ult.get("modo") == cfg.modo:
        st = "conectado" if ult["resultado"] == "ok" else "erro"
        msg = "Último teste de conexão bem-sucedido." if st == "conectado" else (ult.get("detalhes") or {}).get("erro", "Último teste falhou.")
    else:
        st, msg = "configurado", "Configuração completa; conexão ainda não testada."
    if local and st != "erro":
        from .sharepoint import local as sp_local
        msg = ("Último teste de leitura da cópia local bem-sucedido. " if st == "conectado" else "Configuração completa; leitura ainda não testada. ") \
            + f"Origem: {sp_local.ROTULO}. " + sp_local.aviso(cfg)
    extra = {}
    if modulo == "jira":                    # v0.8.0: escopo vigente (regra local; não chama o JIRA)
        from .jira import escopo
        extra["escopo"] = escopo.regra().publico()
    if local:
        extra["copia_local"] = True
    return {"modulo": modulo, "nome": NOMES[modulo], "modo": cfg.modo, "estado": st, "mensagem": msg, **extra,
            "ambiente": _ambiente(modulo, cfg), "pendencias": pend, "configuracao": cfg.publico(), "limites": cfg.limites(),
            "ultima_verificacao": {"em": ult["em"], "resultado": ult["resultado"], "modo": ult.get("modo"),
                                   "detalhes": ult.get("detalhes")} if ult else None}


def estados() -> list[dict]:
    saida = []
    for m in MODULOS_DISPONIVEIS:           # o Oracle está fora do escopo funcional (escopo.py)
        try:
            saida.append(estado(m))
        except Exception as e:  # um módulo com problema não derruba a central
            saida.append({"modulo": m, "nome": NOMES[m], "modo": "?", "estado": "erro", "mensagem": f"{type(e).__name__}: {e}"})
    return saida


def testar(modulo: str, usuario: str = "", ambiente: str | None = None) -> dict:
    if modulo not in MODULOS_DISPONIVEIS:
        exigir_oracle()
    cfg = _cfg(modulo)
    if cfg.modo == "desabilitado":
        raise IntegracaoErro(f"{NOMES[modulo]} está desabilitado; nada a testar.", "desabilitado")
    t0 = time.perf_counter()
    det: dict = {}
    resultado = "ok"
    try:
        if modulo == "jira":
            from .jira.cliente import ClienteJira
            cli = ClienteJira(cfg)
            try:
                det = cli.testar()
            finally:
                cli.fechar()
        elif modulo == "sharepoint":
            from .sharepoint.cliente import ClienteGraph
            cli = ClienteGraph(cfg)
            try:
                det = cli.testar()
            finally:
                cli.fechar()
        elif modulo == "ia":
            from .ia import provedor
            p = provedor.obter(cfg)
            ok, motivo = p.disponivel()
            if not ok:
                raise IntegracaoErro(motivo, "configuracao")
            # chamada mínima, SEM dados corporativos
            resp = p.completar("Responda apenas com o JSON {\"itens\": [], \"limitacoes\": []}.",
                               "<evidencias>[]</evidencias>", max_tokens=50)
            det = {"provedor": p.nome, "modelo": p.modelo, "resposta_recebida": bool(resp)}
        else:
            from .oracle.metadados import FonteOracle
            fonte = FonteOracle(cfg, usuario=usuario)
            try:
                alvos = [ambiente] if ambiente else fonte.ambientes()
                det = {"ambientes": {}}
                for amb in alvos:
                    try:
                        det["ambientes"][amb] = {"ok": True, **fonte.testar(amb)}
                    except IntegracaoErro as e:
                        det["ambientes"][amb] = {"ok": False, "codigo": e.codigo, "erro": str(e)}
                oks = [v["ok"] for v in det["ambientes"].values()]
                resultado = "ok" if all(oks) else ("parcial" if any(oks) else "erro")
                if resultado == "erro":
                    det["erro"] = "Nenhum ambiente respondeu."
            finally:
                fonte.fechar()
    except IntegracaoErro as e:
        auditoria.registrar(modulo, "testar_conexao", resultado="erro", modo=cfg.modo, usuario=usuario, alvo=ambiente or "",
                            duracao_ms=int((time.perf_counter() - t0) * 1000), detalhes={"codigo": e.codigo, "erro": str(e)})
        return {**estado(modulo), "teste": {"ok": False, "codigo": e.codigo, "mensagem": str(e)}}
    auditoria.registrar(modulo, "testar_conexao", resultado=resultado, modo=cfg.modo, usuario=usuario, alvo=ambiente or "",
                        duracao_ms=int((time.perf_counter() - t0) * 1000), detalhes=det)
    return {**estado(modulo), "teste": {"ok": resultado == "ok", "resultado": resultado, "detalhes": det,
                                        "simulado": cfg.modo == "simulado",
                                        "copia_local": modulo == "sharepoint" and bool(getattr(cfg, "copia_local", False))}}
