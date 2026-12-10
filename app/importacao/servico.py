"""Serviço da importação assistida por pacote local (0.6.0).

Ciclo: criar_sessao (prévia, nada criado em projetos/artefatos) → decidir / aplicar_sugestoes →
confirmar (uma transação; reutiliza ``ingerir`` do Upload) ou cancelar. ``reconciliar`` roda na
inicialização e corrige o armazenamento após interrupções inesperadas.

Consistência banco × armazenamento na confirmação:
  1. trava a sessão (UPDATE condicional em estado 'em_revisao' — obtém o bloqueio de escrita do SQLite);
  2. grava um DIÁRIO (``_importacoes/<sessao>/confirmacao.json``) com a listagem da pasta do projeto ANTES;
  3. ingere os arquivos (que vão para o armazenamento) e grava origens — tudo na mesma transação;
  4. COMMIT; só então apaga diário e pacote temporário.
  Falha tratada → ROLLBACK + remoção dos arquivos novos + sessão 'falhou'.
  Interrupção (queda de energia, processo morto) → na próxima inicialização ``reconciliar`` lê o diário:
  sessão confirmada ⇒ só limpa; não confirmada ⇒ remove arquivos novos não referenciados no banco.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import unicodedata
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..agents.ingestao import LimiteExcedido, ingerir
from ..config import get_settings
from ..integracoes.compat import situacao_origens, versao_esquema
from ..integracoes.contratos import IntegracaoErro
from ..models import (
    ENTIDADES,
    SITUACOES_BLOQUEADAS,
    Analise,
    Artefato,
    ArtefatoOrigem,
    Importacao,
    ImportacaoItem,
    Projeto,
    agora,
)
from ..storage import get_storage
from .pacote import (
    ItemPacote,
    Limites,
    PacoteErro,
    ler_membro,
    ler_pacote_zip,
    montar_zip_de_pasta,
)

FONTE = "pacote_local"
FONTES_REMOTAS = ("external_origin", "local_dir")
DIR_TEMP = "_importacoes"
# chaves do resumo que pertencem à sessão (não são recalculadas por _resumo)
RESUMO_FIXO = ("origens_remotas", "fontes", "referencias", "simulado", "projeto_external_origin", "vinculo", "finalidades", "fontes_vinculadas")
PRIORIDADE_1 = {"markdown", "sql", "odi_xml"}


class ImportacaoErro(Exception):
    def __init__(self, mensagem: str, status: int = 400):
        super().__init__(mensagem)
        self.status = status


# ------------------------------------------------------------------ disponibilidade
MOTIVO_0060_PENDENTE = "Migração 0060 pendente: rode tools/migrar_banco.py --aplicar (com o servidor parado)."
CONSEQUENCIA = "Nenhuma operação de importação foi executada."


def disponivel(db: Session) -> tuple[bool, str]:
    """A importação grava em ``artefato_origens`` (0060). A verificação do esquema é a ÚNICA de
    ``integracoes.compat.situacao_origens`` (versão **e** existência da tabela):

    * esquema >= 60 com a tabela → disponível;
    * esquema < 60 sem a tabela (nunca migrado) → indisponível, explicando a migração 0060 pendente;
    * inconsistente (versão sem tabela, ou tabela sem versão) → indisponível com o diagnóstico de ``compat``.
    Nada é corrigido automaticamente; todas as rotas que exigem disponibilidade respondem 503."""
    if db.get_bind().dialect.name != "sqlite":
        return False, "Importação nesta versão requer SQLite (PostgreSQL usará migração Alembic)."
    try:
        situacao = situacao_origens(db, CONSEQUENCIA)
    except IntegracaoErro as e:
        return False, str(e)
    if not situacao["origem_rastreavel"]:
        return False, MOTIVO_0060_PENDENTE
    return True, ""


def _exigir_disponivel(db: Session) -> None:
    ok, motivo = disponivel(db)
    if not ok:
        raise ImportacaoErro(motivo, 503)


# ------------------------------------------------------------------ classificação
def prioridade(tipo: str) -> int:
    return 1 if tipo in PRIORIDADE_1 else 3 if tipo == "desconhecido" else 2


def classificar(db: Session, projeto_id: int | None, itens: list[ItemPacote]) -> list[dict]:
    """Aplica as regras de duplicidade/versão (ordem documentada na especificação, seção 4.2)."""
    ultimas: dict[str, ArtefatoOrigem] = {}
    shas_projeto: dict[str, int] = {}
    if projeto_id:
        # as chaves das fontes remotas têm prefixo próprio (external_origin…:, local_dir…:), então a identidade não colide
        sub = (select(ArtefatoOrigem.chave_origem, func.max(ArtefatoOrigem.numero_versao).label("n"))
               .where(ArtefatoOrigem.projeto_id == projeto_id)
               .group_by(ArtefatoOrigem.chave_origem).subquery())
        for o in db.scalars(select(ArtefatoOrigem).join(sub, (ArtefatoOrigem.chave_origem == sub.c.chave_origem)
                                                       & (ArtefatoOrigem.numero_versao == sub.c.n))
                            .where(ArtefatoOrigem.projeto_id == projeto_id)):
            ultimas[o.chave_origem] = o
        for aid, sha in db.execute(select(Artefato.id, Artefato.sha256).where(Artefato.projeto_id == projeto_id)
                                   .order_by(Artefato.id)):
            shas_projeto.setdefault(sha, aid)

    ordem = sorted(itens, key=lambda i: (prioridade(i.tipo) if not i.problema else 4, i.chave, i.indice))
    primeira_por_sha: dict[str, int] = {}
    saida = []
    for it in ordem:
        d = {"item": it, "prioridade": prioridade(it.tipo), "dup_item_indice": None, "dup_artefato": None,
             "origem_anterior": None}
        if it.problema:
            d.update(situacao=it.problema, sugestao="excluir", motivo=it.motivo)
        elif it.sha256 in primeira_por_sha:
            d.update(situacao="duplicado_no_pacote", sugestao="excluir",
                     motivo="mesmo conteúdo (SHA-256) de outro arquivo deste pacote", dup_item_indice=primeira_por_sha[it.sha256])
        elif getattr(it, "versao_externa", None) and it.chave in ultimas:
            o = ultimas[it.chave]
            if o.versao_origem == it.versao_externa or o.sha256 == it.sha256:
                d.update(situacao="ja_importado", sugestao="excluir", origem_anterior=o.id,
                         motivo=f"mesma versão no sistema de origem ({it.versao_externa[:40]}) já importada como versão "
                                f"{o.numero_versao}" if o.versao_origem == it.versao_externa else
                                f"versão externa mudou, mas o conteúdo é idêntico à versão {o.numero_versao} já importada")
            else:
                d.update(situacao="versao_nova", sugestao="incluir", origem_anterior=o.id,
                         motivo=f"mesmo item no sistema de origem com versão diferente ({it.versao_externa[:40]}): entra como "
                                f"versão {o.numero_versao + 1} (a anterior é preservada)")
        elif it.chave in ultimas and ultimas[it.chave].sha256 == it.sha256:
            o = ultimas[it.chave]
            d.update(situacao="ja_importado", sugestao="excluir", origem_anterior=o.id,
                     motivo=f"mesmo caminho e mesmo conteúdo da versão {o.numero_versao} já importada")
        elif it.chave in ultimas:
            o = ultimas[it.chave]
            d.update(situacao="versao_nova", sugestao="incluir", origem_anterior=o.id,
                     motivo=f"mesmo caminho, conteúdo diferente: entra como versão {o.numero_versao + 1} (a anterior é preservada)")
        elif it.sha256 in shas_projeto:
            d.update(situacao="duplicado_no_projeto", sugestao="excluir", dup_artefato=shas_projeto[it.sha256],
                     motivo="o projeto já tem um artefato com o mesmo conteúdo (possível arquivo renomeado ou movido)")
        elif it.tipo == "desconhecido":
            d.update(situacao="nao_suportado", sugestao="excluir",
                     motivo="formato sem extrator; se incluído, o original é preservado como no Upload")
        else:
            d.update(situacao="novo", sugestao="incluir",
                     motivo="prioridade 1 (Markdown, SQL, XML ETL)" if prioridade(it.tipo) == 1 else "formato suportado")
        if it.sha256 and it.sha256 not in primeira_por_sha and d["situacao"] not in SITUACOES_BLOQUEADAS:
            primeira_por_sha[it.sha256] = it.indice
        saida.append(d)
    return saida


# ------------------------------------------------------------------ sessão
def criar_sessao(db: Session, *, nome_projeto: str, conteudo: bytes | None = None, arquivos: list[tuple[str, bytes]] | None = None,
                 pacote_nome: str = "pacote.zip", modo: str = "novo_projeto", projeto_id: int | None = None,
                 entidade: str = "QA Local", responsavel: str = "", descricao: str = "", usuario: str = "",
                 limites: Limites | None = None, fonte: str = FONTE, origens_remotas: dict | None = None,
                 ref_external_origin: str | None = None, link_local_dir: str | None = None, extra_resumo: dict | None = None) -> Importacao:
    """``origens_remotas`` (0.7.0): caminho no pacote → identidade externa (fonte, chave, versão, URL) dos itens
    obtidos do EXTERNAL_ORIGIN/LOCAL_DIRECTORY; o conteúdo segue o mesmo fluxo (prévia, revisão e confirmação) do pacote local."""
    _exigir_disponivel(db)
    if fonte not in (FONTE, *FONTES_REMOTAS):
        raise ImportacaoErro("Fonte inválida.", 422)
    limites = limites or Limites.da_configuracao()
    nome_projeto = (nome_projeto or "").strip()
    if not nome_projeto and modo == "novo_projeto":
        raise ImportacaoErro("Informe o nome do projeto.", 422)
    if entidade not in ENTIDADES:
        raise ImportacaoErro(f"Entidade inválida. Use: {', '.join(ENTIDADES)}", 422)
    if modo not in ("novo_projeto", "projeto_existente"):
        raise ImportacaoErro("Modo inválido.", 422)
    if modo == "projeto_existente":
        p = db.get(Projeto, projeto_id or 0)
        if not p:
            raise ImportacaoErro("Projeto existente não encontrado.", 404)
        nome_projeto = p.nome
    else:
        projeto_id = None
    tipo = "zip"
    if arquivos is not None:
        conteudo, tipo = montar_zip_de_pasta(arquivos, limites), "pasta"
    if not conteudo:
        raise ImportacaoErro("Selecione um pacote (ZIP) ou uma pasta.", 422)
    itens = ler_pacote_zip(conteudo, limites)          # PacoteErro recusa o pacote inteiro
    origens_remotas = {unicodedata.normalize("NFC", k): v for k, v in (origens_remotas or {}).items()}
    _aplicar_origens(itens, origens_remotas)
    classificados = classificar(db, projeto_id, itens)

    st = get_storage()
    rel = f"{DIR_TEMP}/s{uuid.uuid4().hex}/pacote.zip"
    st.salvar_derivado(rel, conteudo)
    try:
        sess = Importacao(modo=modo, projeto_id=projeto_id, nome_projeto=nome_projeto, entidade=entidade,
                          responsavel=responsavel, descricao=descricao, fonte=fonte, estado="em_revisao",
                          pacote_nome=pacote_nome[:500], pacote_tipo=tipo, pacote_sha256=hashlib.sha256(conteudo).hexdigest(),
                          pacote_tamanho=len(conteudo), pacote_caminho=rel, criado_por=usuario,
                          ref_external_origin=(ref_external_origin or None) and ref_external_origin[:100], link_local_dir=(link_local_dir or None) and link_local_dir[:2000],
                          resumo={**(extra_resumo or {}), **({"origens_remotas": origens_remotas} if origens_remotas else {})})
        db.add(sess)
        db.flush()
        por_indice: dict[int, ImportacaoItem] = {}
        for d in classificados:
            it: ItemPacote = d["item"]
            reg = ImportacaoItem(importacao_id=sess.id, caminho_origem=it.caminho, chave_origem=it.chave, nome=it.nome,
                                 pasta_origem=it.pasta, indice_pacote=it.indice, extensao=_ext(it.nome), tamanho_bytes=it.tamanho,
                                 sha256=it.sha256, modificado_em_origem=it.modificado, tipo_detectado=it.tipo,
                                 confianca_deteccao=it.confianca, prioridade=d["prioridade"], situacao=d["situacao"],
                                 duplicado_de_item_id=por_indice[d["dup_item_indice"]].id if d["dup_item_indice"] is not None else None,
                                 duplicado_de_artefato_id=d["dup_artefato"], origem_anterior_id=d["origem_anterior"],
                                 sugestao=d["sugestao"], motivo_sugestao=d["motivo"][:500], decisao="pendente")
            db.add(reg)
            db.flush()
            por_indice[it.indice] = reg
        db.expire(sess, ["itens"])
        sess.resumo = _resumo(db, sess)
        db.commit()
        return sess
    except Exception:
        db.rollback()
        st.remover(rel)
        raise


def _aplicar_origens(itens: list[ItemPacote], origens: dict) -> None:
    """Substitui a identidade por caminho pela identidade externa (itens vindos do EXTERNAL_ORIGIN/LOCAL_DIRECTORY)."""
    if not origens:
        return
    por_chave = {k.lower(): v for k, v in origens.items()}
    for it in itens:
        o = origens.get(it.caminho) or por_chave.get(it.chave)
        if o:
            it.chave = o["chave_origem"]
            it.versao_externa = o.get("versao_externa") or None
            it.fonte_origem = o["fonte"]


def _origem_do_item(sess: Importacao, it: ImportacaoItem) -> dict:
    for o in ((sess.resumo or {}).get("origens_remotas") or {}).values():
        if o.get("chave_origem") == it.chave_origem:
            return o
    return {}


def _ext(nome: str) -> str:
    return ("." + nome.rsplit(".", 1)[-1].lower())[:20] if "." in nome else ""


def _avisos(db: Session, sess: Importacao) -> list[str]:
    av = []
    ant = db.scalar(select(Importacao).where(Importacao.pacote_sha256 == sess.pacote_sha256, Importacao.estado == "confirmada",
                                             Importacao.id != sess.id).order_by(Importacao.id.desc()))
    if ant:
        av.append(f"Este mesmo pacote já foi confirmado na importação #{ant.id}.")
    if sess.modo == "novo_projeto" and db.scalar(select(Projeto.id).where(func.lower(Projeto.nome) == sess.nome_projeto.lower())):
        av.append("Já existe um projeto com este nome: considere o modo 'projeto existente' para registrar novas versões.")
    if sess.modo == "projeto_existente" and sess.itens:
        dup = sum(1 for i in sess.itens if i.situacao == "duplicado_no_projeto")
        if dup and not any(i.situacao in ("ja_importado", "versao_nova") for i in sess.itens):
            av.append("Nenhum caminho coincide com importações anteriores, mas há conteúdos iguais: a estrutura de pastas "
                      "pode ter mudado (arquivos movidos ou renomeados não são reconhecidos como versão).")
    return av


def _resumo(db: Session, sess: Importacao) -> dict:
    itens = sess.itens
    cont = lambda attr: {k: sum(1 for i in itens if getattr(i, attr) == k) for k in sorted({getattr(i, attr) for i in itens})}
    fixo = {k: v for k, v in (sess.resumo or {}).items() if k in RESUMO_FIXO}
    return {**fixo, "itens": len(itens), "por_situacao": cont("situacao"), "por_tipo": cont("tipo_detectado"),
            "por_decisao": cont("decisao"), "avisos": _avisos(db, sess)}


def obter(db: Session, sessao_id: int) -> Importacao:
    sess = db.get(Importacao, sessao_id)
    if not sess:
        raise ImportacaoErro("Importação não encontrada.", 404)
    return sess


def _aberta(sess: Importacao) -> None:
    if sess.estado != "em_revisao":
        raise ImportacaoErro(f"Importação já está '{sess.estado}'.", 409)


def decidir(db: Session, sessao_id: int, decisoes: list[dict], usuario: str = "") -> Importacao:
    _exigir_disponivel(db)
    sess = obter(db, sessao_id)
    _aberta(sess)
    itens = {i.id: i for i in sess.itens}
    for d in decisoes:
        it = itens.get(int(d.get("item_id", 0)))
        dec = d.get("decisao")
        if not it:
            raise ImportacaoErro(f"Item {d.get('item_id')} não pertence a esta importação.", 422)
        if dec not in ("incluir", "excluir", "pendente"):
            raise ImportacaoErro("Decisão inválida.", 422)
        if dec == "incluir" and it.situacao in SITUACOES_BLOQUEADAS:
            raise ImportacaoErro(f"'{it.caminho_origem}' não pode ser incluído ({it.situacao}).", 422)
        it.decisao, it.motivo_decisao = dec, str(d.get("motivo", ""))[:500]
        it.decidido_por, it.decidido_em = usuario, agora()
    sess.resumo = _resumo(db, sess)
    db.commit()
    return sess


def aplicar_sugestoes(db: Session, sessao_id: int, usuario: str = "") -> Importacao:
    sess = obter(db, sessao_id)
    return decidir(db, sessao_id, [{"item_id": i.id, "decisao": i.sugestao, "motivo": "sugestão aceita"}
                                   for i in sess.itens if i.decisao == "pendente"], usuario)


def cancelar(db: Session, sessao_id: int, usuario: str = "") -> Importacao:
    sess = obter(db, sessao_id)
    _aberta(sess)
    _encerrar(db, sess, "cancelada")
    return sess


def _encerrar(db: Session, sess: Importacao, estado: str, motivo: str = "") -> None:
    rel = sess.pacote_caminho
    sess.estado, sess.encerrado_em, sess.pacote_caminho = estado, agora(), None
    if motivo:
        sess.resumo = {**(sess.resumo or {}), "falha": motivo[:2000]}
    db.commit()
    _remover_temp(rel)


def _remover_temp(rel: str | None) -> None:
    if not rel:
        return
    pasta = (get_storage().raiz / rel).parent
    if pasta.name.startswith("s") and pasta.parent.name == DIR_TEMP:
        shutil.rmtree(pasta, ignore_errors=True)


# ------------------------------------------------------------------ confirmação
def _listar(raiz: Path, pasta_rel: str) -> set[str]:
    base = raiz / pasta_rel
    if not base.exists():
        return set()
    return {p.relative_to(raiz).as_posix() for p in base.rglob("*") if p.is_file()}


def _referenciados(db: Session, projeto_id: int | None) -> set[str]:
    if not projeto_id:
        return set()
    refs = set(db.scalars(select(Artefato.caminho_relativo).where(Artefato.projeto_id == projeto_id)))
    for resumo in db.scalars(select(Analise.resumo).where(Analise.projeto_id == projeto_id)):
        c = ((resumo or {}).get("docx") or {}).get("caminho")
        if c:
            refs.add(c)
    return refs


def _limpar_novos(db: Session, diario: dict) -> list[str]:
    """Remove arquivos criados na pasta do projeto durante uma confirmação que NÃO foi gravada no banco."""
    raiz = get_storage().raiz
    pasta = diario["projeto_dir"]
    projeto_id = int(pasta.split("_", 1)[1])
    projeto_existe = db.get(Projeto, projeto_id) is not None
    referenciados = _referenciados(db, projeto_id) if projeto_existe else set()
    removidos = []
    for rel in sorted(_listar(raiz, pasta) - set(diario.get("antes", []))):
        if rel in referenciados:
            continue
        (raiz / rel).unlink(missing_ok=True)
        removidos.append(rel)
    base = raiz / pasta
    if base.exists():
        for d in sorted((p for p in base.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
            try:
                d.rmdir()
            except OSError:
                pass
        if not projeto_existe:
            try:
                base.rmdir()
            except OSError:
                pass
    return removidos


def _gravar_json(caminho: Path, dados: dict) -> None:
    tmp = caminho.with_suffix(".tmp")
    tmp.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
    with open(tmp, "rb+") as f:
        os.fsync(f.fileno())
    os.replace(tmp, caminho)


def _revalidar_origens_remotas(sess: Importacao, incluidos: list, usuario: str, db: Session | None = None) -> None:
    """Revalida na ORIGEM, antes da trava e de qualquer gravação, cada item remoto marcado para importar:

    * EXTERNAL_ORIGIN (v0.8.0): projeto aprovado, categoria, criação no período aprovado e In Progress (ou, na regra 2026-12-04.1,
      vínculo ATIVO da demanda com o projeto de destino), fora de Pausado/Dependência, Team/Equipe, exclusões; anexo ainda na issue;
    * LOCAL_DIRECTORY (v0.8.0, evolução Projetos): permissão (o item continua acessível), LOCALIZAÇÃO (continua dentro da pasta
      descoberta) e VERSÃO (eTag igual ao baixado para a revisão);
    * vínculo projeto EXTERNAL_ORIGIN → pasta (fluxo "Conectar ao EXTERNAL_ORIGIN"): o projeto continua aprovado e o vínculo continua válido,
      não ambíguo e apontando a MESMA pasta.

    Qualquer item inválido recusa a confirmação inteira (403); sem conseguir revalidar, também nada é gravado (503)."""
    origens = [o for o in (_origem_do_item(sess, it) for it in incluidos) if o.get("fonte") in ("external_origin", "local_dir")]
    external_origin = [o for o in origens if o["fonte"] == "external_origin"]
    sp = [o for o in origens if o["fonte"] == "local_dir"]
    if not (external_origin or sp):
        return
    falhas: list[dict] = []
    try:
        if external_origin:
            from ..integracoes.external_origin.descoberta import revalidar_origens   # import tardio: a importação local não depende do EXTERNAL_ORIGIN
            vinculo_ativo = None      # regra 2026-12-04.1 (6b): o vínculo da demanda tem de continuar ativo NESTE projeto
            if db is not None and sess.modo == "projeto_existente" and sess.projeto_id:
                from .. import fontes
                destino = sess.projeto_id
                vinculo_ativo = lambda pid, iid: pid == destino and fontes.vinculo_external_origin_ativo(db, pid, iid)   # noqa: E731
            falhas += revalidar_origens(external_origin, usuario=usuario, vinculo_ativo=vinculo_ativo)
        vinculos = {(o.get("vinculo") or {}).get("projeto_id"): o["vinculo"] for o in sp if (o.get("vinculo") or {}).get("projeto_id")}
        if vinculos:
            from ..integracoes.external_origin.vinculo import revalidar as revalidar_vinculo
            for pid, v in vinculos.items():
                motivo = revalidar_vinculo(pid, v.get("assinatura") or "", usuario=usuario)
                if motivo:
                    falhas.append({"caminho": f"vínculo do projeto {v.get('projeto_chave') or pid}", "motivo": motivo})
        if sp:
            from ..integracoes.local_dir.descoberta import revalidar_origens as revalidar_local_dir
            falhas += revalidar_local_dir(sp, usuario=usuario)
    except IntegracaoErro as e:
        raise ImportacaoErro(f"Não foi possível revalidar os itens remotos na origem ({e}); nada foi gravado.", 503) from e
    if falhas:
        raise ImportacaoErro("Itens remotos deixaram de atender às condições verificadas na descoberta; nada foi gravado. "
                             + " | ".join(f"{f['caminho']}: {f['motivo']}" for f in falhas[:5])
                             + " Exclua esses itens da seleção ou descubra novamente.", 403)


def confirmar(db: Session, sessao_id: int, usuario: str = "", *, _falhar_no_item: int | None = None,
              _interromper_apos_item: int | None = None, antes_do_commit=None) -> Importacao:
    """Cria o projeto (se novo) e os artefatos incluídos, com origem e versão. Tudo ou nada.

    ``antes_do_commit(db, sessao, projeto)`` (MVP 1.1) roda DENTRO da mesma transação, depois dos artefatos e antes do
    COMMIT — é onde as fontes escolhidas na confirmação são vinculadas ao projeto. Se ele falhar, nada é gravado.

    ``_falhar_no_item`` simula uma exceção tratada; ``_interromper_apos_item`` simula a queda do processo
    (levanta SystemExit sem limpar nada) — usados só nos testes.
    """
    _exigir_disponivel(db)
    sess = obter(db, sessao_id)
    _aberta(sess)
    incluidos = sorted((i for i in sess.itens if i.decisao == "incluir"), key=lambda i: i.indice_pacote)
    if any(i.decisao == "pendente" for i in sess.itens):
        raise ImportacaoErro("Há itens pendentes de decisão.", 422)
    if not incluidos:
        raise ImportacaoErro("Nenhum item marcado para importar.", 422)
    if sess.modo == "projeto_existente" and not (sess.projeto_id and db.get(Projeto, sess.projeto_id)):
        raise ImportacaoErro("O projeto de destino não existe mais.", 409)
    _revalidar_origens_remotas(sess, incluidos, usuario, db)     # v0.8.0: escopo EXTERNAL_ORIGIN revalidado na origem, antes de gravar

    # (1) trava: só uma confirmação passa (UPDATE condicional obtém o bloqueio de escrita do SQLite)
    r = db.execute(update(Importacao).where(Importacao.id == sess.id, Importacao.estado == "em_revisao")
                   .values(atualizado_em=agora()).execution_options(synchronize_session=False))
    if r.rowcount != 1:
        db.rollback()
        raise ImportacaoErro("Importação já foi confirmada ou encerrada.", 409)

    st = get_storage()
    try:
        conteudo = st.ler(sess.pacote_caminho)
    except Exception as e:
        db.rollback()
        raise ImportacaoErro(f"Pacote temporário indisponível ({e}). Envie o pacote novamente.", 409) from e
    if hashlib.sha256(conteudo).hexdigest() != sess.pacote_sha256:
        db.rollback()
        raise ImportacaoErro("Pacote temporário alterado desde a prévia (SHA-256 diferente).", 409)

    # reclassifica os incluídos no estado ATUAL do banco (outra sessão pode ter importado o mesmo arquivo)
    itens_atuais = ler_pacote_zip(conteudo, Limites.da_configuracao())
    _aplicar_origens(itens_atuais, (sess.resumo or {}).get("origens_remotas") or {})
    atual = {d["item"].indice: d for d in classificar(db, sess.projeto_id, itens_atuais)}
    mudou = [i.caminho_origem for i in incluidos if atual.get(i.indice_pacote, {}).get("situacao") != i.situacao]
    if mudou:
        db.rollback()
        raise ImportacaoErro("A situação de alguns arquivos mudou desde a prévia (ex.: importados por outra sessão): "
                             + ", ".join(mudou[:5]) + ". Atualize a prévia.", 409)

    if sess.modo == "novo_projeto":
        projeto = Projeto(nome=sess.nome_projeto, entidade=sess.entidade, responsavel=sess.responsavel, descricao=sess.descricao)
        db.add(projeto)
        db.flush()
        projeto_novo = True
    else:
        projeto = db.get(Projeto, sess.projeto_id)
        projeto_novo = False
    sess.projeto_id = projeto.id
    db.flush()

    # (2) diário ANTES de qualquer arquivo novo no armazenamento
    pasta_proj = f"projeto_{projeto.id}"
    diario = {"sessao": sess.id, "projeto_dir": pasta_proj, "projeto_novo": projeto_novo,
              "antes": sorted(_listar(st.raiz, pasta_proj)), "iniciado_em": agora().isoformat()}
    caminho_diario = (st.raiz / sess.pacote_caminho).parent / "confirmacao.json"
    _gravar_json(caminho_diario, diario)

    try:
        limite = get_settings().max_upload_mb * 1024 * 1024
        for n, it in enumerate(incluidos, start=1):
            if _falhar_no_item == n:
                raise RuntimeError("Falha simulada durante a confirmação.")
            dados = ler_membro(conteudo, it.indice_pacote, limite + 1)
            if hashlib.sha256(dados).hexdigest() != it.sha256:
                raise ImportacaoErro(f"Conteúdo de '{it.caminho_origem}' difere da prévia.", 409)
            criados = ingerir(db, projeto, it.nome, dados)          # mesmo caminho do Upload (7 agentes inalterados)
            topo = criados[0]
            db.flush()
            remota = _origem_do_item(sess, it)
            if remota.get("finalidades"):                          # v0.8.0: só metadado; agentes e achados inalterados
                topo.metadados = {**(topo.metadados or {}), "finalidades": list(remota["finalidades"])}
            fonte_item = remota.get("fonte") or FONTE
            ult = db.scalar(select(ArtefatoOrigem).where(ArtefatoOrigem.projeto_id == projeto.id, ArtefatoOrigem.fonte == fonte_item,
                                                         ArtefatoOrigem.chave_origem == it.chave_origem)
                            .order_by(ArtefatoOrigem.numero_versao.desc()).limit(1))
            origem = ArtefatoOrigem(artefato_id=topo.id, projeto_id=projeto.id, importacao_id=sess.id, importacao_item_id=it.id,
                                    fonte=fonte_item, chave_origem=it.chave_origem,
                                    caminho_origem=(remota.get("caminho_externo") or it.caminho_origem)[:1000],
                                    url_origem=(remota.get("url_web") or None) and remota["url_web"][:2000],
                                    versao_origem=(remota.get("versao_externa") or it.sha256)[:200],
                                    numero_versao=(ult.numero_versao + 1) if ult else 1,
                                    versao_anterior_id=ult.id if ult else None, sha256=it.sha256, tamanho_bytes=it.tamanho_bytes,
                                    modificado_em_origem=_data(remota.get("modificado_em")) or it.modificado_em_origem,
                                    obtido_por=usuario)
            db.add(origem)
            db.flush()
            it.resultado, it.artefato_id = "importado", topo.id
            it.mensagem = f"versão {origem.numero_versao}" + (f"; {len(criados) - 1} arquivo(s) extraído(s) do ZIP" if len(criados) > 1 else "")
            if _interromper_apos_item == n:
                raise SystemExit("Interrupção simulada (processo encerrado).")
        for it in sess.itens:
            if it.decisao != "incluir":
                it.resultado = "ignorado"
        if antes_do_commit is not None:
            antes_do_commit(db, sess, projeto)
        sess.estado, sess.confirmado_por, sess.confirmado_em = "confirmada", usuario, agora()
        sess.resumo = _resumo(db, sess)
        db.commit()
    except SystemExit:
        raise                      # simula queda: nada é limpo aqui; reconciliar() trata na próxima inicialização
    except LimiteExcedido as e:
        _falhou(db, sess.id, caminho_diario, diario, str(e))
        raise ImportacaoErro(str(e), 413) from e
    except Exception as e:
        _falhou(db, sess.id, caminho_diario, diario, str(e))
        raise ImportacaoErro(f"Falha na confirmação; nada foi gravado: {e}", getattr(e, "status", 500)) from e

    # (4) após o COMMIT: limpeza do diário e do pacote temporário
    caminho_diario.unlink(missing_ok=True)
    rel = sess.pacote_caminho
    sess.pacote_caminho = None
    db.commit()
    _remover_temp(rel)
    return sess


def _data(valor):
    if not valor:
        return None
    try:
        d = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except ValueError:
        try:
            d = datetime.strptime(str(valor)[:19], "%Y-%m-%dT%H:%M:%S")
        except ValueError:
            return None
    return d.astimezone(timezone.utc).replace(tzinfo=None) if d.tzinfo else d


def _falhou(db: Session, sessao_id: int, caminho_diario: Path, diario: dict, motivo: str) -> None:
    db.rollback()
    _limpar_novos(db, diario)
    caminho_diario.unlink(missing_ok=True)
    sess = db.get(Importacao, sessao_id)
    if sess and sess.estado == "em_revisao":
        _encerrar(db, sess, "falhou", motivo)


# ------------------------------------------------------------------ reconciliação (inicialização)
def reconciliar(db: Session) -> dict:
    """Corrige o armazenamento após interrupções e expira sessões antigas. Idempotente."""
    rel = {"diarios": 0, "arquivos_removidos": [], "temporarios_removidos": 0, "expiradas": 0}
    ok, _ = disponivel(db)
    if not ok:
        return rel
    raiz = get_storage().raiz / DIR_TEMP
    if raiz.exists():
        for diario_p in raiz.glob("*/confirmacao.json"):
            diario = json.loads(diario_p.read_text(encoding="utf-8"))
            sess = db.get(Importacao, int(diario["sessao"]))
            if not (sess and sess.estado == "confirmada"):
                rel["arquivos_removidos"] += _limpar_novos(db, diario)
            diario_p.unlink(missing_ok=True)
            rel["diarios"] += 1
        abertas = {Path(c).parent.name for c in db.scalars(select(Importacao.pacote_caminho).where(
            Importacao.estado == "em_revisao", Importacao.pacote_caminho.is_not(None)))}
        for pasta in raiz.iterdir():
            if pasta.is_dir() and pasta.name not in abertas:
                shutil.rmtree(pasta, ignore_errors=True)
                rel["temporarios_removidos"] += 1
        for sess in db.scalars(select(Importacao).where(Importacao.estado != "em_revisao", Importacao.pacote_caminho.is_not(None))):
            sess.pacote_caminho = None
        db.commit()
    limite = agora() - timedelta(days=get_settings().importacao_dias_expiracao)
    for sess in list(db.scalars(select(Importacao).where(Importacao.estado == "em_revisao", Importacao.criado_em < limite))):
        _encerrar(db, sess, "expirada")
        rel["expiradas"] += 1
    return rel


def sessao_dict(sess: Importacao, com_itens: bool = True) -> dict:
    d = {k: getattr(sess, k) for k in ("id", "modo", "projeto_id", "nome_projeto", "entidade", "responsavel", "descricao", "fonte",
                                       "estado", "pacote_nome", "pacote_tipo", "pacote_sha256", "pacote_tamanho", "resumo",
                                       "criado_por", "confirmado_por")}
    for k in ("criado_em", "confirmado_em", "encerrado_em"):
        v = getattr(sess, k)
        d[k] = v.isoformat() if v else None
    for k in ("ref_external_origin", "link_local_dir"):
        d[k] = getattr(sess, k)
    if com_itens:
        remotas = {o.get("chave_origem"): o for o in ((sess.resumo or {}).get("origens_remotas") or {}).values()}
        d["itens"] = [{**{k: getattr(i, k) for k in ("id", "caminho_origem", "nome", "pasta_origem", "extensao", "tamanho_bytes",
                                                       "sha256", "tipo_detectado", "confianca_deteccao", "prioridade", "situacao",
                                                       "duplicado_de_item_id", "duplicado_de_artefato_id", "origem_anterior_id",
                                                       "sugestao", "motivo_sugestao", "decisao", "motivo_decisao", "resultado",
                                                       "artefato_id", "mensagem")},
                       "origem_remota": {k: remotas[i.chave_origem].get(k) for k in ("fonte", "url_web", "versao_externa",
                                                                                    "correspondencia", "simulado", "finalidades",
                                                                                    "caminho_externo", "vinculo")}
                       if i.chave_origem in remotas else None} for i in sess.itens]
    return d


__all__ = [
    "ImportacaoErro",
    "Limites",
    "PacoteErro",
    "aplicar_sugestoes",
    "cancelar",
    "classificar",
    "confirmar",
    "criar_sessao",
    "decidir",
    "disponivel",
    "obter",
    "reconciliar",
    "versao_esquema",  # reexportada de integracoes.compat (usada por /api/importacoes/situacao)
    "sessao_dict",
]
