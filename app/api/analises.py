from __future__ import annotations

import re
from collections import Counter

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import escopo_analise
from ..agents.orquestrador import ProjetoSemArtefatos, descrever_agentes, executar_analise
from ..integracoes.compat import situacao_origens
from ..integracoes.contratos import IntegracaoErro
from ..integracoes.rastreabilidade import origens_external_origin, origens_local_dir
from ..models import MODOS_QA, Achado, Analise, Projeto
from ..storage import get_storage
from .deps import (descrever_download, e_administrador, get_db, iso, negar_download, obter_ou_404, projeto_visivel_ou_404,
                   usuario_atual)

router = APIRouter(tags=["Análises e QA"])


class AnaliseIn(BaseModel):
    modo: str = "diagnostico"
    simular_propostas: bool = False  # só no diagnóstico: simula propostas inativas do padrão de nomenclatura
    artefato_ids: list[int] | None = None  # escopo da execução; ausente = projeto inteiro (o escopo fica registrado)
    # Declaração de quem executa sobre os objetos (regras do Padrão de Nomenclatura valem só para objetos novos):
    # {"schema_padrao": "...", "arquivos": {id: "novo" | "existente"}, "objetos_novos": [...], "objetos_existentes": [...]}
    declaracao_escopo: dict | None = None
    # Identificação da execução, dada por quem executa. Obrigatória na análise avulsa (não há projeto que a identifique).
    nome: str | None = None
    descricao: str | None = None


SEM_NOME = "Análise avulsa (sem nome)"   # execuções avulsas anteriores à identificação: o registro não é alterado


def identificacao_ou_422(nome: str | None, descricao: str | None, avulsa: bool) -> tuple[str, str]:
    nome, descricao = " ".join((nome or "").split()), (descricao or "").strip()
    if avulsa and not nome:
        raise HTTPException(422, "Análise avulsa: informe o nome da análise (por exemplo, \"Validação das Views de Matrículas\"). Nada foi analisado.")
    if len(nome) > 120:
        raise HTTPException(422, "O nome da análise tem no máximo 120 caracteres. Nada foi analisado.")
    if len(descricao) > 1000:
        raise HTTPException(422, "A descrição da análise tem no máximo 1000 caracteres. Nada foi analisado.")
    return nome, descricao


def documento_word(a: Analise) -> dict:
    """Situação do documento Word da execução: disponível, ou POR QUE não está (nunca só "sem documento")."""
    info = (a.resumo or {}).get("docx")
    if info:
        caminho = get_storage().caminho_absoluto(info["caminho"])
        ok = caminho.is_file() and caminho.stat().st_size > 0
        return {"disponivel": ok, "titulo": info.get("titulo"), "tamanho_bytes": info.get("tamanho"),
                "motivo": "" if ok else "O arquivo Word desta execução não está mais no armazenamento. Execute uma nova análise para gerá-lo de novo."}
    doc = next((l for l in (a.log_agentes or []) if l.get("agente") == "documentador"), None)
    if doc is None:
        motivo = "O agente Documentador não foi executado nesta análise."
    elif doc.get("status") == "ignorado":
        motivo = "O agente Documentador não foi executado: uma etapa anterior da análise falhou."
    else:
        falha = next((m for m in doc.get("mensagens") or [] if m.startswith("Word não gerado")), "")
        erro = "; ".join(doc.get("mensagens") or []) if doc.get("status") == "erro" else ""
        motivo = (falha or (f"O agente Documentador falhou: {erro}" if erro else
                            "Execução anterior ao padrão QA Local: o documento Word não foi gerado na época. Execute uma nova análise para gerá-lo."))
    return {"disponivel": False, "titulo": None, "tamanho_bytes": None, "motivo": motivo + " A documentação em Markdown continua disponível."}


def analise_dict(a: Analise, projeto_nome: str = "", completo: bool = False, avulsa: bool = False) -> dict:
    esc = (a.resumo or {}).get("escopo") or {}
    ident = (a.resumo or {}).get("identificacao") or {}
    d = {"id": a.id, "projeto_id": a.projeto_id, "projeto": escopo_analise.ROTULO_AVULSA if avulsa else projeto_nome,
         "nome": ident.get("nome") or None, "descricao": ident.get("descricao") or "",
         # título para listas e cabeçalhos: o nome dado à análise; sem ele, o projeto ou a identificação compatível das avulsas antigas
         "titulo": ident.get("nome") or (SEM_NOME if avulsa else projeto_nome), "tipo": "avulsa" if avulsa else "projeto",
         "word": bool((a.resumo or {}).get("docx")),
         "avulsa": avulsa, "escopo_tipo": esc.get("tipo") or "projeto_inteiro",
         "artefatos_qtd": esc.get("artefatos", (a.resumo or {}).get("artefatos")),
         "modo": a.modo, "status": a.status,
         "solicitado_por": a.solicitado_por, "iniciado_em": iso(a.iniciado_em), "finalizado_em": iso(a.finalizado_em),
         "nota_conformidade": a.nota_conformidade, "motivo_sem_nota": a.motivo_sem_nota,
         "contagem": (a.resumo or {}).get("contagem", {}), "pendencias_qtd": len(a.pendencias or [])}
    if completo:
        d.update({"resumo": a.resumo, "regras_utilizadas": a.regras_utilizadas, "log_agentes": a.log_agentes,
                  "pendencias": a.pendencias})
    return d


@router.get("/agentes")
def agentes():
    return descrever_agentes()


@router.post("/projetos/{pid}/analises", status_code=201)
def nova_analise(pid: int, dados: AnaliseIn, request: Request, db: Session = Depends(get_db),
                 usuario: str = Depends(usuario_atual)):
    p = obter_ou_404(db, Projeto, pid, "Projeto")
    projeto_visivel_ou_404(db, pid, request, usuario)
    if dados.modo not in MODOS_QA:
        raise HTTPException(422, f"Modo inválido. Use: {', '.join(MODOS_QA)}")
    avulsa = escopo_analise.e_avulso(db, pid)
    if avulsa and dados.artefato_ids is None:
        raise HTTPException(422, "Análise avulsa: selecione os arquivos que serão analisados. Nada foi analisado.")
    nome, descricao = identificacao_ou_422(dados.nome, dados.descricao, avulsa)
    try:
        a = executar_analise(db, p, dados.modo, usuario, dados.simular_propostas, dados.artefato_ids, dados.declaracao_escopo, nome, descricao)
    except ProjetoSemArtefatos as e:
        raise HTTPException(422, str(e)) from e
    except escopo_analise.EscopoErro as e:
        raise HTTPException(e.status, str(e)) from e
    # análise sem IA: os critérios contextuais aprovados ficam registrados como NÃO AVALIADOS, com o motivo (nunca omitidos)
    from .. import regras_contextuais
    from ..integracoes.ia import contextual
    contextual.registrar(db, a, regras_contextuais.disponiveis(db), solicitada=False, usuario=usuario)
    return _completa(db, a, p.nome, avulsa)


def _completa(db: Session, a: Analise, projeto_nome: str, avulsa: bool) -> dict:
    d = analise_dict(a, projeto_nome, completo=True, avulsa=avulsa)
    # None = análise anterior ao registro de escopo (usou todos os artefatos que o projeto tinha na época)
    d["artefatos_analisados"] = escopo_analise.da_analise(db, a.id)
    d["documento_word"] = documento_word(a)
    return d


def _analise_visivel(db: Session, aid: int, request: Request, usuario: str) -> Analise:
    a = obter_ou_404(db, Analise, aid, "Análise")
    if not escopo_analise.pode_ver(db, a.projeto_id, usuario, e_administrador(request)):
        negar_download(request)
        raise HTTPException(404, f"Análise {aid} não encontrado(a)")
    return a


@router.get("/analises")
def listar(request: Request, projeto_id: int | None = None, limite: int = 100, db: Session = Depends(get_db),
           usuario: str = Depends(usuario_atual)):
    q = select(Analise, Projeto.nome).join(Projeto)
    if projeto_id:
        q = q.where(Analise.projeto_id == projeto_id)
    avulsos, adm = escopo_analise.ids_avulsos(db), e_administrador(request)
    return [analise_dict(a, nome, avulsa=a.projeto_id in avulsos)
            for a, nome in db.execute(q.order_by(Analise.id.desc()).limit(limite))
            if a.projeto_id not in avulsos or escopo_analise.pode_ver(db, a.projeto_id, usuario, adm)]


@router.get("/analises/{aid}")
def obter(aid: int, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    a = _analise_visivel(db, aid, request, usuario)
    return _completa(db, a, a.projeto.nome, escopo_analise.e_avulso(db, a.projeto_id))


@router.get("/analises/{aid}/achados")
def achados(aid: int, request: Request, response: Response, classificacao: str | None = None, origem: str | None = None,
            db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    _analise_visivel(db, aid, request, usuario)
    q = select(Achado).where(Achado.analise_id == aid)
    if classificacao:
        q = q.where(Achado.classificacao == classificacao)
    if origem:
        q = q.where(Achado.origem == origem)
    ordem = {"erro_comprovado": 0, "nao_conforme": 1, "recomendacao": 2, "nao_verificado": 3, "conforme": 4}
    sev = {"critica": 0, "alta": 1, "media": 2, "baixa": 3, "info": 4}
    itens = sorted(db.scalars(q), key=lambda x: (ordem.get(x.classificacao, 9), sev.get(x.severidade, 9), x.codigo))
    try:        # v0.8.0: rastreabilidade projeto EXTERNAL_ORIGIN → issue → artefato → achado (compat: esquema 0 ⇒ sem origem)
        sit = situacao_origens(db, "Os achados não foram carregados.")
        external_origin = origens_external_origin(db, [x.artefato_id for x in itens], "Os achados não foram carregados.") if sit["origem_rastreavel"] else {}
        spo = origens_local_dir(db, [x.artefato_id for x in itens], "Os achados não foram carregados.") \
            if sit["origem_rastreavel"] else {}
    except IntegracaoErro as e:
        raise HTTPException(e.status, str(e)) from e
    response.headers["X-Rastreabilidade-Origem"] = ("disponivel" if sit["origem_rastreavel"]
                                                     else f"indisponivel-esquema-{sit['esquema']}")
    return [{"id": x.id, "origem": x.origem, "codigo": x.codigo, "titulo": x.titulo, "classificacao": x.classificacao,
             "severidade": x.severidade, "regra_id": x.regra_id, "regra_versao": x.regra_versao, "regra_status": x.regra_status,
             "oficial": x.regra_status == "aprovada", "objeto": x.objeto, "artefato_id": x.artefato_id,
             "artefato": x.artefato_nome, "linha": x.linha, "evidencia": x.evidencia, "justificativa": x.justificativa,
             "recomendacao": x.recomendacao, "origem_external_origin": external_origin.get(x.artefato_id),
             "origem_local_dir": spo.get(x.artefato_id)} for x in itens]


@router.get("/analises/{aid}/documentacao", response_class=PlainTextResponse)
def documentacao(aid: int, request: Request, download: bool = False, db: Session = Depends(get_db),
                 usuario: str = Depends(usuario_atual)):
    a = _analise_visivel(db, aid, request, usuario)
    if download:
        descrever_download(request, db, a.projeto_id, documento=f"documentacao_projeto{a.projeto_id}_analise{a.id}.md", origem_do_arquivo="gerado pela aplicação")
    headers = {"Content-Disposition": f"attachment; filename=documentacao_projeto{a.projeto_id}_analise{a.id}.md"} if download else {}
    return PlainTextResponse(a.documentacao_md or "", media_type="text/markdown; charset=utf-8", headers=headers)


@router.get("/analises/{aid}/documentacao.docx")
def documentacao_docx(aid: int, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    """Documentação técnica em Word no padrão QA Local, gerada na execução da análise."""
    a = _analise_visivel(db, aid, request, usuario)
    descrever_download(request, db, a.projeto_id, documento=f"documentacao_analise{aid}.docx", origem_do_arquivo="gerado pela aplicação")
    situacao = documento_word(a)
    if not situacao["disponivel"]:
        raise HTTPException(404, "Documento Word indisponível para esta execução. " + situacao["motivo"])
    info = (a.resumo or {}).get("docx")
    caminho = get_storage().caminho_absoluto(info["caminho"])
    with caminho.open("rb") as arq:        # um .docx é um pacote ZIP: arquivo truncado ou corrompido não é entregue como se fosse válido
        if arq.read(4) != b"PK\x03\x04":
            raise HTTPException(404, "Documento Word indisponível para esta execução. O arquivo gravado está corrompido. Execute uma nova análise.")
    nome = re.sub(r"[^\w.-]+", "_", info.get("titulo") or f"documentacao_{aid}").strip("_")[:120]
    return FileResponse(caminho, filename=f"{nome}_analise{aid}.docx",
                        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


@router.get("/dashboard")
def dashboard(request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    from ..models import Artefato, ObjetoTecnico, Regra
    avulsos, adm = escopo_analise.ids_avulsos(db), e_administrador(request)
    projetos = [p for p in db.scalars(select(Projeto)) if p.id not in avulsos]  # agrupamento avulso não é projeto
    regras = Counter(s for (s,) in db.execute(select(Regra.status)))
    ativas_aprovadas = db.scalar(select(func.count()).select_from(Regra).where(Regra.status == "aprovada", Regra.ativa.is_(True)))
    from ..governanca import elegibilidade
    em_conformidade = len([x for x in elegibilidade.regras_em_conformidade(db)   # aprovadas e verificadas (Padrões e Regras);
                           if (x.verificacao or {}).get("tipo") != "analise_contextual"])  # critério contextual não gera conformidade
    ativas_aprovadas += em_conformidade
    achados = Counter(c for (c,) in db.execute(
        select(Achado.classificacao).join(Analise).where(Analise.id.in_(
            select(func.max(Analise.id)).group_by(Analise.projeto_id)))))
    tipos_art = Counter(t for (t,) in db.execute(select(Artefato.tipo_detectado)))
    ultimas = [analise_dict(a, nome, avulsa=a.projeto_id in avulsos) for a, nome in db.execute(
        select(Analise, Projeto.nome).join(Projeto).order_by(Analise.id.desc()).limit(40))
        if a.projeto_id not in avulsos or escopo_analise.pode_ver(db, a.projeto_id, usuario, adm)][:8]
    return {
        "projetos": len(projetos), "projetos_por_status": dict(Counter(p.status for p in projetos)),
        "artefatos": sum(tipos_art.values()), "artefatos_por_tipo": dict(tipos_art),
        "objetos": db.scalar(select(func.count()).select_from(ObjetoTecnico)),
        "analises": db.scalar(select(func.count()).select_from(Analise)),
        "regras_por_status": dict(regras), "regras_aprovadas_ativas": ativas_aprovadas, "regras_em_conformidade": em_conformidade,
        "achados_ultimas_analises": dict(achados), "ultimas_analises": ultimas,
        "modo_qa_disponivel": "conformidade" if ativas_aprovadas else "diagnostico",
    }
