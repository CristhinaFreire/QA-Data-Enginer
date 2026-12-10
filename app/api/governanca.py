"""Padrões e Regras — API.

Consulta (GET): usa uma conexão SQLite aberta em modo somente leitura, não a sessão de gravação. Parâmetros só filtram.

Gravação: CINCO rotas, todas sobre estruturas que a aplicação já tem (sem tabela nova, sem migração):
  POST /governanca/regras/{id}/validacao-tecnica            executa os casos de teste do validador e registra o resultado;
  POST /governanca/regras/{id}/revisoes/{rev}/avaliacao     aprova (aplica como nova versão aprovada) ou rejeita uma proposta;
  POST /governanca/regras/{id}/revisoes     regra que roda no diagnóstico: guarda a alteração como revisão proposta, sem
                                            mudar o critério em execução;
  POST /governanca/propostas                cadastra regra como proposta, desligada do diagnóstico, após conferir duplicidade;
  POST /governanca/regras/{id}/avaliacao    registra aprovação DECLARADA, rejeição ou devolução para ajustes no histórico da
                                            regra. Não muda status nem ativação. A regra passa a valer como conformidade
                                            no QA quando, além de aprovada, tiver validação técnica vigente
                                            (``governanca.elegibilidade``); não há etapa de publicação nem de ativação.

Modo, só por variável de ambiente ``GOVERNANCA_MODO`` (ver ``deps.modo_governanca``):
  ``consulta``  (padrão) nenhuma gravação: as três rotas POST respondem 403;
  ``cadastro``  libera cadastro e proposta de alteração; avaliação e validação técnica respondem 403;
  ``avaliacao`` funcionalidade completa: libera também a avaliação declarada e a validação técnica.
Identidade de quem avalia e de quem valida tecnicamente:
  controle de acesso DESLIGADO (baseline): nome digitado no corpo da requisição, tratado como declaração;
  controle de acesso LIGADO: a identidade autenticada pelo Windows (``seguranca``); o nome digitado é ignorado e só
  Gestor de Governança e Administrador gravam (``seguranca.politica``). O cabeçalho ``X-Usuario`` nunca é lido aqui.
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from sqlite3 import Connection

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..config import get_settings
from ..governanca import cadastro, consulta
from ..models import Descoberta, Regra
from .deps import (exigir_modo, get_db, identidade_para_registro, modo_governanca, obter_ou_404, pode_aprovar_regras,
                   pode_gravar_regras, usuario_atual, validacao_automatica_ligada)

async def _politica_de_aprovacao() -> None:
    """Informa à governança, a cada pedido, quem avalia e valida regras: na autorização individual (MVP 1.2) é quem recebeu a
    permissão; na política do MVP 1.1, Sênior e Gestor de Governança. Assíncrona de propósito: roda no contexto do pedido."""
    from ..seguranca import configuracao as _acesso_cfg
    consulta.definir_aprovadores(_acesso_cfg.ligado() and _acesso_cfg.autorizacao_individual())


router = APIRouter(prefix="/governanca", tags=["Padrões e Regras"], dependencies=[Depends(_politica_de_aprovacao)])
def modo_atual() -> str:
    return modo_governanca()


def cadastro_habilitado() -> bool:
    return modo_atual() in ("cadastro", "avaliacao")


def avaliacao_habilitada() -> bool:
    return modo_atual() == "avaliacao"


def leitura() -> Iterator[Connection]:
    try:
        conn = consulta.abrir_somente_leitura(get_settings().database_url)
    except consulta.ConsultaIndisponivel as e:
        raise HTTPException(503, str(e)) from e
    try:
        yield conn
    finally:
        conn.close()


# ------------------------------------------------------------------ consulta
@router.get("/estado")
def estado(request: Request):
    autenticado = identidade_para_registro(request) is not None
    pode, aprova = pode_gravar_regras(request), pode_aprovar_regras(request)
    return {"modo": modo_atual(), "somente_consulta": modo_atual() == "consulta" or not pode,
            "cadastro_habilitado": cadastro_habilitado() and pode,
            "avaliacao_habilitada": avaliacao_habilitada() and aprova, "identidade_verificada": autenticado,
            "perfil_permite_gravar": pode, "perfil_permite_aprovar": aprova,
            "aprovadores": ("Coordenador ou Sênior com a permissão individual de aprovação de regras (uma aprovação basta); o Administrador cadastra e "
                            "propõe, mas não aprova" if consulta.resp_aprovadores() == consulta.RESP_APROVADORES_INDIVIDUAL
                            else "Sênior e Gestores de Governança (uma aprovação basta); o Administrador cadastra e propõe, mas não aprova"),
            "tipo_de_aprovacao": "autenticada" if autenticado else "declarada", "integracao_qa": "ativa", "aviso_qa": consulta.AVISO_QA,
            "aviso_aprovacao": consulta.AVISO_APROVACAO_DECLARADA,
            "persistencia": "histórico de eventos da própria regra (sem tabela nova e sem migração)"}


@router.get("/painel")
def painel(request: Request, conn: Connection = Depends(leitura)):
    return consulta.painel(conn, avaliacao_habilitada() and pode_aprovar_regras(request))


@router.get("/catalogo")
def catalogo(conn: Connection = Depends(leitura), busca: str = Query("", max_length=120),
             situacao: str = "", tecnologia: str = "", categoria: str = "", severidade: str = "", origem: str = "",
             agente: str = "", tecnica: str = "", qa: str = "", diagnostico: str = "", correspondencia: str = "",
             estado: str = "", metodo: str = ""):
    filtros = {"metodo": metodo, "estado": estado, "situacao": situacao, "tecnologia": tecnologia, "categoria": categoria, "severidade": severidade, "origem": origem,
               "agente": agente, "tecnica": tecnica, "qa": qa, "diagnostico": diagnostico, "correspondencia": correspondencia}
    return consulta.catalogo(conn, filtros, busca)


@router.get("/catalogo/{regra_id}")
def detalhe(regra_id: int, request: Request, conn: Connection = Depends(leitura), usuario: str = Depends(usuario_atual)):
    pode = pode_gravar_regras(request)      # cadastrar e propor: Sênior, Gestor e Administrador
    aprova = pode_aprovar_regras(request)   # avaliar e validar: só Sênior e Gestor (o Administrador não vê essas ações)
    d = consulta.detalhe(conn, regra_id, avaliacao_habilitada() and aprova)
    if d is None:
        raise HTTPException(404, f"Regra {regra_id} não encontrada")
    d["edicao"]["habilitada"] = cadastro_habilitado() and pode
    d["validacao_tecnica"]["habilitada"] = avaliacao_habilitada() and aprova
    autenticado = identidade_para_registro(request) is not None
    eu = usuario.strip().lower() if autenticado else ""  # sem autenticação o nome é declarado na hora: o backend confere ao gravar
    for rv in d["revisoes_pendentes_detalhe"]:
        rv["pode_avaliar"] = avaliacao_habilitada() and aprova
        rv["pode_aprovar"] = rv["pode_avaliar"] and not rv["desatualizada"]
        rv["propria"] = bool(eu) and (rv.get("registrada_por") or "").strip().lower() == eu
    d["avaliacao"]["autoaprovacao"] = bool(eu) and (d.get("autor_do_conteudo") or "").strip().lower() == eu
    d["identidade_autenticada"] = autenticado
    d["perfil_permite_aprovar"] = aprova
    return d


@router.get("/divergencias")
def divergencias(conn: Connection = Depends(leitura), tipo: str = Query("", pattern="^(|conflito|parcial)$")):
    return consulta.divergencias(conn, tipo)


@router.get("/pendencias")
def pendencias(conn: Connection = Depends(leitura)):
    return consulta.pendencias(conn)


@router.get("/verificacoes-tecnicas")
def verificacoes_tecnicas(conn: Connection = Depends(leitura)):
    return consulta.verificacoes_tecnicas(conn)


@router.get("/correspondencias")
def correspondencias(conn: Connection = Depends(leitura), codigo: str = Query("", max_length=40), titulo: str = Query("", max_length=300),
                     verificacao: str = Query("", max_length=4000)):
    """Antes de cadastrar: regras do catálogo que podem ser a mesma coisa. Só consulta."""
    try:
        v = json.loads(verificacao) if verificacao else {}
    except json.JSONDecodeError as e:
        raise HTTPException(422, "Parâmetro 'verificacao' deve ser JSON.") from e
    if not isinstance(v, dict):
        raise HTTPException(422, "Parâmetro 'verificacao' deve ser um objeto JSON.")
    return consulta.correspondencias_no_banco(conn, {"codigo": codigo, "titulo": titulo, "verificacao": v})


@router.get("/descobertas/{did}/achados/{idx}/correspondencias")
def correspondencias_da_descoberta(did: int, idx: int, conn: Connection = Depends(leitura), db: Session = Depends(get_db),
                                   codigo: str = Query("", max_length=40), titulo: str = Query("", max_length=300)):
    d = obter_ou_404(db, Descoberta, did, "Descoberta")
    if idx < 0 or idx >= len(d.achados) or not d.achados[idx].get("sugestao_regra"):
        raise HTTPException(404, "Achado sem sugestão de regra")
    s = d.achados[idx]["sugestao_regra"]
    return consulta.correspondencias_no_banco(conn, {"codigo": codigo or s.get("codigo"), "titulo": titulo or s.get("titulo"),
                                                    "verificacao": s.get("verificacao") or {}})


# ------------------------------------------------------------------ gravação (estruturas existentes; ver docstring)
class PropostaIn(BaseModel):
    codigo: str | None = None
    titulo: str | None = None
    descricao: str | None = None
    categoria: str | None = None
    severidade: str | None = None
    justificativa: str | None = None
    evidencias: str | None = None
    exemplo_conforme: str | None = None
    exemplo_nao_conforme: str | None = None
    verificacao: dict | None = None
    ciente_correspondencias: bool = False
    descoberta_id: int | None = None
    descoberta_indice: int | None = None


class AvaliacaoIn(BaseModel):
    decisao: str = Field(description="aprovar | rejeitar | ajustes")
    declarado_por: str = Field("", max_length=120, description="Nome digitado por quem avalia, só com o controle de acesso "
                                                               "desligado. Com ele ligado é ignorado: vale a identidade autenticada.")
    observacao: str = Field("", max_length=4000)
    hash_conteudo: str = Field(description="Hash do conteúdo que foi lido na ficha; a avaliação vale só para ele.")
    confirmo_autoaprovacao: bool = Field(False, description="Obrigatório quando quem aprova é o autor da versão.")


def _falha(e: cadastro.CadastroErro):
    raise HTTPException(e.codigo_http, str(e)) from e  # a lista de correspondências vem pela rota GET /correspondencias


@router.post("/propostas", status_code=201, dependencies=[Depends(exigir_modo("cadastro", "avaliacao"))])
def cadastrar_proposta(dados: PropostaIn, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    """Cadastra no MESMO catálogo, sempre como proposta (situação pendente) e desligada do diagnóstico."""
    corpo = dados.model_dump(exclude_none=True, exclude={"ciente_correspondencias", "descoberta_id", "descoberta_indice"})
    desc = {"id": dados.descoberta_id, "indice": dados.descoberta_indice} if dados.descoberta_id is not None else None
    try:
        r = cadastro.cadastrar_proposta(db, corpo, usuario, dados.ciente_correspondencias, desc)
    except cadastro.CadastroErro as e:
        db.rollback()
        _falha(e)
    db.commit()
    return r


class AlteracaoIn(BaseModel):
    titulo: str | None = None
    descricao: str | None = None
    categoria: str | None = None
    severidade: str | None = None
    justificativa: str | None = None
    evidencias: str | None = None
    exemplo_conforme: str | None = None
    exemplo_nao_conforme: str | None = None
    verificacao: dict | None = None
    motivo: str = ""


@router.post("/regras/{regra_id}/revisoes", status_code=201, dependencies=[Depends(exigir_modo("cadastro", "avaliacao"))])
def propor_alteracao(regra_id: int, dados: AlteracaoIn, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    """Regra que roda no diagnóstico: a alteração é guardada como revisão proposta. O critério em execução não muda."""
    r = obter_ou_404(db, Regra, regra_id, "Regra")
    try:
        res = cadastro.propor_alteracao(db, r, dados.model_dump(exclude_none=True, exclude={"motivo"}), usuario, dados.motivo)
    except cadastro.CadastroErro as e:
        db.rollback()
        _falha(e)
    db.commit()
    return res


class TesteCriterioIn(BaseModel):
    codigo: str = ""
    categoria: str = ""
    verificacao: dict
    exemplo_conforme: str = ""
    exemplo_nao_conforme: str = ""
    amostra: str = Field("", max_length=200_000, description="SQL de amostra (opcional), só para ver o que o critério aponta.")


@router.post("/teste-criterio")
def testar_criterio(dados: TesteCriterioIn):
    """Teste OPCIONAL de um critério antes de cadastrar, propor ou aprovar: confere os parâmetros, roda os exemplos e mostra
    o que o critério aponta numa amostra. Só calcula, em memória: nada é gravado e a amostra não é guardada."""
    from ..governanca import validacao_tecnica
    try:
        return validacao_tecnica.testar_criterio(dados.model_dump(exclude={"amostra"}), dados.amostra)
    except Exception as e:  # amostra que o leitor de artefatos não entende
        raise HTTPException(422, f"Não foi possível testar o critério com esta amostra: {e}") from e


class ValidacaoIn(BaseModel):
    executado_por: str = Field("", max_length=120, description="Nome digitado, só com o controle de acesso desligado.")


class PropostaAvaliacaoIn(BaseModel):
    decisao: str = Field(description="aprovar | rejeitar")
    declarado_por: str = Field("", max_length=120)
    observacao: str = Field("", max_length=4000)
    confirmo_autoaprovacao: bool = Field(False, description="Obrigatório quando quem aprova é o autor da proposta.")
    hash_vigente: str = Field("", max_length=64, description="Hash do conteúdo vigente exibido na comparação (opcional).")


@router.post("/regras/{regra_id}/validacao-tecnica", status_code=201, dependencies=[Depends(exigir_modo("avaliacao"))])
def validar_tecnicamente(regra_id: int, dados: ValidacaoIn, request: Request, db: Session = Depends(get_db)):
    """Executa os casos positivos e negativos do validador sobre o conteúdo atual e registra o resultado no histórico."""
    r = obter_ou_404(db, Regra, regra_id, "Regra")
    try:
        res = cadastro.registrar_validacao_tecnica(db, r, dados.executado_por, identidade_para_registro(request))
    except cadastro.CadastroErro as e:
        db.rollback()
        _falha(e)
    db.commit()
    return res


@router.post("/regras/{regra_id}/revisoes/{revisao_id}/avaliacao", status_code=201, dependencies=[Depends(exigir_modo("avaliacao"))])
def avaliar_proposta(regra_id: int, revisao_id: str, dados: PropostaAvaliacaoIn, request: Request, db: Session = Depends(get_db)):
    """Aprova ou rejeita uma proposta de alteração. Aprovar gera nova versão, já com a aprovação dessa versão."""
    r = obter_ou_404(db, Regra, regra_id, "Regra")
    try:
        res = cadastro.avaliar_proposta(db, r, revisao_id, dados.decisao, dados.declarado_por, dados.observacao,
                                        identidade_para_registro(request), confirmo_autoaprovacao=dados.confirmo_autoaprovacao,
                                        hash_vigente=dados.hash_vigente, validar=validacao_automatica_ligada())
    except cadastro.CadastroErro as e:
        db.rollback()
        _falha(e)
    db.commit()
    return res


@router.post("/regras/{regra_id}/avaliacao", status_code=201)
def avaliar(regra_id: int, dados: AvaliacaoIn, request: Request, db: Session = Depends(get_db)):
    """Aprovação, rejeição ou devolução para ajustes da versão atual da regra."""
    if not avaliacao_habilitada():
        raise HTTPException(403, "Avaliação desabilitada neste ambiente: aguarda a decisão técnica sobre a guarda das avaliações "
                                 "no histórico da regra. Nada foi gravado.")
    r = obter_ou_404(db, Regra, regra_id, "Regra")
    try:
        res = cadastro.registrar_avaliacao(db, r, dados.decisao, dados.declarado_por, dados.observacao, dados.hash_conteudo,
                                           identidade_para_registro(request), confirmo_autoaprovacao=dados.confirmo_autoaprovacao,
                                           validar=validacao_automatica_ligada())
    except cadastro.CadastroErro as e:
        db.rollback()
        _falha(e)
    db.commit()
    return {**res, "integracao_qa": "ativa", "aviso": consulta.AVISO_QA}
