"""Autorização INDIVIDUAL de acesso (MVP 1.2 — Gestão Administrativa de Acessos).

A autenticação continua sendo a do Windows (login repassado pelo proxy). O que muda é a autorização:

  ELEGIBILIDADE  conta pessoal habilitada no Active Directory e membro do grupo de entrada (``entrada.grupos_ad``),
                 fora da lista de exclusões. Ser elegível NÃO dá acesso.
  AUTORIZAÇÃO    registro ativo em ``acesso_autorizacoes`` (migração 0064), identificado pelo SID da conta, concedido por
                 um Administrador, com justificativa. Revogar e reativar mudam a situação; ninguém é apagado.
  PERMISSÕES     ``regras_aprovar`` e ``qualidade_decidir`` são INDIVIDUAIS: nenhum perfil as concede sozinho, e só
                 Coordenador e Sênior podem recebê-las. O Administrador administra, cadastra e propõe; não aprova.

Ordem de precedência na entrada (``perfis.identificar``): identidade autenticada → conta habilitada → sem bloqueio
(exclusões) → elegível → autorização individual ativa → permissão funcional da operação (``politica``).

Toda alteração grava, NA MESMA TRANSAÇÃO, uma linha em ``acesso_autorizacao_eventos`` (só acréscimo) e, depois, uma
linha na auditoria de acessos. As leituras são feitas a cada pedido, sem cache: uma revogação vale para o pedido seguinte,
mesmo com a página já aberta. Nada aqui altera o Active Directory.
"""
from __future__ import annotations

import json
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from . import auditoria, configuracao, diretorio

ADMIN, COORDENADOR, SENIOR, PLENO = "administrador", "gestor_governanca", "senior", "analista"
PERFIS = (ADMIN, COORDENADOR, SENIOR, PLENO)                 # da maior para a menor posição na hierarquia profissional
ROTULO_PERFIL = {ADMIN: "Administrador", COORDENADOR: "Coordenador", SENIOR: "Sênior", PLENO: "Pleno"}
REGRAS_APROVAR, QUALIDADE_DECIDIR = "regras_aprovar", "qualidade_decidir"
PERMISSOES = {
    REGRAS_APROVAR: "Aprovar regras: avaliar (aprovar, rejeitar, devolver para ajustes) e validar tecnicamente",
    QUALIDADE_DECIDIR: "Qualidade e Conformidade: decidir a política do Quality Gate, registrar revisão humana e emitir parecer",
}
# O que cada permissão individual abrange (exibido na Gestão de Acessos). As operações são as da tabela ``politica.REGRAS``.
OPERACOES_DA_PERMISSAO = {
    REGRAS_APROVAR: [
        "Avaliar uma regra proposta: aprovar, rejeitar ou devolver para ajustes",
        "Avaliar uma proposta de alteração (revisão) de regra: aprovar, rejeitar ou devolver para ajustes",
        "Acionar a validação técnica de uma regra aprovada (habilitação técnica no QA)",
        "Mudar a situação de regras pelos caminhos antigos, que ficam bloqueados por padrão",
        "Suspensão de regra: não existe como operação separada nesta versão; se for criada, ficará sob esta permissão",
    ],
    QUALIDADE_DECIDIR: [
        "Decidir (aprovar ou rejeitar) uma política proposta do Quality Gate",
        "Registrar revisão humana sobre uma avaliação de qualidade, uma unidade ou uma verificação",
        "Emitir o Parecer de Conformidade Técnica (emissão formal, com número e arquivos)",
    ],
}
NAO_DEPENDE_DE_PERMISSAO = ("Cadastrar e propor regras, propor política do Quality Gate, consultar avaliações, pareceres e o acompanhamento da governança "
                            "não dependem destas permissões: seguem o perfil profissional (Administrador, Coordenador e Sênior cadastram e propõem; todos consultam).")
PERFIS_QUE_PODEM_RECEBER_PERMISSAO = frozenset({COORDENADOR, SENIOR})
ATIVA, REVOGADA = "ativa", "revogada"
ORIGEM = {"migracao_mvp11": "Migração dos acessos existentes do MVP 1.1", "concessao": "Concessão individual (membro do grupo de elegibilidade)",
          "concessao_excepcional": "Concessão excepcional (fora do grupo de elegibilidade)"}
SITUACAO = {"autorizado": "Autorizado", "elegivel": "Elegível, aguardando concessão", "revogado": "Revogado", "bloqueado": "Bloqueado",
            "nao_elegivel": "Não elegível"}
MIN_JUSTIFICATIVA = 10
AVISO_FONTES = ("As integrações com o origem externa e com o diretório externo usam credenciais da própria aplicação: quem recebe acesso passa a ver, "
                "dos projetos aprovados do origem externa e da biblioteca documental, tudo o que a aplicação vê, independentemente das permissões "
                "individuais da pessoa nessas fontes. Nenhuma permissão é criada no origem externa nem no diretório externo.")

_trava = threading.Lock()
_membros_cache: dict = {"chave": (), "lista": [], "em": 0.0, "aviso": ""}


class AutorizacaoErro(Exception):
    def __init__(self, mensagem: str, status: int = 422, codigo: str = "recusado"):
        super().__init__(mensagem)
        self.status, self.codigo = status, codigo


@contextmanager
def _sessao():
    """Sessão do MESMO banco usado pelas rotas (respeita a substituição de ``get_db`` feita pelos testes)."""
    from ..db import SessionLocal, get_db
    principal = sys.modules.get("app.main")
    fornecedor = getattr(getattr(principal, "app", None), "dependency_overrides", {}).get(get_db) if principal else None
    if fornecedor is not None:
        gerador = fornecedor()
        db = next(gerador)
        try:
            yield db
        finally:
            gerador.close()
    else:
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()


def _agora() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _linha(r) -> dict:
    d = dict(r._mapping)
    try:
        perms = json.loads(d.get("permissoes") or "[]")
    except ValueError:
        perms = []
    d["permissoes"] = sorted(p for p in perms if p in PERMISSOES)
    d["fora_do_grupo"] = bool(d.get("fora_do_grupo"))
    return d


COLUNAS = "id, sid, sam, email, nome, perfil, situacao, permissoes, origem, fora_do_grupo, concedido_em, concedido_por, atualizado_em, atualizado_por, versao"


def disponivel() -> bool:
    """A estrutura da migração 0064 existe neste banco?"""
    try:
        with _sessao() as db:
            db.execute(text("SELECT 1 FROM acesso_autorizacoes LIMIT 1"))
        return True
    except SQLAlchemyError:
        return False


def por_sid(sid: str) -> dict | None:
    """Levanta ``SQLAlchemyError`` se a estrutura não existir (quem chama falha fechado)."""
    with _sessao() as db:
        r = db.execute(text(f"SELECT {COLUNAS} FROM acesso_autorizacoes WHERE sid = :s"), {"s": (sid or "").upper()}).first()
    return _linha(r) if r else None


def por_sam_fora_do_grupo(sam: str) -> dict | None:
    with _sessao() as db:
        r = db.execute(text(f"SELECT {COLUNAS} FROM acesso_autorizacoes WHERE lower(sam) = :s AND fora_do_grupo = 1"), {"s": (sam or "").lower()}).first()
    return _linha(r) if r else None


def todas() -> list[dict]:
    with _sessao() as db:
        return [_linha(r) for r in db.execute(text(f"SELECT {COLUNAS} FROM acesso_autorizacoes ORDER BY nome, sam"))]


def _retrato(a: dict | None) -> dict | None:
    if a is None:
        return None
    return {"perfil": a["perfil"], "perfil_rotulo": ROTULO_PERFIL[a["perfil"]], "situacao": a["situacao"], "permissoes": list(a["permissoes"]),
            "origem": a["origem"]}


# ------------------------------------------------------------------ validações
def _validar_texto(justificativa: str) -> str:
    j = " ".join((justificativa or "").split())
    if len(j) < MIN_JUSTIFICATIVA:
        raise AutorizacaoErro(f"Informe a justificativa (mínimo de {MIN_JUSTIFICATIVA} caracteres). Nada foi gravado.")
    return j[:1000]


def _validar_perfil_e_permissoes(perfil: str, permissoes) -> list[str]:
    if perfil not in PERFIS:
        raise AutorizacaoErro("Perfil profissional desconhecido. Nada foi gravado.")
    perms = sorted(set(permissoes or []))
    if any(p not in PERMISSOES for p in perms):
        raise AutorizacaoErro("Permissão funcional desconhecida. Nada foi gravado.")
    if perms and perfil not in PERFIS_QUE_PODEM_RECEBER_PERMISSAO:
        raise AutorizacaoErro(f"O perfil {ROTULO_PERFIL[perfil]} não pode receber permissões de aprovação ou de decisão de qualidade: "
                              "elas são individuais e restritas a Coordenador e Sênior. Nada foi gravado.")
    return perms


def _conferir_no_diretorio(sid: str, excepcional: bool) -> tuple[dict, bool]:
    """Conta do SID, conferida AGORA no diretório: existe, é pessoal e habilitada, não está excluída e é elegível.
    Devolve (conta, fora_do_grupo)."""
    from . import perfis
    est = perfis.estado()
    if not est.valido:
        raise AutorizacaoErro("Controle de acesso com configuração inválida ou diretório indisponível. Nada foi gravado.", 503, "indisponivel")
    sid = (sid or "").strip().upper()
    if not perfis.RE_SID.match(sid):
        raise AutorizacaoErro("Identificador da conta em formato inválido. Nada foi gravado.")
    if sid in est.excluidos:
        raise AutorizacaoErro("Esta conta está na lista de exclusões (conta não pessoal ou de terceiro). A exclusão prevalece sobre qualquer "
                              "autorização. Nada foi gravado.", 409, "bloqueado")
    try:
        achadas = diretorio.consultar(sids=[sid])["sids"].get(sid) or []
        conta = achadas[0] if len(achadas) == 1 else None
        if conta is None:
            raise AutorizacaoErro("A conta não foi encontrada no diretório corporativo. Nada foi gravado.", 409, "nao_elegivel")
        if not conta.get("ativo"):
            raise AutorizacaoErro("A conta está desabilitada no diretório corporativo. Nada foi gravado.", 409, "nao_elegivel")
        if not perfis.RE_SAM.match(conta.get("sam") or "") or conta["sam"].lower() in est.sam_excluidos:
            raise AutorizacaoErro("A conta não é elegível (login fora do formato esperado ou conta excluída). Nada foi gravado.", 409, "nao_elegivel")
        membro = bool(est.grupos) and diretorio.consultar(membro={"sam": conta["sam"], "dns": [dn for _, dn in est.grupos]})["membro"]
    except diretorio.DiretorioErro as e:
        raise AutorizacaoErro(f"Não foi possível conferir a conta no diretório corporativo ({e}). Nada foi gravado.", 503, "indisponivel") from e
    if not membro:
        if not excepcional:
            raise AutorizacaoErro("A conta não é membro do grupo de elegibilidade. Nada foi gravado.", 409, "nao_elegivel")
        if not configuracao.concessao_excepcional():
            raise AutorizacaoErro("A concessão excepcional a contas fora do grupo de elegibilidade está desabilitada nesta instalação, "
                                  "até a aprovação da política corporativa. Nada foi gravado.", 409, "nao_elegivel")
    return conta, not membro


def _admin_dict(admin) -> dict:
    return {"login": admin.login, "email": admin.email, "nome": admin.nome, "perfil": admin.perfil, "ip": getattr(admin, "ip", "")}


def _evento(db, operacao: str, admin, alvo: dict, antes, depois, justificativa: str, confirmacao, origem: str, resultado: str = "ok", motivo: str = "") -> None:
    db.execute(text("INSERT INTO acesso_autorizacao_eventos (em, operacao, resultado, administrador_login, administrador_email, alvo_sid, alvo_sam, "
                    "alvo_email, alvo_nome, antes, depois, justificativa, confirmacao_fontes, origem, motivo) VALUES (:em, :op, :res, :al, :ae, :sid, :sam, "
                    ":email, :nome, :antes, :depois, :just, :conf, :origem, :motivo)"),
               {"em": _agora(), "op": operacao, "res": resultado, "al": admin.login[:150], "ae": (admin.email or "")[:150], "sid": alvo.get("sid", ""),
                "sam": alvo.get("sam", ""), "email": (alvo.get("email") or "")[:150], "nome": (alvo.get("nome") or "")[:150],
                "antes": json.dumps(antes, ensure_ascii=False) if antes is not None else None,
                "depois": json.dumps(depois, ensure_ascii=False) if depois is not None else None, "just": justificativa[:1000],
                "conf": None if confirmacao is None else int(bool(confirmacao)), "origem": origem, "motivo": motivo[:300]})


def _auditar(operacao: str, admin, alvo: dict, antes, depois, justificativa: str, confirmacao, resultado: str, motivo: str = "", origem: str = "interface administrativa") -> None:
    auditoria.registrar(f"acesso.{operacao}", resultado=resultado, http=200 if resultado == "ok" else 422, alvo="/api/acesso/gestao",
                        detalhes={"usuario_afetado": {"sid": alvo.get("sid", ""), "login": alvo.get("sam", ""), "email": alvo.get("email", "")},
                                  "antes": antes, "depois": depois, "justificativa": justificativa[:300], "confirmacao_fontes": confirmacao,
                                  "motivo": motivo[:200], "origem": origem}, **_admin_dict(admin))


def _recusar(operacao: str, admin, alvo: dict, justificativa: str, erro: AutorizacaoErro, confirmacao=None):
    """Tentativa administrativa recusada: fica no histórico e na auditoria, sem o conteúdo sensível da requisição."""
    try:
        with _sessao() as db:
            _evento(db, operacao, admin, alvo, None, None, justificativa[:300], confirmacao, "interface administrativa", "recusado", str(erro))
            db.commit()
    except SQLAlchemyError:
        pass
    _auditar(operacao, admin, alvo, None, None, justificativa, confirmacao, "recusado", str(erro))


def _exigir_administrador(admin) -> None:
    if admin is None or getattr(admin, "perfil", "") != ADMIN:
        raise AutorizacaoErro("Operação restrita ao perfil Administrador. Nada foi gravado.", 403, "perfil_insuficiente")


def _administradores_ativos(db) -> int:
    from . import perfis
    excl = set(perfis.estado().excluidos)
    return sum(1 for (sid,) in db.execute(text("SELECT sid FROM acesso_autorizacoes WHERE perfil = :p AND situacao = :s"), {"p": ADMIN, "s": ATIVA})
               if sid not in excl)


def _gravar_alteracao(db, atual: dict, novo: dict, quem: str, versao) -> None:
    """Atualiza com conferência de versão (alteração concorrente = recusa) e garante que reste um Administrador ativo."""
    if versao is not None and int(versao) != atual["versao"]:
        raise AutorizacaoErro("Este registro foi alterado por outra operação administrativa depois que a tela foi carregada. "
                              "Atualize a listagem e repita. Nada foi gravado.", 409, "conflito")
    r = db.execute(text("UPDATE acesso_autorizacoes SET perfil = :perfil, situacao = :sit, permissoes = :perms, atualizado_em = :em, atualizado_por = :por, "
                        "versao = versao + 1 WHERE id = :id AND versao = :v"),
                   {"perfil": novo["perfil"], "sit": novo["situacao"], "perms": json.dumps(novo["permissoes"]), "em": _agora(), "por": quem[:150],
                    "id": atual["id"], "v": atual["versao"]})
    if r.rowcount != 1:
        raise AutorizacaoErro("Este registro foi alterado por outra operação administrativa ao mesmo tempo. Atualize a listagem e repita. "
                              "Nada foi gravado.", 409, "conflito")
    if _administradores_ativos(db) == 0:
        raise AutorizacaoErro("Operação recusada: ela deixaria a aplicação sem nenhum Administrador ativo. Nada foi gravado.", 409, "ultimo_administrador")


# ------------------------------------------------------------------ operações administrativas
def conceder(admin, sid: str, perfil: str, permissoes, justificativa: str, confirmacao_fontes: bool, excepcional: bool = False) -> dict:
    alvo = {"sid": (sid or "").strip().upper()}
    try:
        _exigir_administrador(admin)
        j = _validar_texto(justificativa)
        perms = _validar_perfil_e_permissoes(perfil, permissoes)
        if confirmacao_fontes is not True:
            raise AutorizacaoErro("Confirme que a pessoa está autorizada a acessar as fontes integradas (origem externa e diretório externo). Nada foi gravado.")
        conta, fora = _conferir_no_diretorio(sid, excepcional)
        alvo = {"sid": alvo["sid"], "sam": conta["sam"], "email": (conta.get("email") or "").lower(), "nome": conta.get("nome") or ""}
        origem = "concessao_excepcional" if fora else "concessao"
        with _sessao() as db:
            try:
                if db.execute(text("SELECT 1 FROM acesso_autorizacoes WHERE sid = :s"), {"s": alvo["sid"]}).first():
                    raise AutorizacaoErro("Esta conta já tem registro de autorização. Use alterar perfil, gerenciar permissões ou reativar. "
                                          "Nada foi gravado.", 409, "conflito")
                agora = _agora()
                db.execute(text("INSERT INTO acesso_autorizacoes (sid, sam, email, nome, perfil, situacao, permissoes, origem, fora_do_grupo, concedido_em, "
                                "concedido_por, atualizado_em, atualizado_por, versao) VALUES (:sid, :sam, :email, :nome, :perfil, 'ativa', :perms, :origem, "
                                ":fora, :em, :por, :em, :por, 1)"),
                           {**alvo, "perfil": perfil, "perms": json.dumps(perms), "origem": origem, "fora": int(fora), "em": agora, "por": admin.rotulo})
                depois = {"perfil": perfil, "perfil_rotulo": ROTULO_PERFIL[perfil], "situacao": ATIVA, "permissoes": perms, "origem": origem}
                _evento(db, "concessao", admin, alvo, None, depois, j, True, "interface administrativa")
                db.commit()
            except Exception:
                db.rollback()
                raise
    except AutorizacaoErro as e:
        _recusar("concessao", admin, alvo, justificativa or "", e, confirmacao_fontes if isinstance(confirmacao_fontes, bool) else None)
        raise
    _auditar("concessao", admin, alvo, None, depois, j, True, "ok")
    return por_sid(alvo["sid"])


def _alterar(operacao: str, admin, sid: str, justificativa: str, versao, mudar, *, confirmacao=None, conferir_diretorio: bool = False) -> dict:
    alvo = {"sid": (sid or "").strip().upper()}
    try:
        _exigir_administrador(admin)
        j = _validar_texto(justificativa)
        if conferir_diretorio:
            atual0 = por_sid(alvo["sid"])
            _conferir_no_diretorio(alvo["sid"], excepcional=bool(atual0 and atual0["fora_do_grupo"]))
        with _sessao() as db:
            try:
                r = db.execute(text(f"SELECT {COLUNAS} FROM acesso_autorizacoes WHERE sid = :s"), {"s": alvo["sid"]}).first()
                if r is None:
                    raise AutorizacaoErro("Esta conta não tem registro de autorização. Nada foi gravado.", 404, "nao_encontrado")
                atual = _linha(r)
                alvo = {"sid": atual["sid"], "sam": atual["sam"], "email": atual["email"], "nome": atual["nome"]}
                novo = mudar(dict(atual))
                antes, depois = _retrato(atual), _retrato(novo)
                if antes == depois:
                    raise AutorizacaoErro("Nenhuma alteração em relação à situação atual. Nada foi gravado.", 409, "sem_mudanca")
                _gravar_alteracao(db, atual, novo, admin.rotulo, versao)
                _evento(db, operacao, admin, alvo, antes, depois, j, confirmacao, "interface administrativa")
                db.commit()
            except Exception:
                db.rollback()
                raise
    except AutorizacaoErro as e:
        _recusar(operacao, admin, alvo, justificativa or "", e, confirmacao)
        raise
    _auditar(operacao, admin, alvo, antes, depois, j, confirmacao, "ok")
    return por_sid(alvo["sid"])


def alterar_perfil(admin, sid: str, perfil: str, justificativa: str, versao=None) -> dict:
    """Muda o perfil profissional. NUNCA concede permissão: as que o novo perfil não pode ter são retiradas; as demais ficam."""
    def mudar(a: dict) -> dict:
        # o próprio perfil só pode ser alterado por outro Administrador: ninguém se reposiciona para depois receber aprovação
        if a["sid"] == (getattr(admin, "sid", "") or "").upper():
            raise AutorizacaoErro("Você não pode alterar o seu próprio perfil. A alteração depende de outro Administrador. Nada foi gravado.",
                                  403, "proprio_perfil")
        if a["situacao"] != ATIVA:
            raise AutorizacaoErro("O acesso desta conta está revogado. Reative antes de alterar o perfil. Nada foi gravado.", 409, "revogado")
        _validar_perfil_e_permissoes(perfil, [])
        a["perfil"] = perfil
        a["permissoes"] = a["permissoes"] if perfil in PERFIS_QUE_PODEM_RECEBER_PERMISSAO else []
        return a
    return _alterar("alteracao_de_perfil", admin, sid, justificativa, versao, mudar)


def alterar_permissoes(admin, sid: str, permissoes, justificativa: str, versao=None) -> dict:
    def mudar(a: dict) -> dict:
        # ninguém altera as PRÓPRIAS permissões de governança: a ampliação depende de outro Administrador (procedimento independente)
        if a["sid"] == (getattr(admin, "sid", "") or "").upper():
            raise AutorizacaoErro("Você não pode alterar as suas próprias permissões de governança. A alteração depende de outro Administrador, "
                                  "em procedimento independente e formalmente autorizado. Nada foi gravado.", 403, "proprias_permissoes")
        if a["situacao"] != ATIVA:
            raise AutorizacaoErro("O acesso desta conta está revogado. Reative antes de alterar as permissões. Nada foi gravado.", 409, "revogado")
        a["permissoes"] = _validar_perfil_e_permissoes(a["perfil"], permissoes)
        return a
    return _alterar("alteracao_de_permissoes", admin, sid, justificativa, versao, mudar)


def revogar(admin, sid: str, justificativa: str, versao=None) -> dict:
    def mudar(a: dict) -> dict:
        if a["situacao"] == REVOGADA:
            raise AutorizacaoErro("O acesso desta conta já está revogado. Nada foi gravado.", 409, "sem_mudanca")
        a["situacao"] = REVOGADA
        return a
    return _alterar("revogacao", admin, sid, justificativa, versao, mudar)


def reativar(admin, sid: str, justificativa: str, confirmacao_fontes: bool, versao=None) -> dict:
    def mudar(a: dict) -> dict:
        if a["situacao"] == ATIVA:
            raise AutorizacaoErro("O acesso desta conta já está ativo. Nada foi gravado.", 409, "sem_mudanca")
        a["situacao"] = ATIVA
        return a
    if confirmacao_fontes is not True:
        e = AutorizacaoErro("Confirme que a pessoa está autorizada a acessar as fontes integradas (origem externa e diretório externo). Nada foi gravado.")
        _recusar("reativacao", admin, {"sid": (sid or "").strip().upper()}, justificativa or "", e, None)
        raise e
    return _alterar("reativacao", admin, sid, justificativa, versao, mudar, confirmacao=True, conferir_diretorio=True)


def migrar(db, itens: list[dict], executor: str, justificativa: str) -> list[dict]:
    """Registro inicial dos acessos que JÁ existiam no MVP 1.1 (usado só pela ferramenta de implantação, com o serviço parado).
    ``itens``: ``{"sid", "sam", "email", "nome", "perfil", "permissoes"}``, já conferidos no diretório por quem chama. A data de
    concessão é a da migração: nenhuma data anterior é inventada. Quem já tem registro não é alterado."""
    feitos = []
    agora = _agora()

    class _Exec:
        login, email, rotulo = executor[:150], "", executor[:150]
    for it in itens:
        perms = _validar_perfil_e_permissoes(it["perfil"], it.get("permissoes"))
        sid = it["sid"].strip().upper()
        if db.execute(text("SELECT 1 FROM acesso_autorizacoes WHERE sid = :s"), {"s": sid}).first():
            continue
        db.execute(text("INSERT INTO acesso_autorizacoes (sid, sam, email, nome, perfil, situacao, permissoes, origem, fora_do_grupo, concedido_em, "
                        "concedido_por, atualizado_em, atualizado_por, versao) VALUES (:sid, :sam, :email, :nome, :perfil, 'ativa', :perms, 'migracao_mvp11', 0, "
                        ":em, :por, :em, :por, 1)"),
                   {"sid": sid, "sam": it["sam"], "email": (it.get("email") or "").lower(), "nome": it.get("nome") or "", "perfil": it["perfil"],
                    "perms": json.dumps(perms), "em": agora, "por": executor[:150]})
        depois = {"perfil": it["perfil"], "perfil_rotulo": ROTULO_PERFIL[it["perfil"]], "situacao": ATIVA, "permissoes": perms, "origem": "migracao_mvp11"}
        _evento(db, "migracao", _Exec, {"sid": sid, "sam": it["sam"], "email": it.get("email") or "", "nome": it.get("nome") or ""}, None, depois,
                justificativa, None, "migração dos acessos do MVP 1.1")
        feitos.append({"sid": sid, "sam": it["sam"], **depois})
    return feitos


def historico(limite: int = 200, sid: str = "") -> list[dict]:
    with _sessao() as db:
        linhas = db.execute(text("SELECT id, em, operacao, resultado, administrador_login, administrador_email, alvo_sid, alvo_sam, alvo_email, alvo_nome, "
                                 "antes, depois, justificativa, confirmacao_fontes, origem, motivo FROM acesso_autorizacao_eventos "
                                 + ("WHERE alvo_sid = :sid " if sid else "") + "ORDER BY id DESC LIMIT :n"),
                            {"sid": sid.upper(), "n": max(1, min(int(limite), 1000))} if sid else {"n": max(1, min(int(limite), 1000))})
        out = []
        for r in linhas:
            d = dict(r._mapping)
            for k in ("antes", "depois"):
                try:
                    d[k] = json.loads(d[k]) if d[k] else None
                except ValueError:
                    d[k] = None
            d["confirmacao_fontes"] = None if d["confirmacao_fontes"] is None else bool(d["confirmacao_fontes"])
            out.append(d)
        return out


# ------------------------------------------------------------------ listagem (independe da auditoria)
def _membros(est, atualizar: bool) -> tuple[list[dict], str, float]:
    """Usuários do grupo de elegibilidade (diretos e por grupos aninhados), com validade limitada. Somente leitura."""
    chave = tuple(dn for _, dn in est.grupos)
    agora = time.time()
    with _trava:
        c = dict(_membros_cache)
    recente = c["chave"] == chave and c["em"] and agora - c["em"] < configuracao.ttl_membros_s()
    if recente and not (atualizar and agora - c["em"] >= 30):      # "atualizar" é controlado: no máximo uma consulta a cada 30 s
        return c["lista"], "", c["em"]
    if not chave:
        return [], "Nenhum grupo de elegibilidade válido na configuração.", 0.0
    try:
        lista = diretorio.consultar(membros={"dns": list(chave)})["membros"]
    except diretorio.DiretorioErro as e:
        if c["chave"] == chave and c["em"]:
            return c["lista"], f"Diretório corporativo indisponível ({e}): exibindo a última lista obtida.", c["em"]
        return [], f"Diretório corporativo indisponível ({e}): a lista de membros do grupo não pôde ser obtida.", 0.0
    with _trava:
        _membros_cache.update(chave=chave, lista=lista, em=agora, aviso="")
    return lista, "", agora


def esquecer_membros() -> None:
    with _trava:
        _membros_cache.update(chave=(), lista=[], em=0.0, aviso="")


def _ultimos_acessos() -> dict[str, str]:
    """Último evento de ACESSO de cada login na auditoria (só para mostrar o histórico de utilização; não decide nada)."""
    ult: dict[str, str] = {}
    for ev in auditoria._ler(13):
        if ev.get("operacao") == "acesso" and ev.get("resultado") == "ok":
            sam = (ev.get("login") or "").split("\\")[-1].lower()
            if sam and sam not in ult:
                ult[sam] = ev.get("em") or ""
    return ult


def situacao_de(aut: dict | None, conta: dict | None, excluida: bool, elegivel: bool) -> str:
    if excluida:
        return "bloqueado"
    if aut and aut["situacao"] == REVOGADA:
        return "revogado"
    if conta is None or not conta.get("ativo") or not elegivel:
        return "nao_elegivel"
    return "autorizado" if aut else "elegivel"


def painel(atualizar: bool = False) -> dict:
    """Todos os colaboradores identificados: membros do grupo de elegibilidade e quem tem registro de autorização, mesmo que
    nunca tenham acessado. A fonte é o diretório + ``acesso_autorizacoes``; a auditoria só informa o último acesso."""
    from . import perfis
    est = perfis.estado()
    membros, aviso, obtido_em = _membros(est, atualizar)
    por_sid_ad = {(m.get("sid") or "").upper(): m for m in membros if m.get("sid")}
    auts = {a["sid"]: a for a in todas()}
    faltam = [s for s in auts if s not in por_sid_ad]
    fora_ad: dict[str, dict | None] = {}
    if faltam:
        try:
            r = diretorio.consultar(sids=faltam)["sids"]
            fora_ad = {s: ((r.get(s) or [None])[0]) for s in faltam}
        except diretorio.DiretorioErro:
            fora_ad = {s: {"sam": auts[s]["sam"], "email": auts[s]["email"], "nome": auts[s]["nome"], "ativo": None, "sid": s, "nao_verificada": True} for s in faltam}
    acessos = _ultimos_acessos()
    excepcional = configuracao.concessao_excepcional()
    linhas = []
    for sid in list(por_sid_ad) + faltam:
        aut, conta = auts.get(sid), por_sid_ad.get(sid) or fora_ad.get(sid)
        membro = sid in por_sid_ad
        excl = est.excluidos.get(sid)
        nao_verificada = bool(conta and conta.get("nao_verificada"))
        elegivel = membro or bool(aut and aut["fora_do_grupo"] and excepcional)
        sit = situacao_de(aut, None if nao_verificada else conta, bool(excl), elegivel)
        if nao_verificada and not excl and not (aut and aut["situacao"] == REVOGADA):
            sit = "nao_elegivel"
        sam = (conta or {}).get("sam") or (aut or {}).get("sam") or ""
        ult = acessos.get(sam.lower(), "")
        motivo = ""
        if excl:
            motivo = "Lista de exclusões: " + (excl.get("descricao") or "conta excluída")
        elif sit == "nao_elegivel":
            motivo = ("Conta não conferida: diretório indisponível" if nao_verificada else "Conta não encontrada no diretório" if conta is None
                      else "Conta desabilitada no diretório" if not conta.get("ativo") else "Fora do grupo de elegibilidade")
        linhas.append({
            "sid": sid, "nome": (conta or {}).get("nome") or (aut or {}).get("nome") or "", "email": ((conta or {}).get("email") or (aut or {}).get("email") or "").lower(),
            "login": f"{configuracao.dominio()}\\{sam}" if sam else "",
            "conta_ad": "nao_verificada" if nao_verificada else "nao_encontrada" if conta is None else "habilitada" if conta.get("ativo") else "desabilitada",
            "grupo": ("direto" if (conta or {}).get("direto") else "indireto") if membro else "fora",
            "situacao": sit, "situacao_rotulo": SITUACAO[sit], "motivo": motivo,
            "perfil": aut["perfil"] if aut else "", "perfil_rotulo": ROTULO_PERFIL[aut["perfil"]] if aut else "",
            "permissoes": aut["permissoes"] if aut else [], "aprova_regras": bool(aut and sit == "autorizado" and REGRAS_APROVAR in aut["permissoes"]),
            "decide_qualidade": bool(aut and sit == "autorizado" and QUALIDADE_DECIDIR in aut["permissoes"]),
            "administra": bool(aut and sit == "autorizado" and aut["perfil"] == ADMIN),
            "concedido_em": aut["concedido_em"] if aut else "", "concedido_por": aut["concedido_por"] if aut else "",
            "origem": aut["origem"] if aut else "", "origem_rotulo": ORIGEM.get(aut["origem"], "") if aut else "",
            "ja_acessou": bool(ult), "ultimo_acesso": ult, "versao": aut["versao"] if aut else None,
            "registro_sem_efeito": bool(aut and aut["situacao"] == ATIVA and sit != "autorizado"),
        })
    linhas.sort(key=lambda x: (x["nome"] or x["login"]).lower())
    cont = {k: sum(1 for x in linhas if x["situacao"] == k) for k in SITUACAO}
    return {"usuarios": linhas, "aviso": aviso, "membros_obtidos_em": datetime.fromtimestamp(obtido_em, timezone.utc).isoformat(timespec="seconds") if obtido_em else "",
            "cartoes": {"identificados": len(linhas), "autorizados": cont["autorizado"], "aguardando_concessao": cont["elegivel"], "revogados": cont["revogado"],
                        "bloqueados": cont["bloqueado"], "nao_elegiveis": cont["nao_elegivel"],
                        "autorizados_sem_utilizacao": sum(1 for x in linhas if x["situacao"] == "autorizado" and not x["ja_acessou"]),
                        "com_aprovacao_de_regras": sum(1 for x in linhas if x["aprova_regras"])},
            "grupos_de_elegibilidade": [g for g, _ in est.grupos], "concessao_excepcional": excepcional, "diretorio": configuracao.diretorio_tipo(),
            "aviso_fontes": AVISO_FONTES, "situacoes": SITUACAO, "perfis": [{"id": p, "rotulo": ROTULO_PERFIL[p]} for p in PERFIS],
            "permissoes": [{"id": k, "rotulo": v, "operacoes": OPERACOES_DA_PERMISSAO[k]} for k, v in PERMISSOES.items()],
            "nao_depende_de_permissao": NAO_DEPENDE_DE_PERMISSAO,
            "perfis_que_podem_receber_permissao": sorted(PERFIS_QUE_PODEM_RECEBER_PERMISSAO)}


def pesquisar_no_diretorio(texto: str) -> dict:
    """Contas do diretório por nome ou e-mail (somente leitura), com a elegibilidade e o registro existente de cada uma."""
    from . import perfis
    t = " ".join((texto or "").split())
    if len(t) < 3:
        raise AutorizacaoErro("Informe ao menos 3 caracteres do nome ou do e-mail.")
    est = perfis.estado()
    try:
        achadas = diretorio.consultar(pesquisa={"texto": t[:80]})["pesquisa"]
    except diretorio.DiretorioErro as e:
        raise AutorizacaoErro(f"Não foi possível pesquisar no diretório corporativo ({e}).", 503, "indisponivel") from e
    membros, _, _ = _membros(est, False)
    sids_membros = {(m.get("sid") or "").upper() for m in membros}
    auts = {a["sid"]: a for a in todas()}
    excepcional = configuracao.concessao_excepcional()
    out = []
    for c in achadas:
        sid = (c.get("sid") or "").upper()
        if not sid:
            continue
        aut, membro, excl = auts.get(sid), sid in sids_membros, est.excluidos.get(sid)
        sit = situacao_de(aut, c, bool(excl), membro or bool(aut and aut["fora_do_grupo"] and excepcional))
        pode = sit == "elegivel" or (sit == "nao_elegivel" and c.get("ativo") and not membro and not aut and excepcional)
        out.append({"sid": sid, "nome": c.get("nome") or "", "email": (c.get("email") or "").lower(), "login": f"{configuracao.dominio()}\\{c['sam']}",
                    "conta_ad": "habilitada" if c.get("ativo") else "desabilitada", "grupo": "membro" if membro else "fora",
                    "situacao": sit, "situacao_rotulo": SITUACAO[sit], "pode_conceder": bool(pode), "excepcional": bool(pode and not membro),
                    "motivo": ("Lista de exclusões: " + (excl.get("descricao") or "")) if excl else
                              "" if pode else "Já tem registro de autorização" if aut else "Conta desabilitada" if not c.get("ativo") else
                              "Fora do grupo de elegibilidade (concessão excepcional desabilitada)"})
    return {"resultados": out, "concessao_excepcional": excepcional, "aviso_fontes": AVISO_FONTES}


def matriz_de_permissoes() -> dict:
    """O que cada perfil profissional pode fazer e o que depende de permissão individual (para consulta na tela)."""
    from . import politica
    return politica.matriz()
