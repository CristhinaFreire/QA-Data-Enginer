"""API da importação assistida por pacote local (0.6.0).

Camada fina sobre ``app.importacao.servico`` (classificação, duplicidade, versionamento, confirmação atômica).
Nada aqui executa os agentes: a análise continua sendo disparada pelo fluxo existente (POST /projetos/{id}/analises).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import escopo_analise
from .. import fontes as fontes_mod
from ..config import get_settings
from ..importacao import servico
from ..importacao.pacote import Limites, PacoteErro
from ..models import Importacao
from .deps import e_administrador, get_db, usuario_atual

router = APIRouter(prefix="/importacoes", tags=["Importação assistida"])


def _erro(e: Exception) -> HTTPException:
    if isinstance(e, servico.ImportacaoErro):
        return HTTPException(e.status, str(e))
    if isinstance(e, PacoteErro):
        return HTTPException(e.status, str(e))
    raise e


def _dict(db: Session, s: Importacao, **kw) -> dict:
    """Sessão para a interface. Destino "análise avulsa": nunca aparece com nome de projeto."""
    d = servico.sessao_dict(s, **kw)
    d["avulso"] = bool(s.projeto_id) and s.projeto_id in escopo_analise.ids_avulsos(db)
    if d["avulso"]:
        d["nome_projeto"] = escopo_analise.ROTULO_AVULSA
    # MVP 1.1: fontes que a confirmação pode deixar vinculadas ao projeto (só na revisão; destino avulso não recebe fontes)
    d["fontes_propostas"] = (fontes_mod.propostas_da_importacao(db, s)
                             if s.estado == "em_revisao" and not d["avulso"] and kw.get("com_itens", True) else [])
    return d


def _destino(db: Session, modo: str, projeto_id: int | None, usuario: str) -> tuple[str, int | None]:
    """Destino escolhido pelo usuário. ``avulso`` = agrupamento de arquivos avulsos de quem importa (criado na primeira
    vez); para o serviço de importação é um destino existente, com o mesmo controle de versões e de duplicidade.
    O agrupamento de outra pessoa (ou qualquer agrupamento avulso) nunca é aceito como "projeto existente"."""
    if modo == "avulso":
        try:
            lote = escopo_analise.lote_do_usuario(db, usuario, criar=True)
        except escopo_analise.EscopoErro as e:
            raise servico.ImportacaoErro(str(e), e.status) from e
        db.commit()
        return "projeto_existente", lote.id
    if projeto_id and projeto_id in escopo_analise.ids_avulsos(db):
        raise servico.ImportacaoErro("O destino informado não é um projeto. Para arquivos sem projeto, escolha 'Análise avulsa'.", 422)
    return modo, projeto_id


@router.get("/situacao")
def situacao(db: Session = Depends(get_db)):
    """Disponibilidade (migração aplicada) e limites vigentes, para a interface."""
    ok, motivo = servico.disponivel(db)
    s = get_settings()
    return {"disponivel": ok, "motivo": motivo, "versao_esquema": servico.versao_esquema(db),
            "limites": {"pacote_mb": s.importacao_max_pacote_mb, "arquivo_mb": s.max_upload_mb, "itens": s.max_zip_itens,
                        "descompactado_mb": s.max_zip_descompactado_mb, "dias_expiracao": s.importacao_dias_expiracao}}


@router.get("")
def listar(request: Request, estado: str | None = None, projeto_id: int | None = None, limite: int = 50,
           db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    ok, motivo = servico.disponivel(db)
    if not ok:
        raise HTTPException(503, motivo)
    q = select(Importacao).order_by(Importacao.id.desc()).limit(max(1, min(limite, 200)))
    if estado:
        q = q.where(Importacao.estado == estado)
    if projeto_id:
        q = q.where(Importacao.projeto_id == projeto_id)
    avulsos, adm = escopo_analise.ids_avulsos(db), e_administrador(request)
    return [_dict(db, s, com_itens=False) for s in db.scalars(q)
            if s.projeto_id not in avulsos or adm or escopo_analise.pode_ver(db, s.projeto_id, usuario)]


async def _ler_limitado(up: UploadFile, restante: int) -> bytes:
    dados = await up.read(restante + 1)
    if len(dados) > restante:
        raise PacoteErro(f"Pacote excede o limite de {get_settings().importacao_max_pacote_mb} MB.", 413)
    return dados


@router.post("", status_code=201)
async def criar(modo: str = Form("novo_projeto"), projeto_id: int | None = Form(None), nome_projeto: str = Form(""),
                entidade: str = Form("QA Local"), responsavel: str = Form(""), descricao: str = Form(""),
                pacote: UploadFile | None = File(None), arquivos: list[UploadFile] | None = File(None),
                db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    """Recebe um ZIP (``pacote``) ou os arquivos de uma pasta (``arquivos``, com caminho relativo no nome) e gera a prévia."""
    try:
        ok, motivo = servico.disponivel(db)
        if not ok:
            raise servico.ImportacaoErro(motivo, 503)
        limites = Limites.da_configuracao()
        modo, projeto_id = _destino(db, modo, projeto_id, usuario)
        if pacote is not None and arquivos:
            raise servico.ImportacaoErro("Envie um ZIP ou uma pasta, não os dois.", 422)
        if pacote is not None and pacote.filename:
            conteudo = await _ler_limitado(pacote, limites.max_pacote_bytes)
            return _dict(db, servico.criar_sessao(
                db, nome_projeto=nome_projeto, conteudo=conteudo, pacote_nome=pacote.filename or "pacote.zip", modo=modo,
                projeto_id=projeto_id, entidade=entidade, responsavel=responsavel or usuario, descricao=descricao,
                usuario=usuario, limites=limites))
        if arquivos:
            if len(arquivos) > limites.max_itens:
                raise PacoteErro(f"Pasta com {len(arquivos)} arquivos excede o limite de {limites.max_itens}.", 413)
            lidos, restante = [], limites.max_pacote_bytes
            for up in arquivos:
                dados = await _ler_limitado(up, restante)
                restante -= len(dados)
                lidos.append((up.filename or "arquivo", dados))
            raiz = (lidos[0][0].replace("\\", "/").split("/", 1)[0] if "/" in lidos[0][0].replace("\\", "/") else "pasta")
            return _dict(db, servico.criar_sessao(
                db, nome_projeto=nome_projeto, arquivos=lidos, pacote_nome=raiz, modo=modo, projeto_id=projeto_id,
                entidade=entidade, responsavel=responsavel or usuario, descricao=descricao, usuario=usuario, limites=limites))
        raise servico.ImportacaoErro("Selecione um pacote ZIP ou uma pasta.", 422)
    except (servico.ImportacaoErro, PacoteErro) as e:
        raise _erro(e) from e


@router.get("/{sid}")
def obter(sid: int, db: Session = Depends(get_db)):
    try:
        servico._exigir_disponivel(db)
        return _dict(db, servico.obter(db, sid))
    except servico.ImportacaoErro as e:
        raise _erro(e) from e


class DecisaoIn(BaseModel):
    item_id: int
    decisao: str = Field(pattern="^(incluir|excluir|pendente)$")
    motivo: str = ""


class DecisoesIn(BaseModel):
    decisoes: list[DecisaoIn] = Field(min_length=1)


@router.put("/{sid}/decisoes")
def decidir(sid: int, dados: DecisoesIn, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    try:
        return _dict(db, servico.decidir(db, sid, [d.model_dump() for d in dados.decisoes], usuario))
    except servico.ImportacaoErro as e:
        raise _erro(e) from e


@router.post("/{sid}/aplicar-sugestoes")
def aplicar_sugestoes(sid: int, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    try:
        servico._exigir_disponivel(db)
        return _dict(db, servico.aplicar_sugestoes(db, sid, usuario))
    except servico.ImportacaoErro as e:
        raise _erro(e) from e


class ConfirmacaoIn(BaseModel):
    manter_fontes: bool = False      # a tela envia true por padrão ("Manter estas fontes vinculadas ao projeto")


@router.post("/{sid}/confirmar")
def confirmar(sid: int, dados: ConfirmacaoIn | None = None, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    """Cria o projeto (se novo) e os artefatos incluídos e, se pedido, vincula as fontes — tudo na mesma transação.
    NÃO executa a análise dos agentes. Repetir a confirmação de uma importação já confirmada (duplo clique, reenvio)
    devolve o MESMO resultado, sem criar nada de novo."""
    try:
        servico._exigir_disponivel(db)
        atual = servico.obter(db, sid)
        if atual.estado == "confirmada":
            return {**_dict(db, atual), "ja_confirmada": True}
        manter = bool(dados and dados.manter_fontes)

        def vincular_fontes(db_, sessao, projeto):
            if manter and not escopo_analise.e_avulso(db_, projeto.id):
                criadas = fontes_mod.registrar_da_importacao(db_, sessao, projeto, usuario)
                sessao.resumo = {**(sessao.resumo or {}), "fontes_vinculadas": criadas}
        try:
            s = servico.confirmar(db, sid, usuario, antes_do_commit=vincular_fontes)
        except servico.ImportacaoErro as e:
            if e.status == 409:                      # outra requisição da mesma confirmação venceu a corrida
                db.expire_all()
                atual = servico.obter(db, sid)
                if atual.estado == "confirmada":
                    return {**_dict(db, atual), "ja_confirmada": True}
            raise
        return {**_dict(db, s), "ja_confirmada": False}
    except fontes_mod.FonteErro as e:
        raise HTTPException(e.status, str(e)) from e
    except servico.ImportacaoErro as e:
        raise _erro(e) from e


@router.post("/{sid}/cancelar")
def cancelar(sid: int, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    try:
        servico._exigir_disponivel(db)
        return _dict(db, servico.cancelar(db, sid, usuario))
    except servico.ImportacaoErro as e:
        raise _erro(e) from e
