"""API das fontes vinculadas ao projeto (MVP 1.1): vínculos persistentes e múltiplos, pesquisa de demandas no JIRA,
navegação nas bibliotecas autorizadas do SharePoint e descoberta com comparação de versões antes do download.
Somente leitura nas origens. A autorização fica em ``seguranca/politica.py``; aqui não há checagem de perfil."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import fontes
from ..integracoes.contratos import IntegracaoErro
from ..models import Projeto
from .deps import get_db, obter_ou_404, projeto_visivel_ou_404, usuario_atual

router = APIRouter(tags=["Fontes do projeto"])


def _http(e: Exception) -> HTTPException:
    if isinstance(e, (IntegracaoErro, fontes.FonteErro)):
        return HTTPException(e.status, str(e))
    raise e


def _projeto(db: Session, pid: int, request: Request, usuario: str) -> Projeto:
    p = obter_ou_404(db, Projeto, pid, "Projeto")
    projeto_visivel_ou_404(db, pid, request, usuario)
    return p


# ------------------------------------------------------------------ vínculos
@router.get("/projetos/{pid}/fontes")
def listar(pid: int, request: Request, incluir_encerradas: bool = False, db: Session = Depends(get_db),
           usuario: str = Depends(usuario_atual)):
    _projeto(db, pid, request, usuario)
    return {"disponivel": fontes.disponivel(db), "fontes": fontes.listar(db, pid, incluir_encerradas),
            "motivo": "" if fontes.disponivel(db) else fontes.INDISPONIVEL.format(v=fontes.versao_esquema(db))}


class FonteIn(BaseModel):
    tipo: str = Field(max_length=20)
    referencia: str = Field("", max_length=400)            # id/chave do projeto ou da demanda JIRA
    drive_id: str = Field("", max_length=200)              # SharePoint: biblioteca
    item_id: str = Field("", max_length=200)               # SharePoint: pasta
    origem_vinculo: str = Field("manual", max_length=30)
    observacao: str = Field("", max_length=500)
    confirmar_compartilhada: bool = False


@router.post("/projetos/{pid}/fontes", status_code=201)
def vincular(pid: int, dados: FonteIn, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    """Confirma o vínculo. A fonte é lida e conferida na origem pelo servidor; o corpo só indica QUAL fonte."""
    _projeto(db, pid, request, usuario)
    try:
        return fontes.vincular(db, pid, tipo=dados.tipo, referencia=dados.referencia.strip(), drive_id=dados.drive_id.strip(),
                               item_id=dados.item_id.strip(), origem_vinculo=dados.origem_vinculo, observacao=dados.observacao,
                               confirmar_compartilhada=dados.confirmar_compartilhada, usuario=usuario)
    except (IntegracaoErro, fontes.FonteErro) as e:
        raise _http(e) from e


@router.get("/projetos/{pid}/fontes/pastas-sugeridas")
def pastas_sugeridas(pid: int, request: Request, forcar: bool = False, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    """Pastas do SharePoint para o projeto, na ordem de resolução (vínculo existente → URL do JIRA → nome exato → similaridade).
    Só leitura de metadados; nada é vinculado nem baixado."""
    _projeto(db, pid, request, usuario)
    try:
        return fontes.pastas_sugeridas(db, pid, usuario=usuario, forcar=forcar)
    except (IntegracaoErro, fontes.FonteErro) as e:
        raise _http(e) from e


@router.get("/integracoes/sharepoint/pastas-sugeridas")
def pastas_sugeridas_por_nome(nome: str = Query("", max_length=200), entidade: str = Query("", max_length=40),
                              usuario: str = Depends(usuario_atual)):
    """O mesmo, na tela Importar, para um projeto que ainda será criado (só o nome digitado). Nada é vinculado nem baixado."""
    try:
        return fontes.pastas_sugeridas_por_nome(nome, entidade=entidade.strip(), usuario=usuario)
    except (IntegracaoErro, fontes.FonteErro) as e:
        raise _http(e) from e


@router.get("/integracoes/jira/projetos/{jira_id}/pastas-sugeridas")
def pastas_sugeridas_do_jira(jira_id: str, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    """O mesmo, na jornada do projeto JIRA (Conectar ao JIRA)."""
    try:
        return fontes.pastas_sugeridas_do_jira(db, jira_id.strip(), usuario=usuario)
    except (IntegracaoErro, fontes.FonteErro) as e:
        raise _http(e) from e


class EscolhaDePastaIn(BaseModel):
    drive_id: str = Field(min_length=1, max_length=200)
    item_id: str = Field(min_length=1, max_length=200)
    origem: str = Field("sugestao", max_length=20)          # sugestao | pesquisa
    similaridade_pct: int | None = Field(None, ge=0, le=100)


@router.post("/integracoes/jira/projetos/{jira_id}/vinculo-por-escolha", status_code=201)
def vincular_pasta_escolhida(jira_id: str, dados: EscolhaDePastaIn, usuario: str = Depends(usuario_atual)):
    """Confirma, para o projeto JIRA, a pasta escolhida pela pessoa (sugerida pelo nome ou achada na pesquisa manual). A pasta é
    relida e reconferida na origem; vínculo existente nunca é substituído; o JIRA não é alterado."""
    from ..integracoes.jira import vinculo
    try:
        return vinculo.registrar_escolha(jira_id.strip(), dados.drive_id.strip(), dados.item_id.strip(), usuario=usuario, origem=dados.origem,
                                         similaridade_pct=dados.similaridade_pct)
    except IntegracaoErro as e:
        raise _http(e) from e


class ObservacaoIn(BaseModel):
    observacao: str = Field("", max_length=500)


@router.put("/projetos/{pid}/fontes/{fid}")
def alterar(pid: int, fid: int, dados: ObservacaoIn, request: Request, db: Session = Depends(get_db),
            usuario: str = Depends(usuario_atual)):
    _projeto(db, pid, request, usuario)
    try:
        return fontes.alterar(db, pid, fid, observacao=dados.observacao, usuario=usuario)
    except fontes.FonteErro as e:
        raise _http(e) from e


class EncerramentoIn(BaseModel):
    motivo: str = Field(min_length=5, max_length=500)


@router.post("/projetos/{pid}/fontes/{fid}/encerramento")
def encerrar(pid: int, fid: int, dados: EncerramentoIn, request: Request, db: Session = Depends(get_db),
             usuario: str = Depends(usuario_atual)):
    """Remove o vínculo (fica registrado como encerrado). Artefatos, versões e análises não são alterados."""
    _projeto(db, pid, request, usuario)
    try:
        return fontes.encerrar(db, pid, fid, motivo=dados.motivo, usuario=usuario)
    except fontes.FonteErro as e:
        raise _http(e) from e


@router.get("/projetos/{pid}/fontes/historico")
def historico(pid: int, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    _projeto(db, pid, request, usuario)
    return fontes.historico(db, pid)


@router.get("/projetos/{pid}/fontes/sugestoes")
def sugestoes(pid: int, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    """Fontes já registradas nas importações do projeto, como SUGESTÃO. Nada é gravado."""
    _projeto(db, pid, request, usuario)
    try:
        return fontes.sugestoes(db, pid)
    except fontes.FonteErro as e:
        raise _http(e) from e


@router.get("/projetos/{pid}/fontes/{fid}/contexto")
def contexto(pid: int, fid: int, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    """Descrição, critérios de aceite, relacionamentos e lista de anexos de uma demanda VINCULADA (sob demanda, em memória)."""
    _projeto(db, pid, request, usuario)
    try:
        f = fontes._fonte(db, pid, fid)
        if f.tipo != "jira_issue" or f.situacao != "ativo":
            raise fontes.FonteErro("O contexto só está disponível para demandas JIRA com vínculo ativo.", 409)
        from ..integracoes.jira import pesquisa
        return {**pesquisa.contexto(f.identificador, usuario=usuario), "fonte_id": f.id}
    except (IntegracaoErro, fontes.FonteErro) as e:
        raise _http(e) from e


@router.post("/projetos/{pid}/fontes/{fid}/descoberta", status_code=201)
def descobrir(pid: int, fid: int, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    """Candidatos da fonte vinculada (só metadados), comparados com o que o projeto já importou. Nada é baixado."""
    _projeto(db, pid, request, usuario)
    try:
        return fontes.descobrir(db, pid, fid, usuario=usuario)
    except (IntegracaoErro, fontes.FonteErro) as e:
        raise _http(e) from e


# ------------------------------------------------------------------ pesquisa de demandas (JIRA)
@router.get("/integracoes/jira/pesquisa")
def pesquisar_jira(texto: str = Query("", max_length=200), chave: str = Query("", max_length=40),
                   tipos: str = Query("", max_length=80), situacoes: str = Query("em_andamento", max_length=80),
                   ano_de: str = Query("", max_length=6), ano_ate: str = Query("", max_length=6),
                   projeto_id: str = Query("", max_length=12), usuario: str = Depends(usuario_atual)):
    """Demandas dos projetos aprovados. Padrão: em andamento, ano corrente (o cliente envia o ano; ``todos`` remove o filtro)."""
    from ..integracoes.jira import pesquisa
    try:
        return pesquisa.pesquisar(texto=texto, chave=chave, tipos=tuple(x for x in tipos.split(",") if x),
                                  categorias=tuple(x for x in situacoes.split(",") if x and x != "todas"),
                                  ano_de=ano_de or None, ano_ate=ano_ate or None, projeto_id=projeto_id.strip(), usuario=usuario)
    except IntegracaoErro as e:
        raise _http(e) from e


# ------------------------------------------------------------------ navegação (SharePoint)
@router.get("/integracoes/sharepoint/bibliotecas")
def bibliotecas(usuario: str = Depends(usuario_atual)):
    from ..integracoes.sharepoint import navegacao
    try:
        return navegacao.bibliotecas(usuario=usuario)
    except IntegracaoErro as e:
        raise _http(e) from e


@router.get("/integracoes/sharepoint/pastas")
def pastas(drive_id: str = Query(min_length=1, max_length=200), item_id: str = Query(min_length=1, max_length=200),
           usuario: str = Depends(usuario_atual)):
    """Filhos diretos de uma pasta dentro das bibliotecas autorizadas (um nível por chamada)."""
    from ..integracoes.sharepoint import navegacao
    try:
        return navegacao.listar(drive_id, item_id, usuario=usuario)
    except IntegracaoErro as e:
        raise _http(e) from e


@router.get("/integracoes/sharepoint/pesquisa")
def pesquisar_pastas(texto: str = Query("", max_length=2000), atualizar: bool = Query(False), usuario: str = Depends(usuario_atual)):
    """Pastas das bibliotecas autorizadas pelo nome, em qualquer nível indexado; ou a pasta de um endereço https:// informado."""
    from ..integracoes.sharepoint import navegacao
    try:
        return navegacao.pesquisar_pastas(texto, usuario=usuario, atualizar=atualizar)
    except IntegracaoErro as e:
        raise _http(e) from e


class RelacionadosIn(BaseModel):
    selecionados: list[str] = Field(default_factory=list, max_length=1000)
    nome_projeto: str = Field("", max_length=200)


@router.post("/integracoes/descobertas/{did}/relacionados")
def relacionados(did: str, dados: RelacionadosIn, db: Session = Depends(get_db)):
    """Projetos do QA possivelmente relacionados aos itens selecionados de uma descoberta (para evitar duplicidade).
    Só leitura: devolve as evidências; a escolha do destino é sempre de quem importa."""
    from ..integracoes import descobertas
    try:
        reg = descobertas.obter(did)
    except IntegracaoErro as e:
        raise _http(e) from e
    escolha = [c for c in reg["candidatos"] if c["id"] in set(dados.selecionados)]
    fontes_sel = set()
    for c in escolha:
        m = c.get("metadados") or {}
        if c["fonte"] == "jira" and m.get("issue_id"):
            fontes_sel.add(("jira_issue", str(m["issue_id"])))
        raiz = m.get("pasta_raiz") or {}
        if c["fonte"] == "sharepoint" and raiz.get("drive_id") and raiz.get("item_id"):
            fontes_sel.add(("sharepoint_pasta", f"{raiz['drive_id']}:{raiz['item_id']}"))
    return {"relacionados": fontes.projetos_relacionados(
        db, chaves_origem=[c["chave_origem"] for c in escolha if c.get("chave_origem")], fontes=list(fontes_sel),
        projeto_jira_id=str((reg.get("projeto_jira") or {}).get("id") or ""), nome=dados.nome_projeto.strip())}
