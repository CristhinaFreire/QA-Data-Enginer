from __future__ import annotations

from collections import Counter

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import escopo_analise
from .. import fontes as fontes_mod
from ..agents.ingestao import LimiteExcedido, ingerir, reprocessar
from ..analysis import catalogo as cat_mod
from ..config import get_settings
from ..integracoes.compat import situacao_origens
from ..integracoes.contratos import IntegracaoErro
from ..models import ENTIDADES, Analise, Artefato, ArtefatoOrigem, Importacao, ObjetoTecnico, Projeto
from ..storage import get_storage
from .deps import descrever_download, get_db, iso, obter_ou_404, projeto_visivel_ou_404, usuario_atual

router = APIRouter(tags=["Projetos e artefatos"])


class ProjetoIn(BaseModel):
    nome: str = Field(min_length=3, max_length=200)
    descricao: str = ""
    entidade: str = "QA Local"
    responsavel: str = ""


def projeto_dict(db: Session, p: Projeto) -> dict:
    n_art = db.scalar(select(func.count()).select_from(Artefato).where(Artefato.projeto_id == p.id))
    n_obj = db.scalar(select(func.count()).select_from(ObjetoTecnico).where(ObjetoTecnico.projeto_id == p.id))
    ult = db.scalar(select(Analise).where(Analise.projeto_id == p.id).order_by(Analise.id.desc()).limit(1))
    return {"id": p.id, "nome": p.nome, "descricao": p.descricao, "entidade": p.entidade, "responsavel": p.responsavel,
            "status": p.status, "criado_em": iso(p.criado_em), "atualizado_em": iso(p.atualizado_em),
            "artefatos": n_art, "objetos": n_obj,
            "ultima_analise": {"id": ult.id, "modo": ult.modo, "status": ult.status, "iniciado_em": iso(ult.iniciado_em),
                               "contagem": (ult.resumo or {}).get("contagem", {})} if ult else None}


def vinculos(db: Session, ids: list[int]) -> dict[int, dict]:
    """v0.8.0 (aditivo): projeto origem externa e pasta diretório externo de cada projeto, derivados da última importação confirmada
    pelo fluxo "Conectar ao origem externa" (``importacoes.resumo``). Esquema sem rastreabilidade (0) ou inconsistente ⇒ vazio."""
    if not ids:
        return {}
    try:
        if not situacao_origens(db)["origem_rastreavel"]:
            return {}
    except IntegracaoErro:
        return {}
    out: dict[int, dict] = {}
    for s in db.scalars(select(Importacao).where(Importacao.projeto_id.in_(ids), Importacao.estado == "confirmada")
                        .order_by(Importacao.id.desc())):
        r = s.resumo or {}
        if s.projeto_id in out or not (r.get("projeto_origem") or s.ref_origem):
            continue
        v = r.get("vinculo") or {}
        out[s.projeto_id] = {"projeto_origem": r.get("projeto_origem") or {"chave": s.ref_origem}, "importacao_id": s.id,
                             "confirmado_em": iso(s.confirmado_em),
                             "pasta": (v.get("pasta") or {}).get("caminho"), "pasta_url": (v.get("pasta") or {}).get("web_url"),
                             "fonte_vinculo": v.get("fonte"), "fonte_vinculo_texto": v.get("fonte_texto"),
                             "fluxo": "projeto_origem" if r.get("projeto_origem") else "referencia"}
    return out


def artefato_dict(a: Artefato, completo: bool = False) -> dict:
    d = {"id": a.id, "projeto_id": a.projeto_id, "pai_id": a.pai_id, "nome": a.nome_original,
         "caminho_no_zip": a.caminho_no_zip, "sha256": a.sha256, "tamanho_bytes": a.tamanho_bytes, "extensao": a.extensao,
         "tipo": a.tipo_detectado, "confianca": a.confianca_deteccao, "status": a.status_extracao, "mensagem": a.mensagem,
         "subtipo": (a.metadados or {}).get("subtipo"), "duplicado_de": (a.metadados or {}).get("duplicado_de"),
         "finalidades": (a.metadados or {}).get("finalidades") or [], "criado_em": iso(a.criado_em)}
    d["arquivo_disponivel"] = arquivo_disponivel(a)
    if completo:
        d["metadados"] = a.metadados
        d["texto_extraido"] = (a.texto_extraido or "")[:20000]
        d["arquivo_indisponivel_motivo"] = "" if d["arquivo_disponivel"] else ORIGINAL_INDISPONIVEL
    return d


ORIGINAL_INDISPONIVEL = ("O arquivo original deste artefato não está mais no armazenamento. O registro, os objetos extraídos e as análises "
                         "continuam preservados, mas o arquivo não pode ser baixado nem reprocessado. Para isso, envie o arquivo novamente.")


def arquivo_disponivel(a: Artefato) -> bool:
    """O arquivo físico do artefato existe no armazenamento? (O registro no banco pode existir sem ele.)"""
    try:
        return bool(a.caminho_relativo) and get_storage().caminho_absoluto(a.caminho_relativo).is_file()
    except Exception:
        return False


@router.get("/projetos")
def listar_projetos(db: Session = Depends(get_db)):
    avulsos = escopo_analise.ids_avulsos(db)  # agrupamento de análise avulsa nunca aparece como projeto
    ps = [p for p in db.scalars(select(Projeto).order_by(Projeto.atualizado_em.desc())) if p.id not in avulsos]
    v = vinculos(db, [p.id for p in ps])
    f = fontes_mod.contagem(db, [p.id for p in ps])   # MVP 1.1: fontes vinculadas (0062); esquema anterior ⇒ vazio
    return [{**projeto_dict(db, p), "vinculo": v.get(p.id), "fontes": f.get(p.id, {"origem externa": 0, "diretório externo": 0})} for p in ps]


@router.post("/projetos", status_code=201)
def criar_projeto(dados: ProjetoIn, db: Session = Depends(get_db)):
    if dados.entidade not in ENTIDADES:
        raise HTTPException(422, f"Entidade inválida. Use: {', '.join(ENTIDADES)}")
    p = Projeto(**dados.model_dump())
    db.add(p)
    db.commit()
    return projeto_dict(db, p)


@router.get("/projetos/{pid}")
def obter_projeto(pid: int, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    p = obter_ou_404(db, Projeto, pid, "Projeto")
    projeto_visivel_ou_404(db, pid, request, usuario)
    avulso = escopo_analise.e_avulso(db, pid)
    return {**projeto_dict(db, p), "vinculo": vinculos(db, [p.id]).get(p.id), "avulso": avulso,
            "fontes": fontes_mod.contagem(db, [p.id]).get(p.id, {"origem externa": 0, "diretório externo": 0}),
            "fontes_disponivel": fontes_mod.disponivel(db),
            **({"nome": escopo_analise.ROTULO_AVULSA} if avulso else {})}


def _recusar_avulso(db: Session, pid: int, acao: str) -> None:
    if escopo_analise.e_avulso(db, pid):
        raise HTTPException(409, f"Este registro é o agrupamento de arquivos de análise avulsa, não um projeto: não pode ser {acao}. "
                                 "O histórico das análises avulsas é preservado. Nada foi alterado.")


# ----------------------------------------------------------------- análise avulsa (arquivos sem projeto)
def _avulso_dict(db: Session, p: Projeto | None) -> dict:
    if p is None:
        return {"disponivel": True, "id": None, "artefatos": 0, "analises": 0}
    return {"disponivel": True, "id": p.id,
            "artefatos": db.scalar(select(func.count()).select_from(Artefato).where(Artefato.projeto_id == p.id)),
            "analises": db.scalar(select(func.count()).select_from(Analise).where(Analise.projeto_id == p.id))}


@router.get("/avulsos")
def meus_avulsos(db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    """Agrupamento dos arquivos avulsos de quem pergunta (nunca o de outra pessoa). Não cria nada."""
    if not escopo_analise.disponivel(db):
        return {"disponivel": False, "motivo": escopo_analise.motivo_indisponivel(db), "id": None, "artefatos": 0, "analises": 0}
    return _avulso_dict(db, escopo_analise.lote_do_usuario(db, usuario))


@router.post("/avulsos", status_code=201)
def abrir_avulsos(db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    """Abre (na primeira vez, cria) o agrupamento de arquivos avulsos de quem pede. Escolha explícita do usuário."""
    try:
        p = escopo_analise.lote_do_usuario(db, usuario, criar=True)
    except escopo_analise.EscopoErro as e:
        raise HTTPException(e.status, str(e)) from e
    db.commit()
    return _avulso_dict(db, p)


@router.put("/projetos/{pid}")
def atualizar_projeto(pid: int, dados: ProjetoIn, db: Session = Depends(get_db)):
    p = obter_ou_404(db, Projeto, pid, "Projeto")
    _recusar_avulso(db, pid, "alterado")
    if dados.entidade not in ENTIDADES:
        raise HTTPException(422, "Entidade inválida")
    for k, v in dados.model_dump().items():
        setattr(p, k, v)
    db.commit()
    return projeto_dict(db, p)


@router.delete("/projetos/{pid}", status_code=204)
def excluir_projeto(pid: int, db: Session = Depends(get_db)):
    p = obter_ou_404(db, Projeto, pid, "Projeto")
    _recusar_avulso(db, pid, "excluído")
    st = get_storage()
    for a in p.artefatos:
        st.remover(a.caminho_relativo)
    for an in p.analises:
        info = (an.resumo or {}).get("docx")
        if info:
            st.remover(info["caminho"])
    db.delete(p)
    db.commit()


# ----------------------------------------------------------------- artefatos
CABECALHO_RASTREABILIDADE = "X-Rastreabilidade-Origem"


def _situacao_origens(db: Session, consequencia: str) -> dict:
    """Verificação ÚNICA do esquema (``integracoes.compat``); banco inconsistente ⇒ 503 com diagnóstico."""
    try:
        return situacao_origens(db, consequencia)
    except IntegracaoErro as e:
        raise HTTPException(e.status, str(e)) from e


def _origens(db: Session, ids: list[int], situacao: dict) -> dict[int, dict]:
    """Origem e versão dos artefatos vindos da importação assistida (0.6.0; origem externa/diretório externo na 0.7.0).

    ``situacao`` vem de ``_situacao_origens`` (verificado ANTES de acessar a tabela da 0060). No esquema 0 não há
    tabela de origem nem importação possível: todo artefato veio por Upload, então ``origem`` é ``None`` (verdadeiro)
    e a resposta informa a limitação no cabeçalho ``X-Rastreabilidade-Origem``."""
    if not ids or not situacao["origem_rastreavel"]:
        return {}
    out = {}
    for o in db.scalars(select(ArtefatoOrigem).where(ArtefatoOrigem.artefato_id.in_(ids))):
        out[o.artefato_id] = {"fonte": o.fonte, "caminho": o.caminho_origem, "versao": o.numero_versao,
                              "importacao_id": o.importacao_id, "obtido_em": iso(o.obtido_em),
                              "url": o.url_origem if o.fonte != "pacote_local" else None,
                              "versao_externa": o.versao_origem if o.fonte != "pacote_local" else None,
                              "simulado": (o.chave_origem or "").split(":", 1)[0].endswith("-simulado")}
    return out


SEM_ORIGEM = "sem registro de origem (envio manual)"


def _origem_para_auditoria(db: Session, artefato_id: int) -> dict:
    """Versão e fonte do artefato para a auditoria de downloads. Cada versão é um artefato próprio: baixar uma versão
    anterior é baixar o artefato dela, e o número da versão fica no registro. Nunca impede o download."""
    try:
        o = _origens(db, [artefato_id], situacao_origens(db, "")).get(artefato_id)
    except Exception:
        return {"origem_do_arquivo": "origem não consultada"}
    if not o:
        return {"origem_do_arquivo": SEM_ORIGEM}
    return {"versao": o["versao"], "origem_do_arquivo": (o["fonte"] or "") + (" (simulado)" if o["simulado"] else "")}


def _rotulo_rastreabilidade(situacao: dict) -> str:
    return "disponivel" if situacao["origem_rastreavel"] else f"indisponivel-esquema-{situacao['esquema']}"


@router.get("/projetos/{pid}/artefatos")
def listar_artefatos(pid: int, request: Request, response: Response, db: Session = Depends(get_db),
                     usuario: str = Depends(usuario_atual)):
    obter_ou_404(db, Projeto, pid, "Projeto")
    projeto_visivel_ou_404(db, pid, request, usuario)
    situacao = _situacao_origens(db, "A listagem de artefatos não foi carregada.")
    response.headers[CABECALHO_RASTREABILIDADE] = _rotulo_rastreabilidade(situacao)
    arts = list(db.scalars(select(Artefato).where(Artefato.projeto_id == pid).order_by(Artefato.id)))
    origens = _origens(db, [a.id for a in arts], situacao)
    subst = escopo_analise.substituidos(db, pid) if situacao["origem_rastreavel"] else {}
    return [{**artefato_dict(a), "origem": origens.get(a.id), "substituido_por": subst.get(a.id)} for a in arts]


@router.post("/projetos/{pid}/artefatos", status_code=201)
async def enviar_artefatos(pid: int, request: Request, arquivos: list[UploadFile] = File(...), db: Session = Depends(get_db),
                           usuario: str = Depends(usuario_atual)):
    p = obter_ou_404(db, Projeto, pid, "Projeto")
    projeto_visivel_ou_404(db, pid, request, usuario)
    limite = get_settings().max_upload_mb * 1024 * 1024
    criados, erros = [], []
    for up in arquivos:
        conteudo = await up.read(limite + 1)
        try:
            criados += ingerir(db, p, up.filename or "arquivo", conteudo)
        except LimiteExcedido as e:
            erros.append({"arquivo": up.filename, "erro": str(e)})
    db.commit()
    return {"artefatos": [artefato_dict(a) for a in criados], "erros": erros,
            "por_tipo": dict(Counter(a.tipo_detectado for a in criados))}


@router.get("/artefatos/{aid}")
def obter_artefato(aid: int, request: Request, response: Response, db: Session = Depends(get_db),
                   usuario: str = Depends(usuario_atual)):
    a = obter_ou_404(db, Artefato, aid, "Artefato")
    projeto_visivel_ou_404(db, a.projeto_id, request, usuario)
    situacao = _situacao_origens(db, "O artefato não foi carregado.")
    response.headers[CABECALHO_RASTREABILIDADE] = _rotulo_rastreabilidade(situacao)
    d = artefato_dict(a, completo=True)
    d["origem"] = _origens(db, [a.id], situacao).get(a.id)
    d["objetos"] = [{"id": o.id, "tipo": o.tipo, "nome": o.nome, "esquema": o.esquema, "linha": o.linha}
                    for o in db.scalars(select(ObjetoTecnico).where(ObjetoTecnico.artefato_id == aid))]
    return d


@router.get("/artefatos/{aid}/original")
def baixar_original(aid: int, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    a = obter_ou_404(db, Artefato, aid, "Artefato")
    projeto_visivel_ou_404(db, a.projeto_id, request, usuario)
    descrever_download(request, db, a.projeto_id, documento=a.nome_original, **_origem_para_auditoria(db, a.id))
    if not arquivo_disponivel(a):
        raise HTTPException(404, ORIGINAL_INDISPONIVEL)
    return FileResponse(get_storage().caminho_absoluto(a.caminho_relativo), filename=a.nome_original)


@router.get("/artefatos/{aid}/comando")
def comando_do_artefato(aid: int, linha: int, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    """Código INTEGRAL de um objeto (ex.: o CREATE VIEW completo), lido do texto do arquivo guardado na ingestão.

    Só consulta: usa o mesmo divisor de comandos da análise (``analysis.sql_lexer``) e não altera objetos, análises nem
    validadores. Existe porque o catálogo guarda, para exibição, só o início do comando das views."""
    from ..analysis.sql_lexer import dividir_comandos, limpar
    a = obter_ou_404(db, Artefato, aid, "Artefato")
    projeto_visivel_ou_404(db, a.projeto_id, request, usuario)
    texto = a.texto_extraido or ""
    if not texto.strip():
        raise HTTPException(404, "O texto deste arquivo não está guardado na aplicação; o código completo não pode ser exibido.")
    comandos = dividir_comandos(limpar(texto))
    cmd = next((c for c in comandos if c.linha == linha), None)
    if cmd is None:
        raise HTTPException(404, f"Nenhum comando começa na linha {linha} deste arquivo.")
    limite = get_settings().max_texto_extraido_kb * 1024
    return {"artefato_id": a.id, "arquivo": a.nome_original, "linha": cmd.linha, "codigo": cmd.original.strip("\r\n"),
            "caracteres": len(cmd.original.strip("\r\n")),
            # o texto guardado é cortado no limite de ingestão: se o arquivo bateu no limite, o último comando pode estar incompleto
            "texto_do_arquivo_parcial": len(texto.encode("utf-8")) >= limite or len(texto) >= limite,
            "arquivo_disponivel": arquivo_disponivel(a)}


@router.post("/artefatos/{aid}/reprocessar")
def reprocessar_artefato(aid: int, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    a = obter_ou_404(db, Artefato, aid, "Artefato")
    projeto_visivel_ou_404(db, a.projeto_id, request, usuario)
    if not arquivo_disponivel(a):     # sem o arquivo não há o que reprocessar: nada é alterado nem apagado
        raise HTTPException(409, ORIGINAL_INDISPONIVEL + " Nada foi alterado.")
    reprocessar(db, a)
    db.commit()
    return artefato_dict(a)


@router.delete("/artefatos/{aid}", status_code=204)
def excluir_artefato(aid: int, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    a = obter_ou_404(db, Artefato, aid, "Artefato")
    projeto_visivel_ou_404(db, a.projeto_id, request, usuario)
    filhos = list(db.scalars(select(Artefato).where(Artefato.pai_id == aid)))
    st = get_storage()
    for x in filhos + [a]:
        st.remover(x.caminho_relativo)
    db.delete(a)
    db.commit()


# ----------------------------------------------------------------- objetos
@router.get("/projetos/{pid}/objetos")
def listar_objetos(pid: int, request: Request, plataforma: str | None = None, db: Session = Depends(get_db),
                   usuario: str = Depends(usuario_atual)):
    obter_ou_404(db, Projeto, pid, "Projeto")
    projeto_visivel_ou_404(db, pid, request, usuario)
    q = select(ObjetoTecnico).where(ObjetoTecnico.projeto_id == pid)
    if plataforma:
        q = q.where(ObjetoTecnico.plataforma == plataforma)
    arts = {a.id: a.nome_original for a in db.scalars(select(Artefato).where(Artefato.projeto_id == pid))}
    return [{"id": o.id, "plataforma": o.plataforma, "tipo": o.tipo, "esquema": o.esquema, "nome": o.nome, "linha": o.linha,
             "artefato_id": o.artefato_id, "artefato": arts.get(o.artefato_id), "detalhes": o.detalhes}
            for o in db.scalars(q.order_by(ObjetoTecnico.tipo, ObjetoTecnico.nome))]


@router.get("/projetos/{pid}/catalogo")
def catalogo_projeto(pid: int, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    """Visão consolidada (Análise DW / Análise ETL) calculada a partir dos artefatos."""
    obter_ou_404(db, Projeto, pid, "Projeto")
    projeto_visivel_ou_404(db, pid, request, usuario)
    arts = list(db.scalars(select(Artefato).where(Artefato.projeto_id == pid)))
    objs = list(db.scalars(select(ObjetoTecnico).where(ObjetoTecnico.projeto_id == pid)))
    cat = cat_mod.construir(arts, objs)

    def limpa(o: dict) -> dict:
        d = {k: v for k, v in o.items() if k not in ("assinatura",)}
        d["fonte"] = cat.local(o)
        return d
    return {
        "tabelas": [limpa(t) for t in sorted(cat.tabelas.values(), key=lambda t: t["nome"])],
        "views": [limpa(v) for v in cat.views.values()],
        "indices": [limpa(i) for i in cat.indices.values()],
        "sequencias": [limpa(s) for s in cat.sequencias.values()],
        "programas": [limpa(p) for p in cat.programas.values()],
        "operacoes": [{**o, "fonte": cat.local(o)} for o in cat.operacoes],
        "duplicados": cat.duplicados,
        "linhagem": cat_mod.linhagem(cat),
        "ETL": {k: [limpa(o) for o in v.values()] for k, v in cat.ETL.items()},
    }
