"""Escopo das análises e análise avulsa (migração 0061).

* **Escopo**: cada execução analisa exatamente os artefatos escolhidos e registra, em ``analise_artefatos``, quais
  arquivos e versões foram usados. Sem lista de artefatos, o escopo é o projeto inteiro (comportamento anterior), e
  ele também fica registrado.
* **Análise avulsa**: arquivos sem projeto ficam num AGRUPAMENTO TÉCNICO por usuário (``lotes_avulsos``). O registro
  de ``projetos`` usado como agrupamento não é um projeto: ``ids_avulsos`` serve para tirá-lo de toda lista de projetos,
  e ``pode_ver`` impede que um usuário veja os arquivos avulsos de outro.

Banco ainda no esquema 60 (0061 não aplicada): a análise funciona como antes (projeto inteiro), sem registro de escopo,
e a análise avulsa responde indisponível. A versão do esquema é lida só por ``integracoes.compat.versao_esquema``.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

import yaml
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .integracoes.compat import situacao_origens, versao_esquema
from .integracoes.contratos import IntegracaoErro
from .models import Analise, AnaliseArtefato, Artefato, ArtefatoOrigem, LoteAvulso, Projeto

ESQUEMA_ESCOPO = 61
ROTULO_AVULSA = "Análise avulsa"
INDISPONIVEL = ("Análise avulsa e registro de escopo indisponíveis: o banco está no esquema {v} (migração 0061 não aplicada). "
                "Execute 'python tools/migrar_banco.py --aplicar' com o servidor parado.")


class EscopoErro(ValueError):
    def __init__(self, mensagem: str, status: int = 422):
        super().__init__(mensagem)
        self.status = status


def disponivel(db: Session) -> bool:
    return versao_esquema(db) >= ESQUEMA_ESCOPO


def motivo_indisponivel(db: Session) -> str:
    return INDISPONIVEL.format(v=versao_esquema(db))


# ------------------------------------------------------------------ análise avulsa
def ids_avulsos(db: Session) -> set[int]:
    """Ids de ``projetos`` que são agrupamentos avulsos (nunca listados como projeto)."""
    if not disponivel(db):
        return set()
    return set(db.scalars(select(LoteAvulso.projeto_id)))


def lote_de(db: Session, projeto_id: int) -> LoteAvulso | None:
    if not disponivel(db):
        return None
    return db.scalar(select(LoteAvulso).where(LoteAvulso.projeto_id == projeto_id))


def e_avulso(db: Session, projeto_id: int) -> bool:
    return lote_de(db, projeto_id) is not None


def pode_ver(db: Session, projeto_id: int, usuario: str, administrador: bool = False) -> bool:
    """Projeto comum: todos veem. Agrupamento avulso: só o dono (e o Administrador)."""
    lote = lote_de(db, projeto_id)
    return lote is None or administrador or lote.criado_por == usuario


def lote_do_usuario(db: Session, usuario: str, criar: bool = False) -> Projeto | None:
    """Agrupamento avulso do usuário. ``criar=True`` cria na primeira vez (um por usuário, garantido pelo banco)."""
    if not disponivel(db):
        raise EscopoErro(motivo_indisponivel(db), 503)
    usuario = (usuario or "").strip()[:120]
    if not usuario:
        raise EscopoErro("Usuário não identificado: a análise avulsa pertence a quem a enviou.", 401)
    lote = db.scalar(select(LoteAvulso).where(LoteAvulso.criado_por == usuario))
    if lote is not None:
        return db.get(Projeto, lote.projeto_id)
    if not criar:
        return None
    p = Projeto(nome=f"Arquivos avulsos — {usuario}"[:200], responsavel=usuario, status="novo",
                descricao="Agrupamento técnico dos arquivos de análise avulsa deste usuário. Não é um projeto.")
    db.add(p)
    try:
        db.flush()
        db.add(LoteAvulso(projeto_id=p.id, criado_por=usuario))
        db.flush()
    except IntegrityError:  # outro pedido do mesmo usuário criou o agrupamento ao mesmo tempo
        db.rollback()
        lote = db.scalar(select(LoteAvulso).where(LoteAvulso.criado_por == usuario))
        if lote is None:
            raise
        return db.get(Projeto, lote.projeto_id)
    return p


def nome_exibido(db: Session, projeto: Projeto, avulsos: set[int] | None = None) -> str:
    """Nome para a interface: o agrupamento avulso nunca aparece com nome de projeto."""
    avulsos = ids_avulsos(db) if avulsos is None else avulsos
    return ROTULO_AVULSA if projeto.id in avulsos else projeto.nome


# ------------------------------------------------------------------ versões e origem
def _origem_rastreavel(db: Session) -> bool:
    """Verificação única do esquema (``compat.situacao_origens``) antes de ler a tabela da 0060. Banco sem a tabela ou
    inconsistente: sem origem — a análise tradicional continua, só não há versão/fonte a registrar."""
    try:
        return bool(situacao_origens(db)["origem_rastreavel"])
    except IntegracaoErro:
        return False


def substituidos(db: Session, projeto_id: int) -> dict[int, int]:
    """{artefato com versão mais nova no projeto: artefato que o substituiu} (importação assistida)."""
    if not _origem_rastreavel(db):
        return {}
    origens = list(db.scalars(select(ArtefatoOrigem).where(ArtefatoOrigem.projeto_id == projeto_id)))
    por_id = {o.id: o for o in origens}
    return {por_id[o.versao_anterior_id].artefato_id: o.artefato_id
            for o in origens if o.versao_anterior_id and o.versao_anterior_id in por_id}


def _origens(db: Session, ids: list[int]) -> dict[int, ArtefatoOrigem]:
    if not ids or not _origem_rastreavel(db):
        return {}
    return {o.artefato_id: o for o in db.scalars(select(ArtefatoOrigem).where(ArtefatoOrigem.artefato_id.in_(ids)))}


# ------------------------------------------------------------------ escopo da execução
def resolver(db: Session, projeto: Projeto, artefato_ids: list[int] | None) -> frozenset[int] | None:
    """Valida a seleção e devolve os ids do escopo (um ZIP selecionado leva junto os arquivos que contém).

    ``None`` = projeto inteiro. Lista vazia, id repetido, id inexistente ou de outro projeto: recusado — nunca se analisa
    um conjunto diferente do que o usuário escolheu."""
    if artefato_ids is None:
        return None
    pedidos = list(dict.fromkeys(int(i) for i in artefato_ids))
    if not pedidos:
        raise EscopoErro("Selecione ao menos um arquivo para analisar.")
    do_projeto = {a.id: a for a in db.scalars(select(Artefato).where(Artefato.projeto_id == projeto.id))}
    fora = [i for i in pedidos if i not in do_projeto]
    if fora:
        raise EscopoErro(f"Arquivo(s) fora deste escopo: {fora}. Nada foi analisado.")
    escopo = set(pedidos)
    mudou = True
    while mudou:  # filhos de ZIP (até dois níveis)
        novos = {a.id for a in do_projeto.values() if a.pai_id in escopo} - escopo
        mudou = bool(novos)
        escopo |= novos
    return frozenset(escopo)


SITUACOES_DECLARADAS = {"novo": "Objetos novos", "existente": "Alteração de objetos que já existiam"}
_NOME_OBJETO = re.compile(r'^[\w$#."À-ÿ ]{1,128}$')
_NOME_SCHEMA = re.compile(r"^[A-Za-z][\w$#]{0,127}$")


def declaracao_da_execucao(db: Session, projeto: Projeto, escopo: frozenset[int] | None, dados: dict | None,
                           usuario: str) -> tuple[tuple[str, str], dict] | None:
    """Declaração de escopo do desenvolvimento feita por quem executa a análise (vale só para ESTA execução).

    Serve às regras do Padrão de Nomenclatura, que valem só para objetos novos: sem evidência a aplicabilidade é
    indeterminada. A aplicação NUNCA presume: arquivo sem declaração continua "não declarado". Devolve o texto no formato
    ``nomenclatura_qa`` (lido pelo mesmo leitor do arquivo de declaração) e o registro que fica gravado na execução.
    ``dados``: {"schema_padrao": str, "arquivos": {id: "novo" | "existente"}, "objetos_novos": [..], "objetos_existentes": [..]}."""
    if not dados:
        return None
    if not isinstance(dados, dict):
        raise EscopoErro("Declaração de escopo inválida. Nada foi analisado.")
    arquivos = dados.get("arquivos") or {}
    if not isinstance(arquivos, dict) or len(arquivos) > 2000:
        raise EscopoErro("Declaração de escopo inválida (arquivos). Nada foi analisado.")
    do_projeto = {a.id: a for a in db.scalars(select(Artefato).where(Artefato.projeto_id == projeto.id))}
    por_situacao: dict[str, set[str]] = {"novo": set(), "existente": set()}
    linhas = []
    for chave, situacao in arquivos.items():
        if situacao in (None, "", "nao_declarado"):
            continue
        try:
            aid = int(chave)
        except (TypeError, ValueError):
            raise EscopoErro(f"Declaração de escopo: arquivo inválido ({chave}). Nada foi analisado.") from None
        if situacao not in SITUACOES_DECLARADAS:
            raise EscopoErro(f"Declaração de escopo: situação inválida ({situacao}). Use 'novo' ou 'existente'. Nada foi analisado.")
        if aid not in do_projeto or (escopo is not None and aid not in escopo):
            raise EscopoErro(f"Declaração de escopo: o arquivo {aid} não está entre os arquivos desta análise. Nada foi analisado.")
        familia, mudou = {aid}, True
        while mudou:   # o que vale para um ZIP vale para os arquivos dentro dele
            novos = {a.id for a in do_projeto.values() if a.pai_id in familia} - familia
            mudou = bool(novos)
            familia |= novos
        por_situacao[situacao] |= {do_projeto[i].nome_original.lower() for i in familia}
        linhas.append({"artefato_id": aid, "nome": do_projeto[aid].nome_original, "situacao": situacao})
    conflito = sorted(por_situacao["novo"] & por_situacao["existente"])
    if conflito:
        raise EscopoErro("Declaração de escopo: há arquivos com o mesmo nome declarados como novos e como existentes ("
                         + ", ".join(conflito[:5]) + "). Analise-os em execuções separadas. Nada foi analisado.")

    def nomes(campo: str) -> list[str]:
        bruto = dados.get(campo) or []
        if not isinstance(bruto, list) or len(bruto) > 2000:
            raise EscopoErro(f"Declaração de escopo inválida ({campo}). Nada foi analisado.")
        out = []
        for x in bruto:
            x = str(x).strip()
            if not x:
                continue
            if not _NOME_OBJETO.match(x):
                raise EscopoErro(f"Declaração de escopo: nome de objeto inválido ({x[:60]}). Nada foi analisado.")
            out.append(x.upper())
        return sorted(dict.fromkeys(out))

    novos, existentes = nomes("objetos_novos"), nomes("objetos_existentes")
    ambos = sorted(set(novos) & set(existentes))
    if ambos:
        raise EscopoErro("Declaração de escopo: objeto(s) declarado(s) como novo e como existente: " + ", ".join(ambos[:5]) + ". Nada foi analisado.")
    schema = str(dados.get("schema_padrao") or "").strip().upper()
    if schema and not _NOME_SCHEMA.match(schema):
        raise EscopoErro("Declaração de escopo: schema padrão inválido. Nada foi analisado.")
    if not (linhas or novos or existentes or schema):
        return None
    quem = (usuario or "").strip()[:120] or "usuário não identificado"
    esc = {"artefatos_novos": sorted(por_situacao["novo"]), "artefatos_existentes": sorted(por_situacao["existente"]),
           "objetos_novos": novos, "objetos_existentes": existentes, **({"schema_padrao": schema} if schema else {})}
    texto = yaml.safe_dump({"nomenclatura_qa": {"escopo": esc}}, allow_unicode=True, sort_keys=True)
    registro = {"origem": "declaração feita na execução", "declarado_por": quem,
                "declarado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"), "schema_padrao": schema,
                "arquivos": sorted(linhas, key=lambda x: x["artefato_id"]), "objetos_novos": novos, "objetos_existentes": existentes,
                "nota": "Declaração de quem executou a análise; vale só para esta execução. Arquivo ou objeto sem declaração "
                        "continua com aplicabilidade indeterminada nas regras do Padrão de Nomenclatura."}
    return (f"declaração feita na execução por {quem}", texto), registro


def registrar(db: Session, analise: Analise, artefatos: list[Artefato]) -> int:
    """Grava o escopo efetivamente analisado. Sem a 0061, nada é gravado (a contagem segue em ``analises.resumo``)."""
    if not disponivel(db):
        return 0
    origens = _origens(db, [a.id for a in artefatos] + [a.pai_id for a in artefatos if a.pai_id])
    for a in artefatos:
        o = origens.get(a.id) or origens.get(a.pai_id)
        db.add(AnaliseArtefato(analise_id=analise.id, artefato_id=a.id, pai_id=a.pai_id, nome=a.nome_original[:500],
                               sha256=a.sha256, tipo_detectado=a.tipo_detectado, tamanho_bytes=a.tamanho_bytes or 0,
                               fonte=o.fonte if o else "envio_direto", numero_versao=o.numero_versao if o else None,
                               artefato_criado_em=a.criado_em))
    db.flush()
    return len(artefatos)


def da_analise(db: Session, analise_id: int) -> list[dict] | None:
    """Arquivos registrados da execução; ``None`` quando a análise é anterior ao registro de escopo."""
    if not disponivel(db):
        return None
    linhas = list(db.scalars(select(AnaliseArtefato).where(AnaliseArtefato.analise_id == analise_id)
                             .order_by(AnaliseArtefato.artefato_id)))
    if not linhas:
        return None
    existentes = set(db.scalars(select(Artefato.id).where(Artefato.id.in_([x.artefato_id for x in linhas]))))
    return [{"artefato_id": x.artefato_id, "pai_id": x.pai_id, "nome": x.nome, "sha256": x.sha256, "tipo": x.tipo_detectado,
             "tamanho_bytes": x.tamanho_bytes, "fonte": x.fonte, "versao": x.numero_versao,
             "enviado_em": x.artefato_criado_em.isoformat(timespec="seconds") if x.artefato_criado_em else None,
             "existe": x.artefato_id in existentes} for x in linhas]
