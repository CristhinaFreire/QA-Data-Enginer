from __future__ import annotations

import os

from fastapi import Header, HTTPException, Request
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db  # noqa: F401  (reexport)
from ..seguranca import camada as _camada
from ..seguranca import configuracao as _acesso
from ..seguranca import downloads as _downloads


def identidade_autenticada(request: Request):
    """``seguranca.perfis.Identidade`` do pedido, ou ``None`` com o controle de acesso desligado."""
    return request.scope.get(_camada.CHAVE_ESCOPO)


def usuario_atual(request: Request, x_usuario: str | None = Header(default=None)) -> str:
    """Quem fez o pedido, para os campos de autoria.

    Controle de acesso LIGADO: o e-mail corporativo da identidade autenticada pelo Windows (repassada pelo proxy);
    o cabeçalho ``X-Usuario`` é ignorado. DESLIGADO (baseline): o nome digitado em ``X-Usuario``, sem autenticação."""
    if _acesso.ligado():
        ident = identidade_autenticada(request)
        if ident is None:
            raise HTTPException(401, "Usuário não identificado.")
        return ident.rotulo
    nome = (x_usuario or "").strip()
    return nome[:120] if nome else get_settings().usuario_padrao


def e_administrador(request: Request) -> bool:
    """Administrador autenticado. Com o controle de acesso desligado não há perfis: ninguém é tratado como Administrador."""
    if not _acesso.ligado():
        return False
    ident = identidade_autenticada(request)
    return ident is not None and ident.nivel >= 3


def projeto_visivel_ou_404(db: Session, projeto_id: int, request: Request, usuario: str) -> None:
    """Arquivos de análise avulsa só são vistos por quem os enviou (e pelo Administrador). Para os demais, o
    agrupamento simplesmente não existe (404) — nunca é misturado com projetos nem com avulsos de outra pessoa."""
    from .. import escopo_analise
    if not escopo_analise.pode_ver(db, projeto_id, usuario, e_administrador(request)):
        negar_download(request)
        raise HTTPException(404, f"Projeto {projeto_id} não encontrado(a)")


def negar_download(request: Request) -> None:
    """A resposta continua 404 (o agrupamento "não existe" para quem não pode vê-lo), mas a auditoria de downloads
    registra a tentativa como RECUSADA."""
    request.scope[_downloads.CHAVE_NEGADO] = True


def descrever_download(request: Request, db: Session | None = None, projeto_id: int | None = None, **campos) -> None:
    """O que está sendo entregue, para a auditoria de downloads e exportações (``seguranca/downloads.py``): identificadores,
    nome do documento, versão e origem. NUNCA conteúdo. Chamada pela rota assim que o registro é localizado, para que
    também as falhas fiquem identificadas. Sem efeito sobre a resposta."""
    det = dict(request.scope.get(_downloads.CHAVE_DETALHES) or {})
    if projeto_id is not None:
        det["projeto_id"] = projeto_id
        if db is not None:
            from .. import escopo_analise
            from ..models import Projeto
            p = db.get(Projeto, projeto_id)
            det["projeto"] = (p.nome if p else "")[:120]
            det["avulsa"] = escopo_analise.e_avulso(db, projeto_id)
    for k, v in campos.items():
        if v is not None:
            det[k] = v[:150] if isinstance(v, str) else v
    request.scope[_downloads.CHAVE_DETALHES] = det


def pode_gravar_regras(request: Request) -> bool:
    """Com o controle ligado, Sênior, Gestor de Governança e Administrador cadastram e propõem em Padrões e Regras.
    Avaliar e validar é outra capacidade: ``pode_aprovar_regras``."""
    if not _acesso.ligado():
        return True
    ident = identidade_autenticada(request)
    return ident is not None and ident.nivel >= 2


def pode_aprovar_regras(request: Request) -> bool:
    """Capacidade explícita de avaliar regras (aprovar, rejeitar, devolver, validar tecnicamente): Sênior e Gestor de
    Governança. O Administrador não a tem. Com o controle de acesso desligado não há perfis (aprovação declarada)."""
    if not _acesso.ligado():
        return True
    from ..seguranca.perfis import CAP_REGRAS
    ident = identidade_autenticada(request)
    return ident is not None and ident.pode(CAP_REGRAS)   # MVP 1.2: permissão individual quando a autorização é individual


def pode_decidir_qualidade(request: Request) -> bool:
    """Decidir a política do Quality Gate, registrar revisão humana e emitir parecer. Na autorização individual é permissão da
    pessoa (``qualidade_decidir``), separada da aprovação de regras; na política do MVP 1.1, Sênior e Gestor de Governança."""
    if not _acesso.ligado():
        return True
    from ..seguranca.perfis import CAP_QUALIDADE
    ident = identidade_autenticada(request)
    return ident is not None and ident.pode(CAP_QUALIDADE)


def identidade_para_registro(request: Request) -> dict | None:
    """Dados da identidade autenticada gravados junto do evento de governança; ``None`` com o controle desligado."""
    if not _acesso.ligado():
        return None
    ident = identidade_autenticada(request)
    if ident is None:
        raise HTTPException(401, "Usuário não identificado.")
    return {"login": ident.login, "email": ident.email, "nome": ident.nome, "perfil": ident.perfil}


def caminhos_antigos_permitidos() -> bool:
    """Caminhos do fluxo ANTERIOR de regras que mudam o que o QA executa sem passar pelo fluxo novo (Padrões e Regras):
    aprovar/descontinuar por status, ligar/desligar no diagnóstico, importar YAML, criar regra já ligada e alterar o
    critério de regra em execução. Bloqueados por padrão; ``REGRAS_CAMINHOS_ANTIGOS=permitidos`` os reabre
    (usado pela suíte de testes do fluxo anterior). O código desses caminhos foi preservado."""
    return (os.getenv("REGRAS_CAMINHOS_ANTIGOS") or "bloqueados").strip().lower() == "permitidos"


def validacao_automatica_ligada() -> bool:
    """``GOVERNANCA_VALIDACAO_AUTOMATICA`` (padrão ``ligada``): logo após a aprovação, a validação técnica da versão aprovada
    é executada sozinha quando há validador e casos de teste. Com ``desligada``, aprovar só registra a aprovação e a
    validação técnica volta a ser um passo manual (o botão de executar a validação existe nos dois casos)."""
    return (os.getenv("GOVERNANCA_VALIDACAO_AUTOMATICA") or "ligada").strip().lower() != "desligada"


MODOS_GOVERNANCA = ("consulta", "cadastro", "avaliacao")


def modo_governanca() -> str:
    """Modo da área Padrões e Regras, só por variável de ambiente ``GOVERNANCA_MODO``:
      ``consulta``  (padrão) nada é gravado: sem cadastro, edição, revisão ou avaliação;
      ``cadastro``  libera cadastrar proposta, editar regra desligada e propor revisão; a avaliação segue recusada;
      ``avaliacao`` libera também a avaliação declarada.
    Valor ausente ou desconhecido = ``consulta`` (o mais restritivo)."""
    m = (os.getenv("GOVERNANCA_MODO") or "consulta").strip().lower()
    return m if m in MODOS_GOVERNANCA else "consulta"


def exigir_modo(*permitidos: str):
    """Dependência de rota: recusa (403) a gravação quando o modo atual não a permite. Nada é gravado."""
    def _dep() -> None:
        if modo_governanca() not in permitidos:
            raise HTTPException(403, f"Padrões e Regras em modo {modo_governanca()}: esta alteração está desabilitada neste ambiente. "
                                     "Nada foi gravado.")
    return _dep


def bloquear_caminho_antigo(descricao: str, alternativa: str):
    """Dependência de rota: recusa (403) o caminho antigo enquanto estiver bloqueado. Nada é gravado."""
    def _dep() -> None:
        if not caminhos_antigos_permitidos():
            raise HTTPException(403, f"Caminho antigo bloqueado: {descricao}. {alternativa} Nada foi gravado.")
    return _dep


def obter_ou_404(db: Session, modelo, id_: int, rotulo: str):
    obj = db.get(modelo, id_)
    if obj is None:
        raise HTTPException(404, f"{rotulo} {id_} não encontrado(a)")
    return obj


def iso(dt):
    return dt.isoformat(timespec="seconds") if dt else None
