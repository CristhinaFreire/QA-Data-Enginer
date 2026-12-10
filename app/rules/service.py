"""Gestão de Padrões Técnicos: ciclo de vida, versionamento e governança das regras.

Invariantes de governança (garantidas aqui, não na interface):
  1. Toda regra nasce como "proposta" — criação manual, importação YAML ou Descoberta.
  2. "aprovada" só por transição explícita, a partir de "em_revisao", com responsável e justificativa.
  3. Editar o conteúdo de uma regra aprovada gera nova versão e a devolve para "em_revisao".
  4. Toda alteração gera um snapshot imutável em regras_versoes.
  5. A sincronização do catálogo nunca altera nem aprova regra existente: diferenças viram
     "revisão proposta" (evento em regras_versoes), que só um humano aceita ou rejeita.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import yaml
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..models import CATEGORIAS_REGRA, SEVERIDADES, STATUS_REGRA, Regra, RegraVersao, agora
from .engine import validar_verificacao

CATALOGO_INICIAL = Path(__file__).parent / "catalogo" / "regras_iniciais.yaml"
CAMPOS_CONTEUDO = ["titulo", "descricao", "categoria", "severidade", "justificativa", "evidencias",
                   "exemplo_conforme", "exemplo_nao_conforme", "verificacao"]
TRANSICOES = {
    "proposta": {"em_revisao", "descontinuada"},
    "em_revisao": {"aprovada", "proposta", "descontinuada"},
    "aprovada": {"em_revisao", "descontinuada"},
    "descontinuada": {"proposta"},
}


class RegraErro(ValueError):
    pass


class VersaoDesatualizada(RegraErro):
    """A operação foi preparada sobre uma versão da regra que já não é a atual. Nada é gravado."""
    def __init__(self, mensagem: str, versao_base: int, versao_atual: int):
        super().__init__(mensagem)
        self.versao_base, self.versao_atual = versao_base, versao_atual


def travar_versao(db: Session, r: Regra, versao_esperada: int) -> bool:
    """Confirma, de forma ATÔMICA no banco, que a regra ainda está na versão esperada, e segura a escrita até o fim da
    transação. Dois responsáveis decidindo ao mesmo tempo: o segundo espera o primeiro gravar e então recebe ``False``
    (a versão mudou) — nunca sobrescreve em silêncio. Recarrega ``r`` do banco."""
    ok = db.execute(update(Regra).where(Regra.id == r.id, Regra.versao == versao_esperada)
                    .values(versao=Regra.versao, atualizado_em=Regra.atualizado_em).execution_options(synchronize_session=False)).rowcount == 1
    db.refresh(r)
    return ok


def snapshot(r: Regra) -> dict:
    return {
        "codigo": r.codigo, "titulo": r.titulo, "descricao": r.descricao, "categoria": r.categoria,
        "status": r.status, "severidade": r.severidade, "justificativa": r.justificativa,
        "evidencias": r.evidencias, "exemplo_conforme": r.exemplo_conforme,
        "exemplo_nao_conforme": r.exemplo_nao_conforme, "verificacao": r.verificacao, "ativa": r.ativa,
        "versao": r.versao, "responsavel_aprovacao": r.responsavel_aprovacao,
        "aprovado_em": r.aprovado_em.isoformat() if r.aprovado_em else None, "origem": r.origem,
    }


def _registrar(db: Session, r: Regra, evento: str, usuario: str, motivo: str = "") -> None:
    db.add(RegraVersao(regra_id=r.id, versao=r.versao, evento=evento, snapshot=snapshot(r),
                       alterado_por=usuario, motivo=motivo))


def _validar_campos(dados: dict) -> dict:
    out = {k: dados[k] for k in CAMPOS_CONTEUDO if k in dados and dados[k] is not None}
    if "categoria" in out and out["categoria"] not in CATEGORIAS_REGRA:
        raise RegraErro(f"Categoria inválida. Use: {', '.join(CATEGORIAS_REGRA)}")
    if "severidade" in out and out["severidade"] not in SEVERIDADES:
        raise RegraErro(f"Severidade inválida. Use: {', '.join(SEVERIDADES)}")
    if "verificacao" in out:
        try:
            out["verificacao"] = validar_verificacao(out["verificacao"])
        except ValueError as e:
            raise RegraErro(str(e)) from e
    for k in ("titulo",):
        if k in out and not str(out[k]).strip():
            raise RegraErro("Título é obrigatório.")
    return out


def criar_regra(db: Session, dados: dict, usuario: str, origem: str = "manual") -> Regra:
    codigo = (dados.get("codigo") or "").strip().upper()
    if not codigo:
        raise RegraErro("Código é obrigatório.")
    if db.scalar(select(Regra.id).where(Regra.codigo == codigo)):
        raise RegraErro(f"Já existe regra com o código {codigo}.")
    campos = _validar_campos(dados)
    for obrig in ("titulo", "categoria", "verificacao"):
        if obrig not in campos:
            raise RegraErro(f"Campo obrigatório ausente: {obrig}")
    r = Regra(codigo=codigo, status="proposta", ativa=bool(dados.get("ativa", True)), versao=1,
              origem=origem, criado_por=usuario, **campos)
    db.add(r)
    db.flush()
    _registrar(db, r, "criacao", usuario, dados.get("motivo") or f"Criada ({origem})")
    return r


def editar_regra(db: Session, r: Regra, dados: dict, usuario: str, motivo: str = "") -> Regra:
    campos = _validar_campos(dados)
    mudou = {k: v for k, v in campos.items() if getattr(r, k) != v}
    if not mudou:
        return r
    for k, v in mudou.items():
        setattr(r, k, v)
    r.versao += 1
    obs = motivo or "Edição de conteúdo"
    if r.status == "aprovada":
        r.status = "em_revisao"
        r.responsavel_aprovacao = ""
        r.aprovado_em = None
        obs += " — regra aprovada alterada: retornou para revisão"
    r.atualizado_em = agora()
    _registrar(db, r, "edicao", usuario, obs)
    return r


def mudar_status(db: Session, r: Regra, novo: str, usuario: str, responsavel: str = "", motivo: str = "") -> Regra:
    if novo not in STATUS_REGRA:
        raise RegraErro(f"Status inválido: {novo}")
    if novo == r.status:
        return r
    if novo not in TRANSICOES[r.status]:
        raise RegraErro(f"Transição não permitida: {r.status} → {novo}. Permitidas: {', '.join(sorted(TRANSICOES[r.status])) or 'nenhuma'}")
    if novo == "aprovada":
        if not responsavel.strip():
            raise RegraErro("Aprovação exige identificação do responsável pela aprovação.")
        if not motivo.strip():
            raise RegraErro("Aprovação exige registro da justificativa/ata da decisão.")
        r.responsavel_aprovacao = responsavel.strip()
        r.aprovado_em = agora()
    elif r.status == "aprovada":
        r.responsavel_aprovacao = ""
        r.aprovado_em = None
    anterior = r.status
    r.status = novo
    r.atualizado_em = agora()
    _registrar(db, r, "status", usuario, f"{anterior} → {novo}" + (f": {motivo}" if motivo else ""))
    return r


def definir_ativacao(db: Session, r: Regra, ativa: bool, usuario: str, motivo: str = "") -> Regra:
    if r.ativa == ativa:
        return r
    r.ativa = ativa
    r.atualizado_em = agora()
    _registrar(db, r, "ativacao", usuario, ("Ativada" if ativa else "Desativada") + (f": {motivo}" if motivo else ""))
    return r


def importar_yaml(db: Session, texto: str, usuario: str, origem: str = "importacao") -> dict:
    try:
        doc = yaml.safe_load(texto) or {}
    except yaml.YAMLError as e:
        raise RegraErro(f"YAML inválido: {e}") from e
    itens = doc.get("regras") if isinstance(doc, dict) else doc
    if not isinstance(itens, list):
        raise RegraErro("O YAML deve conter uma lista 'regras'.")
    criadas, ignoradas, erros = [], [], []
    for item in itens:
        if not isinstance(item, dict):
            continue
        cod = str(item.get("codigo", "")).upper()
        if db.scalar(select(Regra.id).where(Regra.codigo == cod)):
            ignoradas.append(cod)
            continue
        try:
            with db.begin_nested():
                criadas.append(criar_regra(db, item, usuario, origem=origem).codigo)
        except RegraErro as e:
            erros.append({"codigo": cod, "erro": str(e)})
    return {"criadas": criadas, "ignoradas_ja_existentes": ignoradas, "erros": erros,
            "observacao": "Regras importadas entram sempre como 'proposta', independentemente do status no arquivo."}


def exportar_yaml(regras: list[Regra]) -> str:
    doc = {"exportado_em": agora().isoformat(timespec="seconds"),
           "aviso": "Somente regras com status 'aprovada' representam padrões oficiais.",
           "regras": [{k: v for k, v in snapshot(r).items() if v not in (None, "")} for r in regras]}
    return yaml.safe_dump(doc, allow_unicode=True, sort_keys=False, width=120)


# ---------------------------------------------------------------- revisões propostas e vínculos de fonte
# Extensão mínima sobre regras_versoes (sem mudar o esquema do banco):
#   revisao_proposta  -> snapshot {"revisao": hash, "conteudo": {...}, "fonte": {...}}   (versão da regra não muda)
#   revisao_aceita / revisao_rejeitada -> snapshot {"revisao": hash}
#   vinculo_fonte     -> snapshot {"fonte": {...}, "relacao": ..., "nota": ...}
EV_REVISAO, EV_ACEITA, EV_REJEITADA, EV_VINCULO = "revisao_proposta", "revisao_aceita", "revisao_rejeitada", "vinculo_fonte"
CHAVES_DOCUMENTAIS = {"fonte", "pendencias"}


def canonica(verificacao: dict | None) -> str:
    """Forma comparável do critério (sem metadados documentais) para reconhecer regras equivalentes."""
    return json.dumps({k: v for k, v in (verificacao or {}).items() if k not in CHAVES_DOCUMENTAIS},
                      sort_keys=True, ensure_ascii=False)


def _hash_conteudo(conteudo: dict) -> str:
    return hashlib.sha256(json.dumps(conteudo, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]


def _eventos(db: Session, r: Regra, evento: str) -> list[RegraVersao]:
    return list(db.scalars(select(RegraVersao).where(RegraVersao.regra_id == r.id, RegraVersao.evento == evento)
                           .order_by(RegraVersao.id)))


def revisoes(db: Session, r: Regra) -> list[dict]:
    decisoes = {v.snapshot.get("revisao"): v for ev in (EV_ACEITA, EV_REJEITADA) for v in _eventos(db, r, ev)}
    out = []
    for v in _eventos(db, r, EV_REVISAO):
        h = v.snapshot.get("revisao")
        d = decisoes.get(h)
        out.append({"id": h, "evento_id": v.id, "estado": "pendente" if d is None else ("aceita" if d.evento == EV_ACEITA else "rejeitada"),
                    "conteudo": v.snapshot.get("conteudo", {}), "fonte": v.snapshot.get("fonte"),
                    "diferencas": v.snapshot.get("diferencas", []), "motivo": v.motivo, "proposta_por": v.alterado_por,
                    "versao_base": v.versao, "criado_em": v.criado_em,
                    "decisao": None if d is None else {"por": d.alterado_por, "motivo": d.motivo, "em": d.criado_em}})
    return out


def propor_revisao(db: Session, r: Regra, conteudo: dict, usuario: str, motivo: str, fonte: dict | None = None) -> bool:
    """Registra uma revisão pendente (não aplica). Idempotente: a mesma proposta não é repetida, mesmo depois de decidida."""
    campos = _validar_campos(conteudo)
    if all(getattr(r, k) == v for k, v in campos.items()):
        return False
    h = _hash_conteudo(campos)
    if any(x["id"] == h for x in revisoes(db, r)):
        return False
    dif = [k for k, v in campos.items() if getattr(r, k) != v]
    # versao_base: a versão da regra sobre a qual a proposta foi escrita (a mesma gravada na coluna ``versao`` do evento)
    db.add(RegraVersao(regra_id=r.id, versao=r.versao, evento=EV_REVISAO, alterado_por=usuario, motivo=motivo,
                       snapshot={"revisao": h, "conteudo": campos, "fonte": fonte, "diferencas": dif, "versao_base": r.versao}))
    db.flush()
    return True


def decidir_revisao(db: Session, r: Regra, revisao_id: str, aceitar: bool, usuario: str, motivo: str = "") -> Regra:
    rev = next((x for x in revisoes(db, r) if x["id"] == revisao_id), None)
    if rev is None:
        raise RegraErro("Revisão proposta não encontrada.")
    if rev["estado"] != "pendente":
        raise RegraErro(f"Revisão já {rev['estado']}.")
    if not motivo.strip():
        raise RegraErro("Registre o motivo da decisão.")
    if aceitar:
        base = rev["versao_base"]
        # proposta escrita sobre versão que já não é a atual (ou outra decisão gravada neste instante): não se aplica
        if not travar_versao(db, r, base):
            raise VersaoDesatualizada(
                f"Proposta desatualizada: foi criada sobre a versão {base} e a regra está na versão {r.versao}. "
                "Ela não pode ser aprovada diretamente: revise as alterações feitas desde então e reapresente a proposta "
                "sobre a versão atual. Nada foi gravado.", base, r.versao)
        # aplica como edição comum: nova versão; regra aprovada volta para revisão (invariante 3)
        editar_regra(db, r, rev["conteudo"], usuario, f"Revisão proposta aceita: {motivo}")
    db.add(RegraVersao(regra_id=r.id, versao=r.versao, evento=EV_ACEITA if aceitar else EV_REJEITADA,
                       snapshot={"revisao": revisao_id}, alterado_por=usuario, motivo=motivo))
    db.flush()
    return r


def pendentes_por_regra(db: Session) -> dict[int, int]:
    eventos = db.scalars(select(RegraVersao).where(RegraVersao.evento.in_((EV_REVISAO, EV_ACEITA, EV_REJEITADA))))
    propostas, decididas = {}, set()
    for v in eventos:
        h = (v.regra_id, (v.snapshot or {}).get("revisao"))
        if v.evento == EV_REVISAO:
            propostas[h] = v.regra_id
        else:
            decididas.add(h)
    out: dict[int, int] = {}
    for h, rid in propostas.items():
        if h not in decididas:
            out[rid] = out.get(rid, 0) + 1
    return out


def vincular_fonte(db: Session, r: Regra, fonte: dict, relacao: str, nota: str = "", usuario: str = "sistema") -> bool:
    """Associa a regra a uma seção da fonte normativa sem alterar conteúdo, estado ou versão. Idempotente."""
    chave_ = (fonte.get("id"), str(fonte.get("secao")), relacao)
    for v in _eventos(db, r, EV_VINCULO):
        f = v.snapshot.get("fonte") or {}
        if (f.get("id"), str(f.get("secao")), v.snapshot.get("relacao")) == chave_:
            return False
    db.add(RegraVersao(regra_id=r.id, versao=r.versao, evento=EV_VINCULO, alterado_por=usuario,
                       motivo=f"Vínculo com {fonte.get('id')} seção {fonte.get('secao')} ({relacao})" + (f": {nota}" if nota else ""),
                       snapshot={"fonte": fonte, "relacao": relacao, "nota": nota}))
    db.flush()
    return True


def vinculos(db: Session, r: Regra) -> list[dict]:
    return [{"fonte": v.snapshot.get("fonte"), "relacao": v.snapshot.get("relacao"), "nota": v.snapshot.get("nota"),
             "criado_em": v.criado_em} for v in _eventos(db, r, EV_VINCULO)]


def sincronizar_catalogo(db: Session) -> dict:
    """Reconcilia o banco com o catálogo da versão, sem aprovar, ativar à força nem sobrescrever nada.

    - Regra do catálogo inexistente: procura regra semanticamente equivalente (mesmo critério canônico,
      qualquer código/título). Achou -> reutiliza (vínculo de fonte). Não achou -> cria como proposta.
    - Regra existente com fonte normativa e critério diferente -> revisão proposta pendente.
    - Bloco `revisoes`: diferença em regra existente -> revisão proposta pendente.
    - Bloco `vinculos`: associação de seção da fonte a regra existente.
    - Regras do catálogo sem fonte (legado) só são criadas se faltarem; nunca revisadas automaticamente.
    Repetir a sincronização não cria regra, revisão, vínculo nem evento novo.
    """
    doc = yaml.safe_load(CATALOGO_INICIAL.read_text(encoding="utf-8")) or {}
    fontes = doc.get("fontes") or {}

    def fonte_de(item):
        f = item.get("fonte") or (item.get("verificacao") or {}).get("fonte")
        return {**fontes.get(f.get("id"), {}), **f} if f else None

    res = {"criadas": [], "reutilizadas": [], "revisoes_propostas": [], "vinculos": [], "inalteradas": []}
    existentes = list(db.scalars(select(Regra)))
    for item in doc.get("regras") or []:
        cod = str(item.get("codigo", "")).upper()
        fonte = fonte_de(item)
        r = next((x for x in existentes if x.codigo == cod), None)
        if r is None:
            equiv = next((x for x in existentes if canonica(x.verificacao) == canonica(item.get("verificacao"))), None) if fonte else None
            if equiv is not None:
                if vincular_fonte(db, equiv, fonte, "equivalente", f"reutilizada para {cod}"):
                    res["vinculos"].append(equiv.codigo)
                res["reutilizadas"].append(f"{cod}->{equiv.codigo}")
                continue
            with db.begin_nested():
                r = criar_regra(db, item, "sistema", origem=item.get("origem") or ("padrao_nomenclatura" if fonte else "catalogo_inicial"))
            existentes.append(r)
            res["criadas"].append(cod)
            if fonte:
                vincular_fonte(db, r, fonte, "origem")
            continue
        if not fonte:
            continue
        if canonica(r.verificacao) == canonica(item.get("verificacao")):
            if vincular_fonte(db, r, fonte, "origem"):
                res["vinculos"].append(cod)
            else:
                res["inalteradas"].append(cod)
        elif propor_revisao(db, r, item, "sistema", doc.get("motivo_revisao") or "Diferença em relação ao catálogo da versão", fonte):
            res["revisoes_propostas"].append(cod)
    for rv in doc.get("revisoes") or []:
        r = next((x for x in existentes if x.codigo == str(rv["codigo"]).upper()), None)
        if r is None:
            continue
        fonte = fonte_de(rv)
        conteudo = rv["conteudo"]
        if canonica(r.verificacao) == canonica(conteudo.get("verificacao")):
            if vincular_fonte(db, r, fonte, "revisao_aplicada"):
                res["vinculos"].append(r.codigo)
        elif propor_revisao(db, r, conteudo, "sistema", rv.get("motivo", ""), fonte):
            res["revisoes_propostas"].append(r.codigo)
    for vc in doc.get("vinculos") or []:
        r = next((x for x in existentes if x.codigo == str(vc["codigo"]).upper()), None)
        if r is not None and vincular_fonte(db, r, fonte_de(vc), vc.get("relacao", "relacionada"), vc.get("nota", "")):
            res["vinculos"].append(r.codigo)
    db.commit()
    return res


def semear_catalogo(db: Session) -> int:
    """Compatibilidade: sincroniza o catálogo e devolve quantas regras foram criadas."""
    return len(sincronizar_catalogo(db)["criadas"])
