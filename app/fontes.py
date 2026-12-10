"""Fontes vinculadas ao projeto (MVP 1.1, migração 0062): Projeto QA ↔ projeto/demanda JIRA ↔ pasta do SharePoint.

Regras:
* vínculo só existe por CONFIRMAÇÃO de uma pessoa (``vincular``); sugestões (``sugestoes``) nunca gravam nada;
* a identidade é o identificador ESTÁVEL da origem — id do projeto ou da issue no JIRA, ``driveId:itemId`` no
  SharePoint — obtido e conferido NO SERVIDOR contra a própria origem (escopo aprovado; bibliotecas autorizadas);
  nome, chave e URL são só rótulo de exibição;
* um projeto aceita várias fontes de cada tipo; a mesma fonte não entra duas vezes ativa no mesmo projeto;
* remover = ENCERRAR (autor, data e motivo). Artefatos, versões, importações e análises não são tocados;
* todo vínculo, alteração e encerramento gera evento em ``projeto_fonte_eventos`` e registro na auditoria das integrações;
* nada aqui é importado nem analisado: a descoberta devolve candidatos e a importação continua na importação
  assistida (prévia, decisão humana, confirmação com revalidação). Os agentes não conhecem este módulo.
"""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import escopo_analise
from .integracoes import auditoria, configuracao
from .integracoes.compat import versao_esquema
from .integracoes.contratos import IntegracaoErro
from .models import ArtefatoOrigem, Importacao, Projeto, ProjetoFonte, ProjetoFonteEvento, agora

ESQUEMA_FONTES = 62
ROTULO_TIPO = {"jira_projeto": "Projeto JIRA", "jira_issue": "Demanda JIRA", "sharepoint_pasta": "Pasta do SharePoint"}
ROTULO_ORIGEM = {"pesquisa": "pesquisa no JIRA", "navegacao": "navegação no SharePoint",
                 "sugestao": "sugestão confirmada", "manual": "informado manualmente"}
INDISPONIVEL = ("Fontes vinculadas indisponíveis: o banco está no esquema {v} (migração 0062 não aplicada). "
                "Execute 'python tools/migrar_banco.py --aplicar' com o servidor parado.")


class FonteErro(ValueError):
    def __init__(self, mensagem: str, status: int = 422):
        super().__init__(mensagem)
        self.status = status


DRIVE_COPIA_LOCAL = "onedrive-local"     # ``integracoes.sharepoint.local.DRIVE``: identifica a cópia local sincronizada pelo OneDrive

def disponivel(db: Session) -> bool:
    return versao_esquema(db) >= ESQUEMA_FONTES


def exigir_disponivel(db: Session) -> None:
    if not disponivel(db):
        raise FonteErro(INDISPONIVEL.format(v=versao_esquema(db)), 503)


def _iso(dt):
    return dt.isoformat(timespec="seconds") if dt else None


def fonte_dict(f: ProjetoFonte) -> dict:
    return {"id": f.id, "projeto_id": f.projeto_id, "tipo": f.tipo, "tipo_texto": ROTULO_TIPO[f.tipo],
            "identificador": f.identificador, "rotulo": f.rotulo, "url": f.url, "detalhes": f.detalhes or {},
            "origem_vinculo": f.origem_vinculo,
            "origem_vinculo_texto": (f"confirmado na importação nº {(f.detalhes or {})['importacao_id']}" if (f.detalhes or {}).get("importacao_id")
                                     else "pesquisa no SharePoint" if f.origem_vinculo == "pesquisa" and f.tipo == "sharepoint_pasta"
                                     else ROTULO_ORIGEM.get(f.origem_vinculo, f.origem_vinculo)),
            "simulado": bool(f.simulado), "copia_local": (f.detalhes or {}).get("drive_id") == DRIVE_COPIA_LOCAL,
            "observacao": f.observacao, "situacao": f.situacao,
            "confirmado_por": f.confirmado_por, "confirmado_em": _iso(f.confirmado_em),
            "encerrado_por": f.encerrado_por, "encerrado_em": _iso(f.encerrado_em), "motivo_encerramento": f.motivo_encerramento}


def _projeto(db: Session, projeto_id: int) -> Projeto:
    p = db.get(Projeto, projeto_id)
    if p is None:
        raise FonteErro(f"Projeto {projeto_id} não encontrado(a)", 404)
    if escopo_analise.e_avulso(db, projeto_id):
        raise FonteErro("O agrupamento de arquivos de análise avulsa não é um projeto: não recebe fontes vinculadas.", 409)
    return p


def _fonte(db: Session, projeto_id: int, fonte_id: int) -> ProjetoFonte:
    f = db.get(ProjetoFonte, fonte_id)
    if f is None or f.projeto_id != projeto_id:
        raise FonteErro(f"Fonte {fonte_id} não encontrada neste projeto.", 404)
    return f


def _evento(db: Session, f: ProjetoFonte, evento: str, usuario: str, dados: dict) -> None:
    db.add(ProjetoFonteEvento(fonte_id=f.id, projeto_id=f.projeto_id, evento=evento, usuario=usuario, dados=dados))


def _auditar(operacao: str, f: ProjetoFonte | None, usuario: str, resultado: str = "ok", **det) -> None:
    modulo = "sharepoint" if (f and f.tipo == "sharepoint_pasta") or det.get("tipo") == "sharepoint_pasta" else "jira"
    auditoria.registrar(modulo, f"fonte_{operacao}", resultado=resultado, usuario=usuario, modo=configuracao.modo(modulo),
                        alvo=f"projeto {f.projeto_id} · fonte {f.id}" if f else f"projeto {det.get('projeto_id')}",
                        detalhes={**({"tipo": f.tipo, "identificador": f.identificador[:120], "origem_vinculo": f.origem_vinculo} if f else {}),
                                  **det})


# ------------------------------------------------------------------ consulta
def listar(db: Session, projeto_id: int, incluir_encerradas: bool = False) -> list[dict]:
    if not disponivel(db):
        return []
    q = select(ProjetoFonte).where(ProjetoFonte.projeto_id == projeto_id)
    if not incluir_encerradas:
        q = q.where(ProjetoFonte.situacao == "ativo")
    fontes = list(db.scalars(q.order_by(ProjetoFonte.situacao, ProjetoFonte.tipo, ProjetoFonte.id)))
    outros = _em_outros_projetos(db, projeto_id, [(f.tipo, f.identificador) for f in fontes if f.situacao == "ativo"])
    return [{**fonte_dict(f), "tambem_em": outros.get((f.tipo, f.identificador), []) if f.situacao == "ativo" else []} for f in fontes]


def contagem(db: Session, ids: list[int]) -> dict[int, dict]:
    """Quantidade de fontes ativas por projeto e por tipo (para a lista de projetos)."""
    if not ids or not disponivel(db):
        return {}
    out: dict[int, dict] = {}
    for pid, tipo, n in db.execute(select(ProjetoFonte.projeto_id, ProjetoFonte.tipo, func.count())
                                   .where(ProjetoFonte.projeto_id.in_(ids), ProjetoFonte.situacao == "ativo")
                                   .group_by(ProjetoFonte.projeto_id, ProjetoFonte.tipo)):
        d = out.setdefault(pid, {"jira": 0, "sharepoint": 0})
        d["sharepoint" if tipo == "sharepoint_pasta" else "jira"] += n
    return out


def _em_outros_projetos(db: Session, projeto_id: int, pares: list[tuple[str, str]]) -> dict:
    if not pares:
        return {}
    out: dict = {}
    for f, nome in db.execute(select(ProjetoFonte, Projeto.nome).join(Projeto, Projeto.id == ProjetoFonte.projeto_id)
                              .where(ProjetoFonte.situacao == "ativo", ProjetoFonte.projeto_id != projeto_id,
                                     ProjetoFonte.identificador.in_({i for _, i in pares}))):
        if (f.tipo, f.identificador) in pares:
            out.setdefault((f.tipo, f.identificador), []).append({"projeto_id": f.projeto_id, "projeto": nome})
    return out


def historico(db: Session, projeto_id: int, limite: int = 500) -> list[dict]:
    if not disponivel(db):
        return []
    linhas = db.execute(select(ProjetoFonteEvento, ProjetoFonte).join(ProjetoFonte, ProjetoFonte.id == ProjetoFonteEvento.fonte_id)
                        .where(ProjetoFonteEvento.projeto_id == projeto_id).order_by(ProjetoFonteEvento.id.desc()).limit(limite))
    return [{"id": e.id, "fonte_id": e.fonte_id, "evento": e.evento, "usuario": e.usuario, "em": _iso(e.em), "dados": e.dados or {},
             "tipo": f.tipo, "tipo_texto": ROTULO_TIPO[f.tipo], "rotulo": f.rotulo, "identificador": f.identificador} for e, f in linhas]


# ------------------------------------------------------------------ validação na origem (sempre no servidor)
def _resolver_jira_projeto(ref: str, usuario: str) -> dict:
    from .integracoes.jira import escopo, painel
    v = painel.visao_geral(escopo.projeto_autorizado(ref), usuario=usuario)
    return {"identificador": v["id"], "rotulo": f"{v['chave']} — {v['nome']}"[:500], "url": v.get("url_jira"),
            "detalhes": {"chave": v["chave"], "nome": v["nome"], "categoria": v.get("categoria")}, "simulado": bool(v["simulado"])}


def _resolver_jira_issue(ref: str, usuario: str) -> dict:
    from .integracoes.jira import pesquisa
    d = pesquisa.obter(ref, usuario=usuario)
    return {"identificador": d["id"], "rotulo": f"{d['chave']} — {d['resumo']}"[:500], "url": d.get("url"),
            "detalhes": {"chave": d["chave"], "tipo": d["tipo"], "tipo_demanda": d["tipo_demanda"], "projeto_id": d["projeto"]["id"],
                         "projeto_chave": d["projeto"]["chave"], "pai": d.get("pai"), "ano_criacao": d.get("ano_criacao")},
            "simulado": bool(d["simulado"])}


def _resolver_sharepoint(drive_id: str, item_id: str) -> dict:
    from .integracoes.sharepoint import navegacao
    from .integracoes.sharepoint.cliente import ClienteGraph
    cli = ClienteGraph()
    try:
        p = navegacao.validar_pasta(drive_id, item_id, cliente=cli)
    finally:
        cli.fechar()
    rotulo = (p["raiz"]["nome"] + ("/" + p["caminho"] if p["caminho"] else "")) if not p["e_raiz_autorizada"] else p["nome"]
    return {"identificador": f"{p['drive_id']}:{p['item_id']}", "rotulo": rotulo[:500], "url": p["web_url"],
            "detalhes": {"drive_id": p["drive_id"], "item_id": p["item_id"], "caminho": p["caminho"], "nome": p["nome"],
                         "biblioteca": p["biblioteca"]},
            "simulado": bool(p["simulado"])}


def resolver(tipo: str, *, referencia: str = "", drive_id: str = "", item_id: str = "", usuario: str = "") -> dict:
    """Lê a fonte na ORIGEM e devolve identidade estável, rótulo e detalhes. Levanta ``IntegracaoErro`` se a fonte
    estiver fora do escopo/bibliotecas autorizados, inacessível ou se a integração estiver desabilitada."""
    if tipo == "jira_projeto":
        return _resolver_jira_projeto(referencia, usuario)
    if tipo == "jira_issue":
        return _resolver_jira_issue(referencia, usuario)
    if tipo == "sharepoint_pasta":
        if referencia and ":" in referencia and not (drive_id or item_id):
            drive_id, _, item_id = referencia.rpartition(":")
        return _resolver_sharepoint(drive_id, item_id)
    raise FonteErro("Tipo de fonte inválido. Use: jira_projeto, jira_issue ou sharepoint_pasta.")


# ------------------------------------------------------------------ gravação
def vincular(db: Session, projeto_id: int, *, tipo: str, referencia: str = "", drive_id: str = "", item_id: str = "",
             origem_vinculo: str = "manual", observacao: str = "", confirmar_compartilhada: bool = False, usuario: str) -> dict:
    exigir_disponivel(db)
    _projeto(db, projeto_id)
    if origem_vinculo not in ROTULO_ORIGEM:
        raise FonteErro("Origem do vínculo inválida.")
    if not (usuario or "").strip():
        raise FonteErro("Usuário não identificado: o vínculo precisa de quem o confirmou.", 401)
    try:
        r = resolver(tipo, referencia=referencia, drive_id=drive_id, item_id=item_id, usuario=usuario)
    except IntegracaoErro as e:
        _auditar("vincular", None, usuario, resultado="bloqueado" if e.codigo == "bloqueado" else "erro", projeto_id=projeto_id,
                 tipo=tipo, codigo=e.codigo)
        raise
    ja = db.scalar(select(ProjetoFonte).where(ProjetoFonte.projeto_id == projeto_id, ProjetoFonte.tipo == tipo,
                                              ProjetoFonte.identificador == r["identificador"], ProjetoFonte.situacao == "ativo"))
    if ja is not None:
        raise FonteErro(f"Esta fonte já está vinculada a este projeto (fonte nº {ja.id}, confirmada por {ja.confirmado_por}).", 409)
    outros = _em_outros_projetos(db, projeto_id, [(tipo, r["identificador"])]).get((tipo, r["identificador"]), [])
    if outros and not confirmar_compartilhada:
        nomes = ", ".join(f"“{o['projeto']}”" for o in outros[:3])
        raise FonteErro(f"Esta fonte já está vinculada a outro projeto ({nomes}). Confira se é a fonte correta; para vincular "
                        "mesmo assim, confirme o compartilhamento.", 409)
    f = ProjetoFonte(projeto_id=projeto_id, tipo=tipo, identificador=r["identificador"], rotulo=r["rotulo"], url=r.get("url"),
                     detalhes=r["detalhes"], origem_vinculo=origem_vinculo, simulado=r["simulado"],
                     observacao=(observacao or "").strip()[:500], situacao="ativo", confirmado_por=usuario.strip()[:120],
                     confirmado_em=agora())
    db.add(f)
    try:
        db.flush()
        _evento(db, f, "vinculado", usuario, {"rotulo": f.rotulo, "origem_vinculo": origem_vinculo, "simulado": f.simulado,
                                              "compartilhada_com": [o["projeto_id"] for o in outros]})
        db.commit()
    except IntegrityError as e:
        db.rollback()
        raise FonteErro("Esta fonte já está vinculada a este projeto.", 409) from e
    _auditar("vincular", f, usuario, simulado=f.simulado, compartilhada=bool(outros))
    return {**fonte_dict(f), "tambem_em": outros}


def alterar(db: Session, projeto_id: int, fonte_id: int, *, observacao: str, usuario: str) -> dict:
    """Só a observação muda. Identidade, tipo e autoria da confirmação são imutáveis (gatilho no banco)."""
    exigir_disponivel(db)
    f = _fonte(db, projeto_id, fonte_id)
    if f.situacao != "ativo":
        raise FonteErro("Vínculo encerrado não pode ser alterado.", 409)
    nova = (observacao or "").strip()[:500]
    if nova != f.observacao:
        _evento(db, f, "alterado", usuario, {"observacao_anterior": f.observacao, "observacao": nova})
        f.observacao = nova
        db.commit()
        _auditar("alterar", f, usuario)
    return fonte_dict(f)


def encerrar(db: Session, projeto_id: int, fonte_id: int, *, motivo: str, usuario: str) -> dict:
    """Encerra o vínculo. NÃO exclui artefatos, versões, importações nem análises: só deixa de oferecer a fonte."""
    exigir_disponivel(db)
    f = _fonte(db, projeto_id, fonte_id)
    if f.situacao != "ativo":
        raise FonteErro("Este vínculo já está encerrado.", 409)
    motivo = (motivo or "").strip()[:500]
    if len(motivo) < 5:
        raise FonteErro("Informe o motivo da remoção do vínculo (mínimo de 5 caracteres).")
    preservados = db.scalar(select(func.count()).select_from(ArtefatoOrigem).where(ArtefatoOrigem.projeto_id == projeto_id)) or 0
    f.situacao, f.encerrado_por, f.encerrado_em, f.motivo_encerramento = "encerrado", usuario.strip()[:120], agora(), motivo
    _evento(db, f, "encerrado", usuario, {"motivo": motivo, "artefatos_com_origem_preservados": preservados})
    db.commit()
    _auditar("encerrar", f, usuario, artefatos_com_origem_preservados=preservados)
    return {**fonte_dict(f), "artefatos_com_origem_preservados": preservados}


# ------------------------------------------------------------------ sugestões (nunca gravam)
def sugestoes(db: Session, projeto_id: int) -> list[dict]:
    """Fontes já REGISTRADAS nas importações confirmadas deste projeto, oferecidas como sugestão (decisão D5).
    Nada é consultado na origem nem gravado aqui: ao confirmar, a sugestão passa por ``vincular`` e é validada na origem."""
    exigir_disponivel(db)
    _projeto(db, projeto_id)
    ativos = {(f.tipo, f.identificador) for f in db.scalars(select(ProjetoFonte).where(ProjetoFonte.projeto_id == projeto_id,
                                                                                      ProjetoFonte.situacao == "ativo"))}
    vistos: dict[tuple, dict] = {}

    def propor(tipo, identificador, rotulo, evidencia, simulado, **extra):
        if not identificador or (tipo, str(identificador)) in ativos:
            return
        s = vistos.setdefault((tipo, str(identificador)), {
            "tipo": tipo, "tipo_texto": ROTULO_TIPO[tipo], "identificador": str(identificador), "rotulo": (rotulo or "")[:500],
            "evidencias": [], "simulado": bool(simulado), "confirmado": False, **extra})
        if evidencia not in s["evidencias"]:
            s["evidencias"].append(evidencia)

    for s in db.scalars(select(Importacao).where(Importacao.projeto_id == projeto_id, Importacao.estado == "confirmada")
                        .order_by(Importacao.id)):
        r = s.resumo or {}
        quando = f"importação nº {s.id} confirmada em {str(_iso(s.confirmado_em))[:10]}"
        pj = r.get("projeto_jira") or {}
        if pj.get("id"):
            propor("jira_projeto", pj["id"], f"{pj.get('chave')} — {pj.get('nome')}", f"projeto JIRA da {quando}", r.get("simulado"),
                   referencia=str(pj["id"]))
        for caminho, o in (r.get("origens_remotas") or {}).items():
            j = o.get("jira") or {}
            if o.get("fonte") == "jira" and j.get("issue_id"):
                iid = j["issue_id"]
                propor("jira_issue", iid, f"{j.get('issue_chave') or iid}", f"demanda de origem de “{caminho}” ({quando})",
                       o.get("simulado"), referencia=str(iid))
            sp = o.get("sharepoint") or {}
            raiz = sp.get("pasta_raiz") or {}
            if o.get("fonte") == "sharepoint" and raiz.get("drive_id") and raiz.get("item_id"):
                propor("sharepoint_pasta", f"{raiz['drive_id']}:{raiz['item_id']}", raiz.get("caminho") or raiz.get("web_url") or "",
                       f"pasta de origem de arquivos da {quando}", o.get("simulado"), drive_id=raiz["drive_id"], item_id=raiz["item_id"])
    return list(vistos.values())


# ------------------------------------------------------------------ descoberta nas fontes vinculadas + comparação prévia
def situacao_dos_candidatos(db: Session, projeto_id: int, candidatos: list[dict]) -> dict:
    """Marca cada candidato, ANTES do download, com o que os metadados permitem afirmar:
      * ``ja_importado``: mesma identidade de origem e mesma versão na origem da última versão importada;
      * ``versao_mais_recente``: mesma identidade, versão na origem diferente — POSSÍVEL atualização, a confirmar pelo
        SHA-256 quando o conteúdo for obtido (conteúdo idêntico continua sendo "já importado" na revisão);
      * ``novo``: identidade ainda não importada neste projeto.
    Só metadados: nada é baixado nem gravado."""
    ultimas: dict[str, ArtefatoOrigem] = {}
    for o in db.scalars(select(ArtefatoOrigem).where(ArtefatoOrigem.projeto_id == projeto_id).order_by(ArtefatoOrigem.numero_versao)):
        ultimas[o.chave_origem] = o
    resumo = {"novo": 0, "ja_importado": 0, "versao_mais_recente": 0}
    for c in candidatos:
        o = ultimas.get(c.get("chave_origem") or "")
        if c.get("tipo_item") == "pasta" or not c.get("chave_origem"):
            c["comparacao"] = None
            continue
        if o is None:
            sit, texto = "novo", "ainda não importado neste projeto"
        elif c.get("versao_externa") and o.versao_origem == c["versao_externa"]:
            sit, texto = "ja_importado", f"já importado (versão {o.numero_versao}, mesma versão na origem)"
        else:
            sit, texto = "versao_mais_recente", (f"possível versão mais recente: a origem mudou desde a versão {o.numero_versao} "
                                                 "importada (confirmação pelo SHA-256 ao obter o conteúdo)")
        resumo[sit] += 1
        c["comparacao"] = {"situacao": sit, "texto": texto, "versao_importada": o.numero_versao if o else None,
                           "artefato_id": o.artefato_id if o else None, "versao_origem_importada": o.versao_origem if o else None,
                           "modificado_em_importado": _iso(o.modificado_em_origem) if o else None,
                           "obtido_em": _iso(o.obtido_em) if o else None, "base": "metadados da origem (antes do download)"}
    return resumo


def vinculo_jira_ativo(db: Session, projeto_id: int, issue_id: str) -> bool:
    """Existe vínculo ATIVO, confirmado por uma pessoa, da demanda ``issue_id`` com o projeto ``projeto_id``? É a conferência
    da condição 6b da regra de importação 2026-12-04.1. O vínculo do projeto JIRA inteiro não conta."""
    if not disponivel(db) or not projeto_id or not issue_id:
        return False
    return db.scalar(select(ProjetoFonte.id).where(ProjetoFonte.projeto_id == projeto_id, ProjetoFonte.tipo == "jira_issue",
                                                   ProjetoFonte.identificador == str(issue_id), ProjetoFonte.situacao == "ativo")) is not None


def descobrir(db: Session, projeto_id: int, fonte_id: int, *, usuario: str) -> dict:
    """Candidatos de UMA fonte vinculada (só metadados), já comparados com o que o projeto importou."""
    import json

    from .integracoes import descobertas
    exigir_disponivel(db)
    p = _projeto(db, projeto_id)
    f = _fonte(db, projeto_id, fonte_id)
    if f.situacao != "ativo":
        raise FonteErro("Vínculo encerrado: vincule a fonte novamente para descobrir arquivos.", 409)
    det = f.detalhes or {}
    if f.tipo == "sharepoint_pasta":
        reg = descobertas.descobrir(sharepoint=f.url or f.identificador, nome_projeto=p.nome, entidade=p.entidade, usuario=usuario,
                                    fonte_projeto={"drive_id": det.get("drive_id"), "item_id": det.get("item_id"), "fonte_id": f.id,
                                                   "confirmado_por": f.confirmado_por, "confirmado_em": _iso(f.confirmado_em)})
    elif f.tipo == "jira_issue":
        from .integracoes.jira import pesquisa
        atual = pesquisa.obter(f.identificador, usuario=usuario)          # a chave pode ter mudado; o id é a identidade
        reg = descobertas.descobrir(jira=atual["chave"], nome_projeto=p.nome, usuario=usuario,
                                    vinculo_jira={"projeto_qa_id": p.id, "issue_id": f.identificador})
    else:
        reg = descobertas.descobrir(jira=f.identificador, nome_projeto=p.nome, usuario=usuario)
    reg["projeto_qa"] = {"id": p.id, "nome": p.nome, "fonte_id": f.id, "fonte_tipo": f.tipo, "fonte_rotulo": f.rotulo}
    reg["comparacao"] = situacao_dos_candidatos(db, projeto_id, reg["candidatos"])
    (descobertas._pasta() / f"{reg['id']}.json").write_text(json.dumps(reg, ensure_ascii=False, default=str), encoding="utf-8")
    _auditar("descobrir", f, usuario, candidatos=len(reg["candidatos"]), **reg["comparacao"])
    return reg


# ------------------------------------------------------------------ fontes na confirmação da importação (27/11/2026)
def propostas_da_importacao(db: Session, sess: Importacao) -> list[dict]:
    """Fontes que a importação pode deixar vinculadas ao projeto de destino: o projeto JIRA do fluxo "Conectar ao JIRA" e a
    pasta vinculada a ele (mesmo que NENHUM arquivo dela esteja nesta importação: o vínculo de uma fonte é diferente da
    importação dos seus artefatos — ``itens_na_importacao`` diz quantos itens vêm de cada fonte), as DEMANDAS de onde saem
    os itens marcados para importar e as PASTAS do SharePoint de onde eles vêm. Nenhuma é vinculada sem a opção explícita
    da confirmação.
    Tudo vem do que o servidor gravou na sessão ao descobrir e baixar (identificadores estáveis); nada vem do navegador.
    Só leitura: nada é gravado aqui."""
    if not disponivel(db):
        return []
    r = sess.resumo or {}
    incluidas = {i.chave_origem for i in sess.itens if i.decisao == "incluir"}
    vistos: dict[tuple, dict] = {}

    def propor(tipo, identificador, rotulo, url, detalhes, simulado):
        if identificador and (tipo, str(identificador)) not in vistos:
            vistos[(tipo, str(identificador))] = {"tipo": tipo, "tipo_texto": ROTULO_TIPO[tipo], "identificador": str(identificador),
                                                  "rotulo": (rotulo or str(identificador))[:500], "url": url or None,
                                                  "detalhes": detalhes, "simulado": bool(simulado), "itens_na_importacao": 0}

    pj = r.get("projeto_jira") or {}
    if pj.get("id"):
        propor("jira_projeto", pj["id"], f"{pj.get('chave')} — {pj.get('nome')}", None, {"chave": pj.get("chave"), "nome": pj.get("nome")},
               r.get("simulado"))
    pv = (r.get("vinculo") or {}).get("pasta") or {}      # pasta que o fluxo "Conectar ao JIRA" resolveu e validou no servidor
    if pj.get("id") and pv.get("drive_id") and pv.get("item_id"):
        propor("sharepoint_pasta", f"{pv['drive_id']}:{pv['item_id']}", pv.get("caminho") or pv.get("web_url"), pv.get("web_url"),
               {"drive_id": pv["drive_id"], "item_id": pv["item_id"], "caminho": pv.get("caminho")}, r.get("simulado"))
    for o in (r.get("origens_remotas") or {}).values():
        if o.get("chave_origem") not in incluidas:
            continue
        j, sp = o.get("jira") or {}, (o.get("sharepoint") or {}).get("pasta_raiz") or {}
        if o.get("fonte") == "jira" and j.get("issue_id"):
            propor("jira_issue", j["issue_id"], f"{j.get('issue_chave')} — {j['resumo']}" if j.get("resumo") else j.get("issue_chave"),
                   None, {"chave": j.get("issue_chave"), "projeto_id": j.get("projeto_id"), "projeto_chave": j.get("projeto_chave")},
                   o.get("simulado"))
            vistos[("jira_issue", str(j["issue_id"]))]["itens_na_importacao"] += 1
            if pj.get("id") and str(j.get("projeto_id")) == str(pj["id"]):
                vistos[("jira_projeto", str(pj["id"]))]["itens_na_importacao"] += 1
        if o.get("fonte") == "sharepoint" and sp.get("drive_id") and sp.get("item_id"):
            propor("sharepoint_pasta", f"{sp['drive_id']}:{sp['item_id']}", sp.get("caminho") or sp.get("web_url"), sp.get("web_url"),
                   {"drive_id": sp["drive_id"], "item_id": sp["item_id"], "caminho": sp.get("caminho")}, o.get("simulado"))
            vistos[("sharepoint_pasta", f"{sp['drive_id']}:{sp['item_id']}")]["itens_na_importacao"] += 1
    ativas = set()
    if sess.projeto_id:
        ativas = {(f.tipo, f.identificador) for f in db.scalars(select(ProjetoFonte).where(
            ProjetoFonte.projeto_id == sess.projeto_id, ProjetoFonte.situacao == "ativo"))}
    outros = _em_outros_projetos(db, sess.projeto_id or 0, list(vistos))
    return [{**p, "ja_vinculada": k in ativas, "tambem_em": outros.get(k, [])} for k, p in vistos.items()]


def registrar_da_importacao(db: Session, sess: Importacao, projeto: Projeto, usuario: str) -> list[dict]:
    """Vincula ao projeto as fontes propostas pela importação, DENTRO da transação da confirmação (sem commit aqui).
    Não duplica vínculo ativo. Autoria = quem confirmou a importação; a origem do vínculo fica registrada como sugestão
    confirmada na importação nº N. Qualquer erro propaga e desfaz a confirmação inteira."""
    if not disponivel(db):
        return []
    if not (usuario or "").strip():
        raise FonteErro("Usuário não identificado: o vínculo precisa de quem o confirmou.", 401)
    criadas = []
    for p in propostas_da_importacao(db, sess):
        if p["ja_vinculada"]:
            continue
        f = ProjetoFonte(projeto_id=projeto.id, tipo=p["tipo"], identificador=p["identificador"], rotulo=p["rotulo"], url=p["url"],
                         detalhes={**p["detalhes"], "importacao_id": sess.id}, origem_vinculo="sugestao", simulado=p["simulado"],
                         observacao="", situacao="ativo", confirmado_por=usuario.strip()[:120], confirmado_em=agora())
        db.add(f)
        db.flush()
        _evento(db, f, "vinculado", usuario, {"rotulo": f.rotulo, "origem_vinculo": "sugestao", "simulado": f.simulado,
                                              "confirmado_na_importacao": sess.id,
                                              "compartilhada_com": [o["projeto_id"] for o in p["tambem_em"]]})
        criadas.append({"id": f.id, "tipo": f.tipo, "tipo_texto": ROTULO_TIPO[f.tipo], "identificador": f.identificador, "rotulo": f.rotulo})
    return criadas


def projetos_relacionados(db: Session, *, chaves_origem: list[str], fontes: list[tuple[str, str]], projeto_jira_id: str = "",
                          nome: str = "") -> list[dict]:
    """Projetos do QA POSSIVELMENTE relacionados ao que se pretende importar, com a evidência de cada um. Só leitura; nada é
    associado nem fundido. Evidências, da mais forte para a mais fraca:
      * forte — o mesmo item de origem (arquivo, demanda ou anexo) já foi importado no projeto; ou a mesma demanda ou pasta
        está vinculada a ele;
      * média — o mesmo projeto JIRA está vinculado ou já foi usado numa importação (um projeto JIRA pode reunir
        desenvolvimentos diferentes: não basta para afirmar duplicidade);
      * fraca — mesmo nome de projeto."""
    from .integracoes.compat import situacao_origens
    from .integracoes.contratos import normalizar_nome
    avulsos = escopo_analise.ids_avulsos(db)
    achados: dict[int, dict] = {}

    def anotar(pid, forca, texto):
        if pid is None or pid in avulsos:
            return
        a = achados.setdefault(pid, {"forca": 0, "evidencias": []})
        a["forca"] = max(a["forca"], forca)
        if texto not in a["evidencias"]:
            a["evidencias"].append(texto)

    try:
        rastreavel = situacao_origens(db)["origem_rastreavel"]
    except IntegracaoErro:
        rastreavel = False
    if rastreavel and chaves_origem:
        for pid, n in db.execute(select(ArtefatoOrigem.projeto_id, func.count(func.distinct(ArtefatoOrigem.chave_origem)))
                                 .where(ArtefatoOrigem.chave_origem.in_(set(chaves_origem))).group_by(ArtefatoOrigem.projeto_id)):
            anotar(pid, 3, f"{n} item(ns) selecionado(s) já importado(s) neste projeto")
    if disponivel(db) and (fontes or projeto_jira_id):
        idents = {i for _, i in fontes} | ({str(projeto_jira_id)} if projeto_jira_id else set())
        for f in db.scalars(select(ProjetoFonte).where(ProjetoFonte.situacao == "ativo", ProjetoFonte.identificador.in_(idents))):
            if (f.tipo, f.identificador) in fontes and f.tipo != "jira_projeto":
                anotar(f.projeto_id, 3, f"{ROTULO_TIPO[f.tipo].lower()} vinculada: {f.rotulo}")
            elif f.tipo == "jira_projeto" and f.identificador == str(projeto_jira_id):
                anotar(f.projeto_id, 2, f"mesmo projeto JIRA vinculado ({f.rotulo})")
    if rastreavel and projeto_jira_id:
        for s in db.scalars(select(Importacao).where(Importacao.estado == "confirmada", Importacao.projeto_id.is_not(None))):
            if str(((s.resumo or {}).get("projeto_jira") or {}).get("id") or "") == str(projeto_jira_id):
                anotar(s.projeto_id, 2, f"importação nº {s.id} veio do mesmo projeto JIRA")
    alvo = normalizar_nome(nome)
    if alvo:
        for p in db.scalars(select(Projeto)):
            if normalizar_nome(p.nome) == alvo:
                anotar(p.id, 1, "mesmo nome de projeto")
    saida = []
    for pid, a in achados.items():
        p = db.get(Projeto, pid)
        if p is None:
            continue
        saida.append({"projeto_id": pid, "nome": p.nome, "entidade": p.entidade, "criado_em": _iso(p.criado_em),
                      "artefatos": db.scalar(select(func.count()).select_from(ArtefatoOrigem).where(ArtefatoOrigem.projeto_id == pid)) or 0,
                      "forca": {3: "forte", 2: "media", 1: "fraca"}[a["forca"]], "evidencias": a["evidencias"]})
    return sorted(saida, key=lambda x: ({"forte": 0, "media": 1, "fraca": 2}[x["forca"]], -x["projeto_id"]))


# ------------------------------------------------------------------ pastas sugeridas no SharePoint (MVP 1.1, 30/11/2026)
ORDEM_DE_RESOLUCAO = ["vínculo já existente na plataforma", "URL válida cadastrada no JIRA", "correspondência exata pelo nome normalizado",
                      "correspondência por similaridade textual", "pesquisa manual ou endereço da pasta"]


def _nome_de_referencia(jira_id: str) -> str:
    """Nome do projeto no registro da aprovação (só identificação; não autoriza nada)."""
    import json
    from pathlib import Path
    try:
        dados = json.loads((Path(__file__).resolve().parent / "integracoes" / "jira" / "escopo_referencia.json").read_text(encoding="utf-8"))
        return str(((dados.get("projetos") or {}).get(str(jira_id)) or {}).get("nome") or "")
    except (OSError, ValueError):
        return ""


def _pasta_do_vinculo(v: dict) -> dict:
    p = v.get("pasta") or {}
    return {"drive_id": p.get("drive_id"), "item_id": p.get("item_id"), "nome": p.get("nome"), "caminho": p.get("caminho"), "web_url": p.get("web_url"),
            "origem": v.get("fonte_texto") or v.get("fonte"), "projeto_jira": {"id": v.get("projeto_id"), "chave": v.get("projeto_chave"), "nome": v.get("projeto_nome")}}


def pastas_sugeridas(db: Session, projeto_id: int, *, usuario: str = "", forcar: bool = False) -> dict:
    """Projeto do QA → pastas do SharePoint, na ordem de resolução. Com vínculo de pasta já existente, ou com URL válida no
    JIRA de um projeto vinculado, NÃO pesquisa (a menos que ``forcar``). Só sugere: vincular é ``vincular`` com confirmação."""
    from .integracoes.jira import vinculo
    from .integracoes.sharepoint import sugestoes as sug
    exigir_disponivel(db)
    p = _projeto(db, projeto_id)
    ativas = listar(db, projeto_id)
    ja = [f for f in ativas if f["tipo"] == "sharepoint_pasta"]
    base = {"contexto": "projeto", "projeto": {"id": p.id, "nome": p.nome, "entidade": p.entidade}, "ordem": ORDEM_DE_RESOLUCAO,
            "vinculos": [{"fonte_id": f["id"], "rotulo": f["rotulo"], "identificador": f["identificador"], "url": f["url"],
                          "confirmado_por": f["confirmado_por"], "origem": f["origem_vinculo_texto"]} for f in ja],
            "pastas_do_jira": [], "sugestoes": [], "melhor": None, "limitacoes": [], "pesquisa_incompleta": False}
    if ja and not forcar:
        return {**base, "etapa": "vinculo_existente", "pesquisou": False,
                "mensagem": "Este projeto já tem pasta do SharePoint vinculada. A pesquisa não foi feita; o vínculo existente não é substituído."}
    nomes, ids_ja = [p.nome], {f["identificador"] for f in ja}
    for f in (x for x in ativas if x["tipo"] == "jira_projeto"):
        nomes += [str((f.get("detalhes") or {}).get("nome") or ""), _nome_de_referencia(f["identificador"])]
        try:
            v = vinculo.resolver(f["identificador"], usuario=usuario, auditar=False)
        except IntegracaoErro:
            continue
        nomes.append(str(v.get("projeto_nome") or ""))
        if v.get("permite_descoberta") and v.get("pasta") and f"{v['pasta'].get('drive_id')}:{v['pasta'].get('item_id')}" not in ids_ja:
            base["pastas_do_jira"].append(_pasta_do_vinculo(v))
    if base["pastas_do_jira"] and not forcar:
        return {**base, "etapa": "url_jira", "pesquisou": False,
                "mensagem": "O projeto JIRA vinculado já informa a pasta. A pesquisa por nome não foi feita; confirme a pasta para vinculá-la a este projeto."}
    r = sug.sugerir(nomes, entidade=p.entidade or "", usuario=usuario)
    for s in r["sugestoes"]:
        s["ja_vinculada"] = f"{s['drive_id']}:{s['item_id']}" in ids_ja
    return {**base, **r, "etapa": "similaridade" if r["sugestoes"] else "manual", "pesquisou": True,
            "mensagem": "" if r["sugestoes"] else (r["motivo"] + " Use a pesquisa manual ou informe o endereço da pasta.")}


def pastas_sugeridas_por_nome(nome: str, *, entidade: str = "", usuario: str = "") -> dict:
    """Tela Importar, projeto que ainda NÃO existe: pastas parecidas com o nome digitado, pelo mesmo mecanismo de similaridade.
    Só leitura de metadados; nada é vinculado, baixado nem gravado (não há projeto para receber vínculo)."""
    from .integracoes.sharepoint import sugestoes as sug
    nome = " ".join(str(nome or "").split())
    base = {"contexto": "nome", "projeto": {"id": None, "nome": nome, "entidade": entidade}, "ordem": ORDEM_DE_RESOLUCAO, "vinculos": [],
            "pastas_do_jira": [], "sugestoes": [], "melhor": None, "limitacoes": [], "pesquisa_incompleta": False}
    if not nome:
        return {**base, "etapa": "manual", "pesquisou": False, "mensagem": "Sem nome de projeto: use a pesquisa manual, a navegação pela biblioteca ou o endereço da pasta."}
    r = sug.sugerir([nome], entidade=entidade or "", usuario=usuario)
    return {**base, **r, "etapa": "similaridade" if r["sugestoes"] else "manual", "pesquisou": True,
            "mensagem": "" if r["sugestoes"] else (r["motivo"] + " Use a pesquisa manual ou informe o endereço da pasta.")}


def pastas_sugeridas_do_jira(db: Session, jira_id: str, *, usuario: str = "") -> dict:
    """Jornada do projeto JIRA (Conectar ao JIRA) → pastas do SharePoint, na mesma ordem de resolução."""
    from .integracoes.jira import vinculo
    from .integracoes.sharepoint import sugestoes as sug
    v = vinculo.resolver(jira_id, usuario=usuario, auditar=False)
    pid = v["projeto_id"]
    base = {"contexto": "jira", "projeto_jira": {"id": pid, "chave": v.get("projeto_chave"), "nome": v.get("projeto_nome"), "nome_de_referencia": _nome_de_referencia(pid)},
            "ordem": ORDEM_DE_RESOLUCAO, "situacao_do_vinculo": v["situacao"], "situacao_do_vinculo_texto": v.get("situacao_texto") or "",
            "detalhe_do_vinculo": v.get("detalhe") or "", "vinculos": [], "pastas_do_jira": [], "sugestoes": [], "melhor": None,
            "limitacoes": [], "pesquisa_incompleta": False}
    if v["situacao"] == "vinculado":
        registrado = v.get("fonte") == "manual"
        return {**base, "etapa": "vinculo_existente" if registrado else "url_jira", "pesquisou": False, "pastas_do_jira": [_pasta_do_vinculo(v)],
                "mensagem": ("Este projeto já tem pasta vinculada na plataforma. " if registrado else "O projeto JIRA já informa uma pasta válida. ")
                + "A pesquisa por nome não foi feita."}
    if v["situacao"] == "ambiguo":
        return {**base, "etapa": "bloqueado", "pesquisou": False, "mensagem": "O vínculo deste projeto está ambíguo no JIRA (a mesma pasta em mais de um projeto). "
                "Corrija o cadastro no JIRA; enquanto isso nenhuma pasta é sugerida."}
    if v["situacao"] == "nao_verificado":
        return {**base, "etapa": "bloqueado", "pesquisou": False, "mensagem": "A integração com o SharePoint não está disponível nesta instalação."}
    # 1. vínculo persistente em projetos do QA que têm este projeto JIRA entre as fontes
    if disponivel(db):
        projetos = [f.projeto_id for f in db.scalars(select(ProjetoFonte).where(ProjetoFonte.tipo == "jira_projeto", ProjetoFonte.identificador == pid,
                                                                                 ProjetoFonte.situacao == "ativo"))]
        if projetos:
            nomes_proj = {x.id: x.nome for x in db.scalars(select(Projeto).where(Projeto.id.in_(projetos)))}
            for f in db.scalars(select(ProjetoFonte).where(ProjetoFonte.projeto_id.in_(projetos), ProjetoFonte.tipo == "sharepoint_pasta",
                                                           ProjetoFonte.situacao == "ativo").order_by(ProjetoFonte.id)):
                drive, _, item = f.identificador.rpartition(":")
                base["vinculos"].append({"drive_id": drive, "item_id": item, "nome": f.rotulo, "identificador": f.identificador, "url": f.url,
                                         "projeto_qa": {"id": f.projeto_id, "nome": nomes_proj.get(f.projeto_id, "")}, "confirmado_por": f.confirmado_por})
    if base["vinculos"]:
        return {**base, "etapa": "vinculo_existente", "pesquisou": False,
                "mensagem": "Um projeto do QA ligado a este projeto JIRA já tem pasta vinculada. A pesquisa por nome não foi feita; confirme a pasta para usá-la aqui."}
    r = sug.sugerir([str(v.get("projeto_nome") or ""), base["projeto_jira"]["nome_de_referencia"]], usuario=usuario)
    return {**base, **r, "etapa": "similaridade" if r["sugestoes"] else "manual", "pesquisou": True,
            "mensagem": "" if r["sugestoes"] else (r["motivo"] + " Use a pesquisa manual ou informe o endereço da pasta.")}
