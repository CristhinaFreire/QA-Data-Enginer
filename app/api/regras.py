from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import CATEGORIAS_REGRA, SEVERIDADES, STATUS_REGRA, Regra, RegraVersao
from ..rules import service
from ..rules.engine import ALVOS_ODI, ALVOS_ORACLE, METODOS, PARAMETRO_HIBRIDO, TIPOS_VERIFICACAO
from ..rules.nomenclatura import ESCOPO_SCHEMAS
from .deps import (bloquear_caminho_antigo, caminhos_antigos_permitidos, get_db, iso, modo_governanca, obter_ou_404,
                   usuario_atual)

router = APIRouter(prefix="/regras", tags=["Gestão de Padrões Técnicos"])


class RegraIn(BaseModel):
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
    ativa: bool | None = None
    motivo: str | None = None
    versao_base: int | None = None   # versão que estava na tela de quem edita; se a regra já mudou, a edição é recusada


class StatusIn(BaseModel):
    status: str
    responsavel: str = ""
    motivo: str = ""


class DecisaoIn(BaseModel):
    decisao: str  # aceitar | rejeitar
    motivo: str = ""


class AtivacaoIn(BaseModel):
    ativa: bool
    motivo: str = ""


def regra_dict(r: Regra, db: Session | None = None) -> dict:
    extra = {}
    if db is not None:
        extra = {"revisoes_pendentes": sum(1 for x in service.revisoes(db, r) if x["estado"] == "pendente"),
                 "fontes": [v["fonte"] for v in service.vinculos(db, r)]}
    return {**extra, "id": r.id, "codigo": r.codigo, "titulo": r.titulo, "descricao": r.descricao, "categoria": r.categoria,
            "status": r.status, "oficial": r.status == "aprovada", "severidade": r.severidade,
            "justificativa": r.justificativa, "evidencias": r.evidencias, "exemplo_conforme": r.exemplo_conforme,
            "exemplo_nao_conforme": r.exemplo_nao_conforme, "verificacao": r.verificacao, "ativa": r.ativa,
            "versao": r.versao, "origem": r.origem, "criado_por": r.criado_por,
            "responsavel_aprovacao": r.responsavel_aprovacao, "aprovado_em": iso(r.aprovado_em),
            "criado_em": iso(r.criado_em), "atualizado_em": iso(r.atualizado_em),
            "transicoes_permitidas": sorted(service.TRANSICOES[r.status])}


def _erro(e: Exception):
    raise HTTPException(422, str(e))


@router.get("/meta")
def meta():
    return {"categorias": CATEGORIAS_REGRA, "status": STATUS_REGRA, "severidades": SEVERIDADES,
            "tipos_verificacao": TIPOS_VERIFICACAO, "alvos": {"dw": ALVOS_ORACLE, "etl": ALVOS_ODI},
            "metodos_verificacao": METODOS, "parametro_hibrido": PARAMETRO_HIBRIDO,
            "nomenclatura": {"schemas_do_padrao": list(ESCOPO_SCHEMAS)},
            "transicoes": {k: sorted(v) for k, v in service.TRANSICOES.items()}}


@router.get("")
def listar(status: str | None = None, categoria: str | None = None, ativa: bool | None = None, busca: str | None = None,
           db: Session = Depends(get_db)):
    q = select(Regra)
    if status:
        q = q.where(Regra.status == status)
    if categoria:
        q = q.where(Regra.categoria == categoria)
    if ativa is not None:
        q = q.where(Regra.ativa.is_(ativa))
    pend = service.pendentes_por_regra(db)
    regras = [{**regra_dict(r), "revisoes_pendentes": pend.get(r.id, 0)} for r in db.scalars(q.order_by(Regra.codigo))]
    if busca:
        b = busca.lower()
        regras = [r for r in regras if b in r["codigo"].lower() or b in r["titulo"].lower() or b in (r["descricao"] or "").lower()]
    return regras


@router.post("", status_code=201, dependencies=[Depends(bloquear_caminho_antigo(
    "cadastro direto, que cria a regra já ligada no diagnóstico e sem conferir duplicidade",
    "Use o Catálogo de Regras (POST /api/governanca/propostas)."))])
def criar(dados: RegraIn, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    try:
        r = service.criar_regra(db, dados.model_dump(exclude_none=True), usuario, origem="manual")
    except service.RegraErro as e:
        _erro(e)
    db.commit()
    return regra_dict(r)


@router.get("/exportar", response_class=PlainTextResponse)
def exportar(status: str | None = None, db: Session = Depends(get_db)):
    q = select(Regra).order_by(Regra.codigo)
    if status:
        q = q.where(Regra.status == status)
    return PlainTextResponse(service.exportar_yaml(list(db.scalars(q))), media_type="application/x-yaml",
                             headers={"Content-Disposition": "attachment; filename=regras_qa_local.yaml"})


@router.post("/importar", dependencies=[Depends(bloquear_caminho_antigo(
    "importação YAML, que cadastra em lote regras ligadas no diagnóstico e sem conferir duplicidade",
    "Cadastre pelo Catálogo de Regras."))])
async def importar(arquivo: UploadFile = File(...), db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    texto = (await arquivo.read(2_000_000)).decode("utf-8", errors="replace")
    try:
        res = service.importar_yaml(db, texto, usuario)
    except service.RegraErro as e:
        _erro(e)
    db.commit()
    return res


@router.get("/{rid}")
def obter(rid: int, db: Session = Depends(get_db)):
    return regra_dict(obter_ou_404(db, Regra, rid, "Regra"), db)


@router.put("/{rid}")
def editar(rid: int, dados: RegraIn, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    r = obter_ou_404(db, Regra, rid, "Regra")
    payload = dados.model_dump(exclude_none=True)
    versao_base = payload.pop("versao_base", None)
    if versao_base is not None and not service.travar_versao(db, r, versao_base):
        db.rollback()
        raise HTTPException(409, f"Edição desatualizada: você abriu a versão {versao_base} e a regra está na versão {r.versao}. "
                                 "Reabra a ficha, confira o conteúdo atual e refaça a alteração. Nada foi gravado.")
    if not caminhos_antigos_permitidos():
        if modo_governanca() == "consulta":
            raise HTTPException(403, "Padrões e Regras em modo consulta: a edição de regras está desabilitada neste ambiente. Nada foi gravado.")
        if "ativa" in payload:
            raise HTTPException(403, "Caminho antigo bloqueado: ligar ou desligar regra no diagnóstico pela edição. Nada foi gravado.")
        from ..governanca import cadastro
        if cadastro.em_uso(db, r) and any(getattr(r, k) != payload[k] for k in service.CAMPOS_CONTEUDO if k in payload):
            # regra em uso (roda no diagnóstico ou tem versão aprovada): o conteúdo não muda por edição; a alteração vira proposta
            raise HTTPException(409, "Esta regra está em uso: o conteúdo não pode ser alterado por edição direta. "
                                     "Registre a alteração como proposta (POST /api/governanca/regras/{id}/revisoes). Nada foi gravado.")
    try:
        service.editar_regra(db, r, payload, usuario, payload.get("motivo", ""))
        if "ativa" in payload:
            service.definir_ativacao(db, r, payload["ativa"], usuario, payload.get("motivo", ""))
    except service.RegraErro as e:
        _erro(e)
    db.commit()
    return regra_dict(r)


@router.post("/{rid}/status", dependencies=[Depends(bloquear_caminho_antigo(
    "mudança de status do fluxo anterior (aprovar torna a regra padrão oficial no QA; descontinuar a retira do QA)",
    "Avalie a regra na ficha do Catálogo de Regras (POST /api/governanca/regras/{id}/avaliacao)."))])
def alterar_status(rid: int, dados: StatusIn, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    r = obter_ou_404(db, Regra, rid, "Regra")
    try:
        service.mudar_status(db, r, dados.status, usuario, dados.responsavel, dados.motivo)
    except service.RegraErro as e:
        _erro(e)
    db.commit()
    return regra_dict(r)


@router.post("/{rid}/ativacao", dependencies=[Depends(bloquear_caminho_antigo(
    "ligar ou desligar regra no diagnóstico", "A ligação com o QA será feita pela integração do novo fluxo."))])
def alterar_ativacao(rid: int, dados: AtivacaoIn, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    r = obter_ou_404(db, Regra, rid, "Regra")
    service.definir_ativacao(db, r, dados.ativa, usuario, dados.motivo)
    db.commit()
    return regra_dict(r)


@router.get("/{rid}/revisoes")
def listar_revisoes(rid: int, db: Session = Depends(get_db)):
    r = obter_ou_404(db, Regra, rid, "Regra")
    return [{**x, "criado_em": iso(x["criado_em"]),
             "decisao": None if not x["decisao"] else {**x["decisao"], "em": iso(x["decisao"]["em"])}}
            for x in service.revisoes(db, r)]


@router.post("/{rid}/revisoes/{revisao_id}")
def decidir_revisao(rid: int, revisao_id: str, dados: DecisaoIn, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    r = obter_ou_404(db, Regra, rid, "Regra")
    if dados.decisao not in ("aceitar", "rejeitar"):
        raise HTTPException(422, "Decisão deve ser 'aceitar' ou 'rejeitar'.")
    if not caminhos_antigos_permitidos():
        raise HTTPException(403, "Caminho antigo bloqueado: decisão de revisão sem avaliação. Avalie a proposta na ficha da regra "
                                 "(POST /api/governanca/regras/{id}/revisoes/{rev}/avaliacao). Nada foi gravado.")
    try:
        service.decidir_revisao(db, r, revisao_id, dados.decisao == "aceitar", usuario, dados.motivo)
    except service.RegraErro as e:
        _erro(e)
    db.commit()
    return regra_dict(r, db)


@router.get("/{rid}/vinculos")
def listar_vinculos(rid: int, db: Session = Depends(get_db)):
    r = obter_ou_404(db, Regra, rid, "Regra")
    return [{**v, "criado_em": iso(v["criado_em"])} for v in service.vinculos(db, r)]


@router.get("/{rid}/versoes")
def versoes(rid: int, db: Session = Depends(get_db)):
    obter_ou_404(db, Regra, rid, "Regra")
    return [{"id": v.id, "versao": v.versao, "evento": v.evento, "alterado_por": v.alterado_por, "motivo": v.motivo,
             "criado_em": iso(v.criado_em), "snapshot": v.snapshot}
            for v in db.scalars(select(RegraVersao).where(RegraVersao.regra_id == rid).order_by(RegraVersao.id.desc()))]
