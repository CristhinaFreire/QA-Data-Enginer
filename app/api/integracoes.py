"""API das integrações (0.7.0; escopo JIRA aprovado na 0.8.0): central, projetos JIRA permitidos, descoberta remota,
análise enriquecida e relatório integrado."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import escopo_analise, regras_contextuais
from ..agents.orquestrador import ProjetoSemArtefatos
from ..importacao import servico
from ..importacao.pacote import PacoteErro
from ..integracoes import auditoria, central, descobertas, orquestracao
from ..integracoes.contratos import MODULOS, IntegracaoErro
from ..integracoes.escopo import MODULOS_DISPONIVEIS, MOTIVO_ORACLE
from ..models import MODOS_QA, Analise, Projeto
from .analises import _analise_visivel, analise_dict, documento_word, identificacao_ou_422
from .deps import descrever_download, get_db, obter_ou_404, projeto_visivel_ou_404, usuario_atual

router = APIRouter(tags=["Integrações"])


def _http(e: Exception) -> HTTPException:
    if isinstance(e, (IntegracaoErro, servico.ImportacaoErro, PacoteErro)):
        return HTTPException(e.status, str(e))
    raise e


# ------------------------------------------------------------------ central
@router.get("/integracoes")
def listar():
    return central.estados()


class TesteIn(BaseModel):
    ambiente: str | None = None


@router.post("/integracoes/{modulo}/testar")
def testar(modulo: str, dados: TesteIn | None = None, usuario: str = Depends(usuario_atual)):
    if modulo not in MODULOS:
        raise HTTPException(404, "Módulo desconhecido.")
    if modulo not in MODULOS_DISPONIVEIS:
        raise HTTPException(503, MOTIVO_ORACLE)
    try:
        return central.testar(modulo, usuario, (dados.ambiente if dados else None) or None)
    except IntegracaoErro as e:
        raise _http(e) from e


@router.get("/integracoes/auditoria")
def eventos(modulo: str | None = None, limite: int = 50):
    return auditoria.listar(max(1, min(limite, 500)), modulo)


@router.get("/integracoes/oracle/ambientes")
def ambientes_oracle():
    """Rota mantida só para responder de forma controlada a clientes antigos: o Oracle está fora do escopo."""
    raise HTTPException(503, MOTIVO_ORACLE)


# ------------------------------------------------------------------ escopo JIRA aprovado (v0.8.0)
@router.get("/integracoes/jira/escopo")
def escopo_jira():
    """Regra vigente (sem chamar o JIRA): versão, projetos aprovados/efetivos, critérios e JQL base."""
    from ..integracoes.jira import escopo
    return escopo.regra().publico()


@router.get("/integracoes/jira/projetos")
def projetos_jira(usuario: str = Depends(usuario_atual)):
    """Projetos aprovados com situação atual no JIRA e contagem de issues elegíveis (somente leitura)."""
    from ..integracoes.jira import descoberta as jira_desc
    try:
        return jira_desc.listar_projetos(usuario=usuario)
    except IntegracaoErro as e:
        raise _http(e) from e


# ------------------------------------------------------------------ "Conectar ao JIRA" (evolução Projetos, v0.8.0)
# Leituras de EXIBIÇÃO (metadados de campos fixos; nada vira candidato) separadas da importação (descoberta abaixo).
@router.get("/integracoes/jira/estado")
def estado_jira():
    """Fonte dos dados da tela "Conectar ao JIRA": simulador, JIRA corporativo ou nenhuma (com o motivo)."""
    from ..integracoes.jira import painel
    return painel.estado_integracao()


@router.get("/integracoes/jira/painel")
def painel_projetos(usuario: str = Depends(usuario_atual)):
    """Os projetos aprovados para a tela "Conectar ao JIRA": situação no escopo, issues elegíveis e vínculo SharePoint."""
    from ..integracoes.jira import painel
    try:
        return painel.selecao(usuario=usuario)
    except IntegracaoErro as e:
        raise _http(e) from e


@router.get("/integracoes/jira/projetos/{pid}")
def projeto_jira(pid: str, usuario: str = Depends(usuario_atual)):
    from ..integracoes.jira import painel
    try:
        return painel.visao_geral(pid, usuario=usuario)
    except IntegracaoErro as e:
        raise _http(e) from e


@router.get("/integracoes/jira/projetos/{pid}/andamento")
def andamento_jira(pid: str, usuario: str = Depends(usuario_atual)):
    """Somente metadados (chave, resumo, tipo, status, épico, datas) de todas as issues do projeto aprovado."""
    from ..integracoes.jira import painel
    try:
        return painel.andamento(pid, usuario=usuario)
    except IntegracaoErro as e:
        raise _http(e) from e


@router.get("/integracoes/jira/projetos/{pid}/documentacao")
def documentacao_jira(pid: str, atualizar: bool = False, usuario: str = Depends(usuario_atual)):
    """Situação do vínculo projeto JIRA → pasta SharePoint (sem listar arquivos)."""
    from ..integracoes.jira import vinculo
    try:
        return vinculo.resolver(pid, usuario=usuario, fresco=atualizar)
    except IntegracaoErro as e:
        raise _http(e) from e


@router.get("/integracoes/jira/projetos/{pid}/documentos")
def documentos_jira(pid: str, usuario: str = Depends(usuario_atual)):
    """Pastas da pasta vinculada (por etapa) e índice do Contexto para IA. Sem pasta validada: 'não consultado'."""
    from ..integracoes.jira import painel
    try:
        return painel.documentos(pid, usuario=usuario)
    except IntegracaoErro as e:
        raise _http(e) from e


@router.get("/integracoes/jira/projetos/{pid}/contexto/{arquivo}")
def contexto_jira(pid: str, arquivo: str, usuario: str = Depends(usuario_atual)):
    """Leitura sob demanda de um dos 8 arquivos do Contexto para IA (só memória; não importa nem altera)."""
    from ..integracoes.jira import painel
    try:
        return painel.contexto_arquivo(pid, arquivo, usuario=usuario)
    except IntegracaoErro as e:
        raise _http(e) from e


class VinculoManualIn(BaseModel):
    url: str = Field(min_length=10, max_length=2000)


@router.put("/integracoes/jira/projetos/{pid}/vinculo-manual")
def vinculo_manual(pid: str, dados: VinculoManualIn, usuario: str = Depends(usuario_atual)):
    """Registra a pasta informada pelo desenvolvedor (validada; origem manual, usuário e data). O JIRA não é alterado."""
    from ..integracoes.jira import vinculo
    try:
        return vinculo.registrar_manual(pid, dados.url.strip(), usuario=usuario)
    except IntegracaoErro as e:
        raise _http(e) from e


@router.delete("/integracoes/jira/projetos/{pid}/vinculo-manual")
def remover_vinculo_manual(pid: str, usuario: str = Depends(usuario_atual)):
    from ..integracoes.jira import vinculo
    try:
        if not vinculo.remover_manual(pid, usuario=usuario):
            raise HTTPException(404, "Não há vínculo manual registrado para este projeto.")
        return vinculo.resolver(pid, usuario=usuario, fresco=True)
    except IntegracaoErro as e:
        raise _http(e) from e


@router.post("/integracoes/jira/projetos/{pid}/resumo")
def resumo_projeto(pid: str, usuario: str = Depends(usuario_atual)):
    """Acionado explicitamente: fatos do JIRA (com referências) + interpretações/hipóteses da IA rotuladas."""
    from ..integracoes.jira import painel
    try:
        return painel.resumo(pid, usuario=usuario)
    except IntegracaoErro as e:
        raise _http(e) from e


class DescobertaProjetoIn(BaseModel):
    incluir_issues: bool = True


@router.post("/integracoes/jira/projetos/{pid}/descoberta", status_code=201)
def descobrir_projeto(pid: str, dados: DescobertaProjetoIn | None = None, usuario: str = Depends(usuario_atual)):
    """Arquivos da pasta VINCULADA (resolvida no servidor) + issues elegíveis do escopo aprovado. Só metadados."""
    try:
        return descobertas.descobrir_projeto(pid, usuario=usuario, incluir_issues=dados.incluir_issues if dados else True)
    except IntegracaoErro as e:
        raise _http(e) from e


@router.get("/integracoes/descobertas/{did}/previa/{cid}")
def previa(did: str, cid: str, usuario: str = Depends(usuario_atual), db: Session = Depends(get_db)):
    """Texto extraído em memória (limites de tamanho, páginas, caracteres e tempo). Nada é gravado."""
    try:
        return descobertas.previa(did, cid, usuario=usuario, db=db)
    except IntegracaoErro as e:
        raise _http(e) from e


# ------------------------------------------------------------------ descoberta → importação assistida
class DescobertaIn(BaseModel):
    jira: str = Field("", max_length=40)
    sharepoint: str = Field("", max_length=2000)
    nome_projeto: str = Field("", max_length=200)
    entidade: str = Field("", max_length=30)


@router.post("/integracoes/descobertas", status_code=201)
def descobrir(dados: DescobertaIn, usuario: str = Depends(usuario_atual)):
    try:
        return descobertas.descobrir(jira=dados.jira.strip(), sharepoint=dados.sharepoint.strip(), nome_projeto=dados.nome_projeto.strip(),
                                     entidade=dados.entidade.strip(), usuario=usuario)
    except IntegracaoErro as e:
        raise _http(e) from e


@router.get("/integracoes/descobertas/{did}")
def obter_descoberta(did: str):
    try:
        return descobertas.obter(did)
    except IntegracaoErro as e:
        raise _http(e) from e


class SelecaoIn(BaseModel):
    selecionados: list[str] = Field(min_length=1, max_length=1000)
    modo: str = "novo_projeto"
    projeto_id: int | None = None
    nome_projeto: str = ""
    entidade: str = "QA Local"
    responsavel: str = ""
    descricao: str = ""
    finalidades: dict[str, list[str]] | None = None     # v0.8.0: candidato → contexto | qa_tecnico | documentacao


@router.post("/integracoes/descobertas/{did}/importacao", status_code=201)
def importar(did: str, dados: SelecaoIn, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    """Baixa somente os itens selecionados e abre a revisão da importação assistida (nada é criado ainda)."""
    try:
        ok, motivo = servico.disponivel(db)
        if not ok:
            raise servico.ImportacaoErro(motivo, 503)
        sess, falhas = descobertas.criar_importacao(
            db, did, dados.selecionados, modo=dados.modo, projeto_id=dados.projeto_id, nome_projeto=dados.nome_projeto,
            entidade=dados.entidade, responsavel=dados.responsavel, descricao=dados.descricao, usuario=usuario,
            finalidades=dados.finalidades)
        return {"sessao": servico.sessao_dict(sess), "falhas": falhas}
    except (IntegracaoErro, servico.ImportacaoErro, PacoteErro) as e:
        raise _http(e) from e


# ------------------------------------------------------------------ análise enriquecida
class AnaliseEnriquecidaIn(BaseModel):
    modo: str = "diagnostico"
    ia: bool = False
    oracle: bool = False
    ambiente: str = ""
    simular_propostas: bool = False
    artefato_ids: list[int] | None = None  # escopo da execução (ver POST /projetos/{id}/analises)
    declaracao_escopo: dict | None = None  # objetos novos / já existentes, declarados por quem executa (idem)
    nome: str | None = None                # identificação da execução (obrigatória na análise avulsa)
    descricao: str | None = None


@router.post("/projetos/{pid}/analises-enriquecidas", status_code=201)
def analise_enriquecida(pid: int, dados: AnaliseEnriquecidaIn, request: Request, db: Session = Depends(get_db),
                        usuario: str = Depends(usuario_atual)):
    p = obter_ou_404(db, Projeto, pid, "Projeto")
    projeto_visivel_ou_404(db, pid, request, usuario)
    if dados.modo not in MODOS_QA:
        raise HTTPException(422, f"Modo inválido. Use: {', '.join(MODOS_QA)}")
    if dados.oracle:
        raise HTTPException(503, MOTIVO_ORACLE)        # nada é executado: nem agentes, nem IA
    nome, descricao = identificacao_ou_422(dados.nome, dados.descricao, escopo_analise.e_avulso(db, pid))
    try:
        a = orquestracao.analise_enriquecida(db, p, modo=dados.modo, usar_ia=dados.ia, usar_oracle=dados.oracle, nome=nome, descricao=descricao,
                                             ambiente=dados.ambiente.strip(), usuario=usuario,
                                             simular_propostas=dados.simular_propostas, artefato_ids=dados.artefato_ids,
                                             declaracao_escopo=dados.declaracao_escopo,
                                             regras_contextuais=regras_contextuais.disponiveis(db))
    except ProjetoSemArtefatos as e:
        raise HTTPException(422, str(e)) from e
    except escopo_analise.EscopoErro as e:
        raise HTTPException(e.status, str(e)) from e
    except IntegracaoErro as e:
        raise _http(e) from e
    d = analise_dict(a, p.nome, completo=True, avulsa=escopo_analise.e_avulso(db, pid))
    d["artefatos_analisados"] = escopo_analise.da_analise(db, a.id)
    d["documento_word"] = documento_word(a)
    return d


@router.get("/analises/{aid}/relatorio-integrado", response_class=PlainTextResponse)
def relatorio(aid: int, request: Request, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    """Relatório da análise enriquecida. Mesma autorização das demais rotas de análise (``analises._analise_visivel``):
    análise avulsa só para quem a criou e para o Administrador; análise de projeto, para todos os usuários autorizados."""
    a = _analise_visivel(db, aid, request, usuario)
    descrever_download(request, db, a.projeto_id, documento=f"relatorio_integrado_analise_{aid}.md", origem_do_arquivo="gerado pela aplicação")
    return PlainTextResponse(orquestracao.relatorio_markdown(db, a), media_type="text/markdown; charset=utf-8")
