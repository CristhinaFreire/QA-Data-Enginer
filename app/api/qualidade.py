"""API de Qualidade e Conformidade Técnica (MVP 1.1): avaliações, política do Quality Gate, revisão humana e entregáveis.

Autorização em ``seguranca/politica.py``: consultar e exportar prévias — quem vê o projeto; reaplicar a política — Analista;
propor política — Sênior, Gestor de Governança e Administrador; aprovar política, registrar revisão e emitir parecer —
só quem tem a capacidade de aprovação (Sênior e Gestor de Governança). O Administrador não aprova nem emite.
O resultado é consultivo: nenhuma rota altera projeto, análise, achados ou qualquer sistema externo.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..models import Analise, Projeto
from ..qualidade import AVISO_CONSULTIVO, ROTULO_ESTADO, ROTULO_RESULTADO, ROTULO_SEVERIDADE, ROTULO_VEREDITO, disponivel, motivo_indisponivel, politica, servico
from ..qualidade.complementares import GATILHOS
from .deps import (descrever_download, get_db, identidade_para_registro, obter_ou_404, pode_decidir_qualidade, pode_gravar_regras, projeto_visivel_ou_404,
                   usuario_atual)

router = APIRouter(tags=["Qualidade e Conformidade"])
PDF, XLSX = "application/pdf", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
SO_APROVADORES = "Só Sênior e Gestor de Governança aprovam a política, registram revisão e emitem parecer."
SO_DECISORES = ("Só quem recebeu a permissão individual de decisão de qualidade aprova a política, registra revisão e emite parecer. "
                "A permissão é concedida pelo Administrador a Coordenador ou Sênior.")


def _so_decisores() -> str:
    from ..seguranca import configuracao
    return SO_DECISORES if configuracao.autorizacao_individual() else SO_APROVADORES


def _http(e: Exception) -> HTTPException:
    if isinstance(e, (servico.QualidadeErro, politica.PoliticaErro)):
        return HTTPException(e.status, str(e))
    raise e


def _perfil(request: Request) -> str:
    ident = identidade_para_registro(request)
    if not ident:
        return ""
    from ..seguranca.perfis import rotulo
    return rotulo(ident.get("perfil") or "")


def _avaliacao_visivel(db: Session, aid: int, request: Request, usuario: str):
    try:
        av = servico.obter(db, aid)
    except servico.QualidadeErro as e:
        raise _http(e) from e
    projeto_visivel_ou_404(db, av.projeto_id, request, usuario)
    return av


def _descrever(request: Request, db: Session, av, documento: str, **extra) -> None:
    """Identifica a exportação para a auditoria de downloads (sem conteúdo)."""
    descrever_download(request, db, av.projeto_id, avaliacao_id=av.id, analise_id=av.analise_id, documento=documento,
                       origem_do_arquivo="gerado pela aplicação", **extra)


def _arquivo(dados: bytes, nome: str, tipo: str) -> Response:
    return Response(content=dados, media_type=tipo, headers={"Content-Disposition": f'attachment; filename="{nome}"', "Cache-Control": "no-store"})


# ------------------------------------------------------------------ consulta
@router.get("/qualidade/estado")
def estado(request: Request, db: Session = Depends(get_db)):
    """O que a tela precisa saber: disponibilidade, rótulos e o que o perfil pode fazer (o servidor decide de novo em cada rota)."""
    return {"disponivel": disponivel(db), "motivo": motivo_indisponivel(db), "aviso": AVISO_CONSULTIVO,
            "pode_propor_politica": pode_gravar_regras(request), "pode_aprovar": pode_decidir_qualidade(request),
            "rotulos": {"estado": ROTULO_ESTADO, "resultado": ROTULO_RESULTADO, "severidade": ROTULO_SEVERIDADE, "veredito": ROTULO_VEREDITO},
            "posicoes": servico.POSICOES, "conclusoes": servico.CONCLUSOES, "tipos_limitacao": politica.TIPOS_LIMITACAO,
            "gatilhos": {k: {"titulo": v["titulo"], "severidade": v["severidade"], "versao": v["versao"]} for k, v in GATILHOS.items()},
            "parametros_iniciais": politica.PADRAO}


@router.get("/projetos/{pid}/qualidade")
def do_projeto(pid: int, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    obter_ou_404(db, Projeto, pid, "Projeto")
    projeto_visivel_ou_404(db, pid, request, usuario)
    return servico.do_projeto(db, pid)


@router.get("/qualidade/avaliacoes/{aid}")
def avaliacao(aid: int, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    _avaliacao_visivel(db, aid, request, usuario)
    return servico.detalhe(db, aid)


@router.get("/qualidade/avaliacoes/{aid}/comparacao")
def comparacao(aid: int, request: Request, com: int = Query(ge=1), db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    _avaliacao_visivel(db, aid, request, usuario)
    _avaliacao_visivel(db, com, request, usuario)
    try:
        return servico.comparar(db, aid, com)
    except servico.QualidadeErro as e:
        raise _http(e) from e


@router.get("/analises/{analise_id}/qualidade")
def da_analise(analise_id: int, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    """Qualidade e Conformidade da execução consultada (visão geral do QA): a avaliação mais recente DESSA análise."""
    an = obter_ou_404(db, Analise, analise_id, "Análise")
    projeto_visivel_ou_404(db, an.projeto_id, request, usuario)
    return {**servico.da_analise(db, an), "pode_aprovar": pode_decidir_qualidade(request)}


# ------------------------------------------------------------------ reaplicar a política vigente (não reexecuta nada)
@router.post("/analises/{analise_id}/qualidade", status_code=201)
def reaplicar(analise_id: int, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    an = obter_ou_404(db, Analise, analise_id, "Análise")
    projeto_visivel_ou_404(db, an.projeto_id, request, usuario)
    try:
        return servico.resumo_dict(servico.reaplicar(db, analise_id, usuario))
    except servico.QualidadeErro as e:
        raise _http(e) from e


# ------------------------------------------------------------------ exportação (PRÉVIA: não é emissão)
@router.get("/qualidade/avaliacoes/{aid}/parecer.pdf")
def previa_pdf(aid: int, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    _descrever(request, db, _avaliacao_visivel(db, aid, request, usuario), "prévia do Parecer (não emitido)")
    try:
        dados, nome = servico.exportar(db, aid, "pdf")
    except servico.QualidadeErro as e:
        raise _http(e) from e
    return _arquivo(dados, nome, PDF)


@router.get("/qualidade/avaliacoes/{aid}/matriz.xlsx")
def previa_xlsx(aid: int, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    _descrever(request, db, _avaliacao_visivel(db, aid, request, usuario), "prévia da Matriz (não emitida)")
    try:
        dados, nome = servico.exportar(db, aid, "xlsx")
    except servico.QualidadeErro as e:
        raise _http(e) from e
    return _arquivo(dados, nome, XLSX)


# ------------------------------------------------------------------ revisão humana e emissão formal
class RevisaoIn(BaseModel):
    alvo_tipo: str = Field("avaliacao", max_length=15)
    alvo_chave: str = Field("", max_length=80)
    posicao: str = Field(max_length=15)
    justificativa: str = Field(max_length=4000)


@router.post("/qualidade/avaliacoes/{aid}/revisoes", status_code=201)
def revisar(aid: int, dados: RevisaoIn, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    _avaliacao_visivel(db, aid, request, usuario)
    if not pode_decidir_qualidade(request):
        raise HTTPException(403, _so_decisores())
    try:
        return servico.registrar_revisao(db, aid, alvo_tipo=dados.alvo_tipo, alvo_chave=dados.alvo_chave, posicao=dados.posicao,
                                         justificativa=dados.justificativa, usuario=usuario, perfil=_perfil(request))
    except servico.QualidadeErro as e:
        raise _http(e) from e


class EmissaoIn(BaseModel):
    conclusao: str = Field(max_length=25)
    consideracoes: str = Field("", max_length=4000)


@router.post("/qualidade/avaliacoes/{aid}/pareceres", status_code=201)
def emitir(aid: int, dados: EmissaoIn, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    _avaliacao_visivel(db, aid, request, usuario)
    if not pode_decidir_qualidade(request):
        raise HTTPException(403, _so_decisores())
    try:
        return servico.emitir(db, aid, conclusao=dados.conclusao, consideracoes=dados.consideracoes, usuario=usuario, perfil=_perfil(request))
    except servico.QualidadeErro as e:
        raise _http(e) from e


@router.get("/qualidade/pareceres/{pid}/arquivo.{formato}")
def arquivo_do_parecer(pid: int, formato: str, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    if formato not in ("pdf", "xlsx"):
        raise HTTPException(404, "Formato não disponível.")
    try:
        dados, nome, p = servico.arquivo_do_parecer(db, pid, formato)
    except servico.QualidadeErro as e:
        raise _http(e) from e
    _descrever(request, db, _avaliacao_visivel(db, p.avaliacao_id, request, usuario), nome, parecer_id=p.id)
    return _arquivo(dados, nome, PDF if formato == "pdf" else XLSX)


# ------------------------------------------------------------------ política do Quality Gate
@router.get("/qualidade/politicas")
def politicas(db: Session = Depends(get_db)):
    if not disponivel(db):
        raise HTTPException(503, motivo_indisponivel(db))
    v = politica.vigente(db)
    return {"politicas": politica.listar(db), "vigente": politica.dic(v) if v else None, "parametros_iniciais": politica.PADRAO}


class PoliticaIn(BaseModel):
    parametros: dict
    justificativa: str = Field(max_length=2000)


@router.post("/qualidade/politicas", status_code=201)
def propor_politica(dados: PoliticaIn, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    if not disponivel(db):
        raise HTTPException(503, motivo_indisponivel(db))
    if not pode_gravar_regras(request):
        raise HTTPException(403, "Só Sênior, Gestor de Governança e Administrador cadastram propostas de política.")
    try:
        p = politica.propor(db, dados.parametros, dados.justificativa, usuario)
        db.commit()
        return politica.dic(p)
    except politica.PoliticaErro as e:
        db.rollback()
        raise _http(e) from e


class DecisaoIn(BaseModel):
    decisao: str = Field(max_length=10)
    observacao: str = Field("", max_length=2000)


@router.post("/qualidade/politicas/{pid}/decisao")
def decidir_politica(pid: int, dados: DecisaoIn, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    if not disponivel(db):
        raise HTTPException(503, motivo_indisponivel(db))
    if not pode_decidir_qualidade(request):
        raise HTTPException(403, _so_decisores())
    try:
        p = politica.decidir(db, pid, dados.decisao, usuario, dados.observacao)
        db.commit()
        return politica.dic(p)
    except politica.PoliticaErro as e:
        db.rollback()
        raise _http(e) from e
