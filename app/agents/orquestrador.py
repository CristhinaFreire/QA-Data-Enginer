"""Orquestrador central: executa os agentes em sequência e persiste a execução.

 Pipeline: Ingestão → Contexto → DW → ETL → QA → Documentador → Revisor.
Execução síncrona e sequencial nesta etapa. O contrato `Agente` permite, no futuro,
 paralelizar DW/ETL ou delegar a workers/filas sem alterar as rotas.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from .. import escopo_analise
from ..config import get_settings
from ..models import MODOS_QA, Analise, Projeto, agora
from ..rules import coleta, nomenclatura
from .base import ContextoExecucao, cronometrar
from .especialistas import (AgenteContexto, AgenteDocumentador, AgenteODI, AgenteOracle, AgenteQA,
                            AgenteRevisor)
from .ingestao import AgenteIngestao

class ProjetoSemArtefatos(ValueError):
    pass


PIPELINE = [AgenteIngestao(), AgenteContexto(), AgenteOracle(), AgenteODI(), AgenteQA(), AgenteDocumentador(), AgenteRevisor()]
DEPENDENCIAS_CRITICAS = {"oracle": ["odi", "qa", "documentador", "revisor"]}


def _nao_utilizadas(db: Session, an: Analise) -> dict | None:
    """Regras do catálogo que não entraram nesta execução, com o motivo (só informativo; falha aqui nunca afeta a análise)."""
    try:
        from .. import regras_nao_utilizadas
        return regras_nao_utilizadas.nao_utilizadas(db, an.regras_utilizadas or [])
    except Exception:
        return None


def descrever_agentes() -> list[dict]:
    return [{"nome": a.nome, "descricao": a.descricao} for a in PIPELINE]


def executar_analise(db: Session, projeto: Projeto, modo: str = "diagnostico", usuario: str = "",
                     simular_propostas: bool = False, artefato_ids: list[int] | None = None,
                     declaracao_escopo: dict | None = None, nome: str = "", descricao: str = "") -> Analise:
    """``artefato_ids``: escopo da execução (só esses arquivos chegam aos agentes). ``None`` = projeto inteiro.
    Em qualquer caso, os arquivos efetivamente analisados ficam registrados (``escopo_analise.registrar``).
    ``declaracao_escopo``: o que quem executa declara sobre os objetos (novos ou já existentes); vale só nesta execução e
    fica registrado no resumo. Os agentes não mudam: a declaração chega a eles pelo leitor de declarações já existente.
    ``nome`` / ``descricao``: identificação dada por quem executa (obrigatória na análise avulsa, conferida na rota). Fica
    gravada com a execução (``resumo["identificacao"]``) e dá o título do documento gerado; nunca cria nem altera projeto."""
    if modo not in MODOS_QA:
        raise ValueError(f"Modo inválido: {modo}")
    if not projeto.artefatos:
        raise ProjetoSemArtefatos("Projeto sem artefatos: envie ao menos um arquivo (documento, SQL/DDL, XML de ETL, planilha ou ZIP) antes de analisar.")
    escopo = escopo_analise.resolver(db, projeto, artefato_ids)  # EscopoErro se a seleção for inválida; nada é gravado
    declarado = escopo_analise.declaracao_da_execucao(db, projeto, escopo, declaracao_escopo, usuario)  # idem
    an = Analise(projeto_id=projeto.id, modo=modo, status="executando", solicitado_por=usuario)
    db.add(an)
    projeto.status = "em_analise"
    db.flush()
    ctx = ContextoExecucao(db=db, settings=get_settings(), projeto=projeto, analise=an, modo=modo,
                           simular_propostas=bool(simular_propostas) and modo == "diagnostico", escopo=escopo)
    nome, descricao = " ".join((nome or "").split())[:120], (descricao or "").strip()[:1000]
    if nome:
        ctx.compartilhado["nome_da_analise"] = nome     # título do documento desta execução (docgen)
    log, bloqueados = [], set()
    ficha = nomenclatura.DECLARACAO_DA_EXECUCAO.set(declarado[0] if declarado else None)
    coletados, marcador = coleta.ligar()                # resultados individuais do motor de regras (só observa)
    try:
        for agente in PIPELINE:
            if agente.nome in bloqueados:
                log.append({"agente": agente.nome, "status": "ignorado", "mensagens": ["Dependência anterior falhou."], "duracao_ms": 0})
                continue
            res = cronometrar(agente, ctx)
            log.append(res.log())
            if res.status == "erro":
                bloqueados.update(DEPENDENCIAS_CRITICAS.get(agente.nome, []))
            db.flush()
    finally:
        nomenclatura.DECLARACAO_DA_EXECUCAO.reset(ficha)
        coleta.desligar(marcador)
    an.log_agentes = log
    analisados = ctx.compartilhado.get("artefatos", [])
    registrados = escopo_analise.registrar(db, an, analisados)
    qa = ctx.compartilhado.get("qa", {})
    cat = ctx.compartilhado.get("catalogo")
    an.resumo = {
        "contagem": qa.get("contagem", {}),
        "verificacoes": qa.get("verificacoes", []),
        "artefatos": len(ctx.compartilhado.get("artefatos", [])),
        "objetos_oracle": len(cat.todos_oracle()) if cat else 0,
        "objetos_odi": len(cat.todos_odi()) if cat else 0,
        "linhagem": ctx.compartilhado.get("linhagem", []),
        "requisitos": ctx.compartilhado.get("requisitos", []),
        "regras_aprovadas": qa.get("regras_aprovadas", 0),
        "base_nota": qa.get("base_nota") if an.nota_conformidade is not None else None,
        "contagem_por_origem": qa.get("contagem_por_origem", {}),
        "tem_tecnico": qa.get("tem_tecnico", False),
        "artefatos_tecnicos": qa.get("artefatos_tecnicos", {}),
        "documental": ctx.compartilhado.get("documental") or None,
        "ia": ctx.compartilhado.get("ia") or {},
        "verificacoes_dependentes": qa.get("verificacoes_dependentes", []),
        "docx": ctx.compartilhado.get("docx"),
        "simulacao_propostas": qa.get("simulacao"),
        "escopo": {"tipo": "projeto_inteiro" if escopo is None else "selecao", "artefatos": len(analisados),
                   "registrado": bool(registrados), "declaracao": declarado[1] if declarado else None},
        "regras_nao_utilizadas": _nao_utilizadas(db, an),
        "identificacao": {"nome": nome, "descricao": descricao} if nome else None,
    }
    falhou = any(l["status"] == "erro" for l in log)
    an.status = "concluida_com_falhas" if falhou else "concluida"
    an.finalizado_em = agora()
    cont = qa.get("contagem", {})
    projeto.status = "com_pendencias" if (cont.get("erro_comprovado") or cont.get("nao_conforme") or falhou) else "analisado"
    db.commit()
    _avaliar_qualidade(db, an, ctx, coletados, usuario)
    return an


def _avaliar_qualidade(db: Session, an: Analise, ctx: ContextoExecucao, coletados: list, usuario: str) -> None:
    """Camada de Qualidade e Conformidade, DEPOIS do pipeline e com a análise já gravada. Não é um agente e não altera
    achados, nota nem documentação. Se falhar, a análise continua válida: a falha fica registrada como avaliação com
    resultado "falha" (visível na aba Qualidade e Conformidade); se nem isso for possível, nada mais é feito."""
    try:
        from ..qualidade import servico
        servico.avaliar_apos_analise(db, an, ctx, coletados, usuario)
    except Exception as e:                               # nunca derruba a análise
        db.rollback()
        try:
            from ..qualidade import servico
            servico.registrar_falha(db, an, e, usuario)
        except Exception:
            db.rollback()
