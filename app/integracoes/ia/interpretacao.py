"""Interpretação contextual assistida por IA, com validação das respostas.

Regras de confiabilidade aplicadas DEPOIS da resposta (independentes do provedor):
  * todo item é ``fato`` (comprovado por evidência citada), ``inferencia`` ou ``hipotese``;
  * evidência citada que não existe é removida; ``fato`` sem evidência válida é rebaixado a ``hipotese``;
  * objeto de banco citado que não aparece em nenhuma evidência nem nos metadados é marcado como
    "objeto não evidenciado" e o item é rebaixado a ``hipotese`` (a IA não pode inventar tabelas/colunas);
  * resposta inválida ou incompleta não derruba a análise: vira limitação registrada.
A IA não cria achados, não aprova regras e não altera artefatos. Política de dados: metadados Oracle só vão
a um provedor EXTERNO com ``IA_ENVIAR_METADADOS_ORACLE=true``; o provedor simulado é local.
"""
from __future__ import annotations

import hashlib
import json
import re
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...models import Achado, Artefato, ArtefatoOrigem, ObjetoTecnico
from .. import auditoria, configuracao
from ..compat import situacao_origens
from . import provedor as prov

TIPOS = ("fato", "inferencia", "hipotese")
CATEGORIAS = ("regra_negocio", "requisito_x_sql", "mapeamento_odi", "inconsistencia", "correlacao", "recomendacao", "explicacao")
IDENT = re.compile(r"\b(?:[A-Z][A-Z0-9_$#]*\.)?[A-Z][A-Z0-9$#]*_[A-Z0-9_$#]{2,}\b")

SISTEMA = """Você analisa evidências de um projeto de engenharia de dados (Oracle 19c / ODI) da QA Local.
Use SOMENTE as evidências fornecidas entre <evidencias>. Não invente tabelas, colunas, relacionamentos ou regras.
Classifique cada item como:
- "fato": comprovado por ao menos uma evidência citada;
- "inferencia": conclusão obtida por interpretação das evidências citadas;
- "hipotese": possível inconsistência ainda não validada.
Quando não houver evidência suficiente, registre a limitação em "limitacoes".
Responda APENAS com JSON: {"itens": [{"tipo": "fato|inferencia|hipotese", "categoria": "regra_negocio|requisito_x_sql|
mapeamento_odi|inconsistencia|correlacao|recomendacao|explicacao", "texto": "...", "evidencias": ["E1"], "objetos": ["ESQ.OBJ"]}],
"limitacoes": ["..."]}"""


def montar_evidencias(db: Session, projeto_id: int, analise_id: int | None, oracle: dict | None, *, incluir_oracle: bool,
                      max_evidencias: int, max_caracteres: int, compat: dict | None = None,
                      incluir_filhos: bool = False) -> tuple[list[dict], list[str]]:
    """``incluir_filhos``: também os arquivos que estão dentro de pacotes ZIP (usado pela análise contextual das regras)."""
    evid: list[dict] = []
    notas: list[str] = []
    compat = compat or situacao_origens(db)          # verificação explícita antes de ler a tabela da 0060
    if compat["origem_rastreavel"]:
        origens = {o.artefato_id: o.fonte for o in db.scalars(select(ArtefatoOrigem).where(ArtefatoOrigem.projeto_id == projeto_id))}
    else:                                            # esquema < 60: todo artefato veio por Upload (ver compat.py)
        origens = {}
        notas.append(compat["limitacao"])
    orc = max_caracteres
    q = select(Artefato).where(Artefato.projeto_id == projeto_id)
    if not incluir_filhos:
        q = q.where(Artefato.pai_id.is_(None))
    escopo = _escopo(db, analise_id)     # só os arquivos efetivamente analisados nesta execução vão para a IA
    if escopo is not None:
        q = q.where(Artefato.id.in_(escopo))
    arts = db.scalars(q.order_by(Artefato.id)).all()
    for a in arts:
        tipo = "documento" if a.tipo_detectado in ("markdown", "texto", "docx", "pdf") else \
            "sql" if a.tipo_detectado in ("sql", "plsql", "ddl") else "odi" if a.tipo_detectado.startswith("odi") else None
        if not tipo or not a.texto_extraido:
            continue
        trecho = a.texto_extraido[: min(6000, max(0, orc))]
        if not trecho:
            notas.append("Limite de contexto atingido: nem todos os documentos foram enviados à IA.")
            break
        orc -= len(trecho)
        evid.append({"id": "", "tipo": tipo, "fonte": origens.get(a.id, "upload"), "referencia": a.nome_original,
                     "artefato_id": a.id, "texto": trecho, "parcial": len(a.texto_extraido) > len(trecho)})
    if analise_id:
        for ac in db.scalars(select(Achado).where(Achado.analise_id == analise_id).order_by(Achado.id).limit(40)):
            evid.append({"id": "", "tipo": "achado", "fonte": "qa_deterministico", "referencia": ac.codigo,
                         "classificacao": ac.classificacao, "texto": f"{ac.codigo} — {ac.titulo} [{ac.classificacao}] {ac.objeto}".strip()})
    if oracle:
        if incluir_oracle:
            for r in (oracle.get("resultados") or [])[:60]:
                evid.append({"id": "", "tipo": "oracle", "fonte": f"oracle:{r.get('ambiente')}", "referencia": r.get("id"),
                             "classificacao": r.get("classificacao"), "objeto": f"{r.get('esquema')}.{r.get('objeto')}",
                             "texto": r.get("evidencia", "")})
        else:
            notas.append("Metadados Oracle NÃO enviados à IA externa (IA_ENVIAR_METADADOS_ORACLE=false).")
    if len(evid) > max_evidencias:
        notas.append(f"{len(evid) - max_evidencias} evidência(s) além do limite não foram enviadas.")
        evid = evid[:max_evidencias]
    for n, e in enumerate(evid, start=1):
        e["id"] = f"E{n}"
    return evid, notas


def _escopo(db: Session, analise_id: int | None) -> set[int] | None:
    """Ids dos artefatos registrados no escopo da execução (``None``: análise sem registro de escopo ⇒ projeto inteiro)."""
    if not analise_id:
        return None
    from ... import escopo_analise
    registrados = escopo_analise.da_analise(db, analise_id)
    return None if registrados is None else {x["artefato_id"] for x in registrados}


def _objetos_conhecidos(db: Session, projeto_id: int, evid: list[dict], oracle: dict | None) -> set[str]:
    conhecidos = set()
    for e in evid:
        conhecidos |= set(IDENT.findall(e["texto"].upper()))
    for o in db.scalars(select(ObjetoTecnico).where(ObjetoTecnico.projeto_id == projeto_id)):
        conhecidos.add(o.nome.upper())
        if o.esquema:
            conhecidos.add(f"{o.esquema}.{o.nome}".upper())
    for r in (oracle or {}).get("resultados") or []:
        if r.get("objeto"):
            conhecidos |= {r["objeto"], f"{r.get('esquema')}.{r['objeto']}"}
        conhecidos |= set(r.get("semelhantes") or [])
    return {c.upper() for c in conhecidos} | {c.split(".")[-1].upper() for c in conhecidos}


def validar_resposta(texto: str, evid: list[dict], conhecidos: set[str]) -> dict:
    ids = {e["id"] for e in evid}
    m = re.search(r"\{.*\}", texto or "", re.S)
    if not m:
        return {"valida": False, "erro": "resposta sem JSON", "itens": [], "limitacoes": []}
    try:
        bruto = json.loads(m.group(0))
    except ValueError:
        return {"valida": False, "erro": "JSON inválido", "itens": [], "limitacoes": []}
    if not isinstance(bruto, dict) or not isinstance(bruto.get("itens"), list):
        return {"valida": False, "erro": "resposta incompleta (sem 'itens')", "itens": [],
                "limitacoes": [str(x) for x in (bruto.get("limitacoes") or [])] if isinstance(bruto, dict) else []}
    itens, descartados = [], 0
    for n, it in enumerate(bruto["itens"], start=1):
        if not isinstance(it, dict) or not str(it.get("texto", "")).strip():
            descartados += 1
            continue
        motivos = []
        tipo = it.get("tipo") if it.get("tipo") in TIPOS else None
        if not tipo:
            motivos.append(f"tipo inválido ({it.get('tipo')!r}) tratado como hipótese")
            tipo = "hipotese"
        citadas = [str(x) for x in it.get("evidencias") or []]
        validas = [x for x in citadas if x in ids]
        if len(validas) < len(citadas):
            motivos.append("evidência(s) inexistente(s) removida(s): " + ", ".join(sorted(set(citadas) - set(validas))))
        objetos = {str(o).upper() for o in it.get("objetos") or []} | set(IDENT.findall(str(it["texto"]).upper()))
        sem_base = sorted(o for o in objetos if o not in conhecidos and o.split(".")[-1] not in conhecidos)
        if sem_base:
            motivos.append("objeto(s) sem evidência: " + ", ".join(sem_base))
        rebaixar = (tipo == "fato" and not validas) or (sem_base and tipo != "hipotese")
        if tipo == "fato" and not validas:
            motivos.append("fato sem evidência válida")
        itens.append({"id": f"IA{n}", "tipo": "hipotese" if rebaixar else tipo, "tipo_declarado": it.get("tipo"),
                      "categoria": it.get("categoria") if it.get("categoria") in CATEGORIAS else "outro",
                      "texto": str(it["texto"])[:1200], "evidencias": validas, "objetos": sorted(objetos)[:10],
                      "objetos_sem_evidencia": sem_base,
                      "validacao": {"status": "rebaixado" if rebaixar else ("ajustado" if motivos else "aceito"), "motivos": motivos},
                      "origem": "ia"})
    lim = [str(x)[:500] for x in bruto.get("limitacoes") or [] if str(x).strip()]
    return {"valida": True, "itens": itens, "limitacoes": lim, "descartados": descartados}


def interpretar(db: Session, projeto_id: int, analise_id: int | None, oracle: dict | None, *, usuario: str = "",
                provedor=None, cfg: configuracao.ConfigIA | None = None, compat: dict | None = None) -> dict:
    cfg = cfg or configuracao.ia()
    p = provedor or prov.obter(cfg)
    ok, motivo = p.disponivel()
    base = {"modo": getattr(p, "modo", cfg.modo), "provedor": p.nome, "modelo": p.modelo, "utilizada": False}
    if not ok:
        return {**base, "motivo": motivo, "itens": [], "limitacoes": [motivo]}
    incluir_oracle = (not p.externo) or cfg.enviar_metadados_oracle
    evid, notas = montar_evidencias(db, projeto_id, analise_id, oracle, incluir_oracle=incluir_oracle,
                                    max_evidencias=cfg.max_evidencias, max_caracteres=cfg.max_caracteres, compat=compat)
    if not evid:
        return {**base, "motivo": "Sem evidências textuais no projeto para interpretar.", "itens": [], "limitacoes": notas}
    mensagem = "<evidencias>\n" + json.dumps([{k: e[k] for k in ("id", "tipo", "fonte", "referencia", "texto", "classificacao", "objeto")
                                               if k in e} for e in evid], ensure_ascii=False) + "\n</evidencias>"
    t0 = time.perf_counter()
    det = {"provedor": p.nome, "modelo": p.modelo, "evidencias": [e["id"] for e in evid],
           "tipos_evidencia": sorted({e["tipo"] for e in evid}), "hash_contexto": hashlib.sha256(mensagem.encode()).hexdigest()[:16],
           "metadados_oracle_enviados": bool(oracle) and incluir_oracle, "projeto_id": projeto_id, "analise_id": analise_id}
    try:
        texto = p.completar(SISTEMA, mensagem, max_tokens=3000)
    except Exception as e:  # provedor indisponível não compromete a análise
        auditoria.registrar("ia", "interpretacao", resultado="erro", modo=base["modo"], usuario=usuario, alvo=f"projeto {projeto_id}",
                            duracao_ms=int((time.perf_counter() - t0) * 1000), detalhes={**det, "erro": f"{type(e).__name__}: {e}"[:300]})
        return {**base, "motivo": f"Falha do provedor de IA: {type(e).__name__}: {e}", "itens": [],
                "limitacoes": notas + ["A IA não respondeu; a análise determinística segue válida."], "evidencias": _resumo(evid)}
    val = validar_resposta(texto, evid, _objetos_conhecidos(db, projeto_id, evid, oracle))
    cont = {t: sum(1 for i in val["itens"] if i["tipo"] == t) for t in TIPOS}
    rebaixados = sum(1 for i in val["itens"] if i["validacao"]["status"] == "rebaixado")
    auditoria.registrar("ia", "interpretacao", resultado="ok" if val["valida"] else "resposta_invalida", modo=base["modo"],
                        usuario=usuario, alvo=f"projeto {projeto_id}", duracao_ms=int((time.perf_counter() - t0) * 1000),
                        detalhes={**det, "itens": len(val["itens"]), "por_tipo": cont, "rebaixados": rebaixados,
                                  "erro": val.get("erro")})
    lim = notas + val["limitacoes"] + ([f"Resposta da IA descartada: {val['erro']}."] if not val["valida"] else [])
    return {**base, "utilizada": val["valida"], "motivo": "" if val["valida"] else val["erro"], "itens": val["itens"],
            "contagem": cont, "rebaixados": rebaixados, "limitacoes": lim, "evidencias": _resumo(evid)}


def _resumo(evid: list[dict]) -> list[dict]:
    """Índice das evidências usadas (sem o texto completo)."""
    return [{k: e.get(k) for k in ("id", "tipo", "fonte", "referencia", "classificacao", "objeto") if e.get(k) is not None} for e in evid]
