"""Política do Quality Gate: parâmetros versionados e submetidos à governança.

Toda versão nasce PROPOSTA (o banco recusa outra coisa) e só vale depois de aprovada por quem tem capacidade de
aprovação (Sênior ou Gestor de Governança). No máximo uma versão aprovada: ao aprovar outra, a anterior passa a
"substituída" e continua guardada. O conteúdo de uma versão nunca muda; cada avaliação registra a versão e o hash
aplicados, e mudar a política não altera avaliações já gravadas.
"""
from __future__ import annotations

import hashlib
import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import QualidadePolitica, agora
from .indicadores import SEVERIDADES

TIPOS_LIMITACAO = {
    "erro_execucao": "unidade com erro de execução",
    "hipotese_inconclusiva": "verificação complementar inconclusiva",
    "falha_de_agente": "agente da execução com erro ou ignorado",
    "falha_de_gatilho": "gatilho de verificação complementar com falha interna",
    "escopo_parcial": "execução sobre uma seleção de arquivos (não o projeto inteiro)",
    "sem_artefato_tecnico": "escopo sem SQL/DDL nem XML do ETL",
    "ia_desligada": "critérios contextuais não avaliados (IA desligada)",
}
# Parâmetros iniciais propostos em 30/11/2026. Criticidade e bloqueio são distintos: nenhuma severidade bloqueia por si;
# o bloqueio é a lista de regras, gatilhos e diagnósticos que a política aprovada definir.
PADRAO = {
    "pesos": {"critica": 5, "alta": 3, "media": 2, "baixa": 1, "info": 0},
    "ict": {"minimo": 85, "desejavel": 95},
    "icv": {"minimo": 80, "desejavel": 90},
    "bloqueio": {"regras": [], "severidades": [], "gatilhos": ["G-CHAVE-001"], "diagnosticos": []},
    "limitacoes_relevantes": ["erro_execucao", "hipotese_inconclusiva", "falha_de_agente", "falha_de_gatilho"],
}


class PoliticaErro(ValueError):
    def __init__(self, mensagem: str, status: int = 422):
        super().__init__(mensagem)
        self.status = status


def hash_parametros(p: dict) -> str:
    return hashlib.sha256(json.dumps(p, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def _num(v, rotulo: str, lo: float = 0, hi: float = 100) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not (lo <= v <= hi):
        raise PoliticaErro(f"{rotulo}: informe um número entre {lo:g} e {hi:g}.")
    return v


def _lista(v, rotulo: str, validos: set | None = None) -> list[str]:
    if not isinstance(v, list) or any(not isinstance(x, str) or not x.strip() for x in v) or len(v) > 200:
        raise PoliticaErro(f"{rotulo}: informe uma lista de textos.")
    out = list(dict.fromkeys(x.strip() for x in v))
    if validos is not None and (ruins := [x for x in out if x not in validos]):
        raise PoliticaErro(f"{rotulo}: valor(es) não reconhecido(s): {', '.join(ruins)}.")
    return out


def validar(p: dict) -> dict:
    """Devolve os parâmetros normalizados; ``PoliticaErro`` com o motivo quando algo não é aceito."""
    if not isinstance(p, dict) or set(p) != set(PADRAO):
        raise PoliticaErro("Parâmetros da política: informe exatamente " + ", ".join(sorted(PADRAO)) + ".")
    pesos = p["pesos"]
    if not isinstance(pesos, dict) or set(pesos) != set(SEVERIDADES):
        raise PoliticaErro("Pesos: informe um peso para cada criticidade (critica, alta, media, baixa, info).")
    pesos = {s: _num(pesos[s], f"Peso de {s}", 0, 100) for s in SEVERIDADES}
    if not any(v > 0 for v in pesos.values()):
        raise PoliticaErro("Pesos: ao menos uma criticidade precisa ter peso maior que zero.")
    lim = {}
    for k, rot in (("ict", "ICT"), ("icv", "ICV")):
        x = p[k]
        if not isinstance(x, dict) or set(x) != {"minimo", "desejavel"}:
            raise PoliticaErro(f"{rot}: informe o mínimo e o desejável.")
        lim[k] = {"minimo": _num(x["minimo"], f"{rot} mínimo"), "desejavel": _num(x["desejavel"], f"{rot} desejável")}
        if lim[k]["minimo"] > lim[k]["desejavel"]:
            raise PoliticaErro(f"{rot}: o mínimo não pode ser maior que o desejável.")
    b = p["bloqueio"]
    if not isinstance(b, dict) or set(b) != {"regras", "severidades", "gatilhos", "diagnosticos"}:
        raise PoliticaErro("Bloqueio: informe regras, severidades, gatilhos e diagnosticos (listas, podem ser vazias).")
    from .complementares import GATILHOS
    bloqueio = {"regras": sorted(x.upper() for x in _lista(b["regras"], "Regras bloqueantes")),
                "severidades": _lista(b["severidades"], "Severidades bloqueantes", set(SEVERIDADES) - {"info"}),
                "gatilhos": sorted(_lista(b["gatilhos"], "Gatilhos bloqueantes", set(GATILHOS))),
                "diagnosticos": sorted(x.upper() for x in _lista(b["diagnosticos"], "Diagnósticos bloqueantes"))}
    return {"pesos": pesos, "ict": lim["ict"], "icv": lim["icv"], "bloqueio": bloqueio,
            "limitacoes_relevantes": _lista(p["limitacoes_relevantes"], "Limitações relevantes", set(TIPOS_LIMITACAO))}


def dic(p: QualidadePolitica) -> dict:
    return {"id": p.id, "versao": p.versao, "situacao": p.situacao, "parametros": p.parametros, "hash": p.hash_parametros,
            "justificativa": p.justificativa, "proposta_por": p.proposta_por, "proposta_em": p.proposta_em.isoformat(timespec="seconds"),
            "decidida_por": p.decidida_por, "decidida_em": p.decidida_em.isoformat(timespec="seconds") if p.decidida_em else None,
            "observacao_decisao": p.observacao_decisao}


def listar(db: Session) -> list[dict]:
    return [dic(p) for p in db.scalars(select(QualidadePolitica).order_by(QualidadePolitica.versao.desc()))]


def vigente(db: Session) -> QualidadePolitica | None:
    return db.scalar(select(QualidadePolitica).where(QualidadePolitica.situacao == "aprovada"))


def propor(db: Session, parametros: dict, justificativa: str, usuario: str) -> QualidadePolitica:
    if not (usuario or "").strip():
        raise PoliticaErro("Usuário não identificado: a proposta precisa de autoria.", 401)
    justificativa = (justificativa or "").strip()
    if len(justificativa) < 10:
        raise PoliticaErro("Descreva a justificativa da proposta (ao menos 10 caracteres).")
    p = validar(parametros)
    h = hash_parametros(p)
    atual = vigente(db)
    if atual is not None and atual.hash_parametros == h:
        raise PoliticaErro("Os parâmetros propostos são idênticos aos da política vigente.", 409)
    if db.scalar(select(QualidadePolitica).where(QualidadePolitica.situacao == "proposta", QualidadePolitica.hash_parametros == h)):
        raise PoliticaErro("Já existe uma proposta pendente com estes mesmos parâmetros.", 409)
    versao = (db.scalar(select(func.max(QualidadePolitica.versao))) or 0) + 1
    pol = QualidadePolitica(versao=versao, parametros=p, hash_parametros=h, situacao="proposta", justificativa=justificativa[:2000],
                            proposta_por=usuario.strip()[:120], proposta_em=agora())
    db.add(pol)
    db.flush()
    return pol


def decidir(db: Session, politica_id: int, decisao: str, usuario: str, observacao: str = "") -> QualidadePolitica:
    """``decisao``: aprovar | rejeitar. Só propostas são decididas. Aprovar torna a versão vigente e substitui a anterior."""
    if decisao not in ("aprovar", "rejeitar"):
        raise PoliticaErro("Decisão inválida: use aprovar ou rejeitar.")
    if not (usuario or "").strip():
        raise PoliticaErro("Usuário não identificado: a decisão precisa de autoria.", 401)
    pol = db.get(QualidadePolitica, politica_id)
    if pol is None:
        raise PoliticaErro("Política não encontrada.", 404)
    if pol.situacao != "proposta":
        raise PoliticaErro(f"Esta versão já foi decidida ({pol.situacao}).", 409)
    observacao = (observacao or "").strip()
    if decisao == "rejeitar" and len(observacao) < 5:
        raise PoliticaErro("Informe o motivo da rejeição (ao menos 5 caracteres).")
    if decisao == "aprovar":
        anterior = vigente(db)
        if anterior is not None:
            anterior.situacao = "substituida"
            db.flush()
    pol.situacao = "aprovada" if decisao == "aprovar" else "rejeitada"
    pol.decidida_por, pol.decidida_em, pol.observacao_decisao = usuario.strip()[:120], agora(), observacao[:2000] or None
    db.flush()
    return pol
