"""Análise contextual das regras aprovadas — integração mínima das regras com a IA (decisão de 26/11/2026).

O catálogo tem três métodos de verificação (``rules.engine.metodo_verificacao``):

* **determinística** — o validador decide; nada passa por aqui;
* **contextual** — tipo ``analise_contextual``: não há validador; a IA avalia a orientação da regra;
* **híbrida** — o validador decide conformidade/não conformidade e a ``orientacao_ia`` pede um complemento à IA.

O que este módulo faz, reaproveitando o que já existia (provedor, montagem e validação de evidências, auditoria):

1. recebe das rotas as regras APROVADAS e verificadas dos métodos contextual e híbrido, com a versão e o hash aprovados
   (``app.regras_contextuais.disponiveis`` — a mesma fonte que o QA usa; este pacote não conhece o cadastro de regras);
2. encaminha cada regra à especialidade certa (Oracle, ODI ou Contexto), conforme a tecnologia da regra e os tipos de
   arquivo que estão NO ESCOPO da execução. A avaliação é feita pelo serviço de interpretação por IA; os sete agentes do
   pipeline não são alterados nem chamados de novo;
3. valida a resposta: item que cita regra não enviada é descartado; trecho que não está no arquivo citado rebaixa o item a
   hipótese; fato sem evidência é rebaixado (``interpretacao.validar_resposta``);
4. registra na execução (``analises.resumo["contextual"]``): regras e versões disponibilizadas, especialidade responsável,
   critérios avaliados, critérios não avaliados com o motivo, evidências e resultados.

Garantias: nada aqui cria, altera ou remove achados; o resultado é sempre RISCO POTENCIAL ou RECOMENDAÇÃO, classificado como
fato, inferência ou hipótese; ausência de apontamento nunca é apresentada como conformidade; sem IA (não solicitada,
desabilitada ou indisponível) os critérios ficam como NÃO AVALIADOS, com o motivo. Não há acesso a banco de dados externo
nem execução de SQL: a IA recebe só o texto dos arquivos da execução.
"""
from __future__ import annotations

import hashlib
import json
import re
import time

from sqlalchemy.orm import Session

from ...models import Analise
from .. import auditoria, configuracao
from . import interpretacao
from . import provedor as prov

ESQUEMA = "analise_contextual/v1"
AVISO = ("Os itens desta seção são riscos potenciais ou recomendações, a confirmar por uma pessoa: nunca são não conformidade "
         "comprovada. Ausência de apontamento não confirma conformidade.")
# Especialidade que recebe a regra, pelo tipo de arquivo. É o domínio do agente já existente; a avaliação é do serviço de IA.
AGENTES = {"sql": {"agente": "oracle", "nome": "Agente Oracle", "arquivos": "SQL, DDL ou PL/SQL"},
           "odi": {"agente": "odi", "nome": "Agente ODI", "arquivos": "export XML do ODI"},
           "documento": {"agente": "contexto", "nome": "Agente de Contexto", "arquivos": "documento (texto, Word, PDF)"}}
ROTULO_METODO = {"contextual": "Contextual com IA", "hibrida": "Híbrida"}

SISTEMA = """Você avalia arquivos de um projeto de engenharia de dados (Oracle 19c / ODI) da QA Local contra critérios CONTEXTUAIS
aprovados pela equipe, fornecidos entre <regras>. Use SOMENTE as evidências entre <evidencias>. Não invente objetos nem trechos.
Para cada regra, procure nos arquivos o que a orientação pede para observar. Cada apontamento deve citar a regra, a evidência e
o TRECHO exato do arquivo. Classifique cada item como "fato" (o trecho comprova), "inferencia" (interpretação do trecho) ou
"hipotese" (possível problema ainda não confirmado). Você NÃO decide conformidade: aponta riscos potenciais e recomendações.
Em regras com "resultado_do_validador", o validador já decidiu a conformidade: não o contradiga nem o repita; só complemente.
Informe, em "regras", o resultado de CADA regra recebida: "indicio", "sem_indicio" ou "nao_avaliada" (com o motivo).
Responda APENAS com JSON: {"itens": [{"regra": "CODIGO", "tipo": "fato|inferencia|hipotese", "categoria": "inconsistencia|recomendacao",
"texto": "...", "trecho": "trecho exato do arquivo", "evidencias": ["E1"], "objetos": [], "impacto": "...", "falta_confirmar": "..."}],
"regras": [{"regra": "CODIGO", "resultado": "indicio|sem_indicio|nao_avaliada", "motivo": "..."}], "limitacoes": ["..."]}"""


def destinos(verificacao: dict) -> list[str]:
    """Tipos de arquivo (e, por eles, a especialidade) que recebem a regra."""
    v = verificacao or {}
    if v.get("tipo") == "analise_contextual":
        return {"oracle": ["sql"], "odi": ["odi"], "documento": ["documento"]}.get(str(v.get("tecnologia") or "todas").lower(),
                                                                              ["sql", "odi", "documento"])
    alvos = [str(a).upper() for a in v.get("alvo") or []]
    odi, ora = [a for a in alvos if a.startswith("ODI_")], [a for a in alvos if not a.startswith("ODI_")]
    if v.get("tipo") == "descricao_odi_obrigatoria" or str(v.get("criterio") or "").startswith("odi_") or (odi and not ora):
        return ["odi"]
    if v.get("tipo") == "padrao_proibido":
        return [t for t in ("sql", "odi") if t in (v.get("escopo") or ["sql", "odi"])]
    return ["sql", "odi"] if odi and ora else ["sql"]


def _sem_avaliacao(regras: list[dict], motivo: str) -> list[dict]:
    return [{**_publica(r), "situacao": "nao_avaliada", "resultado": None, "motivo": motivo, "itens": [],
             "agentes": [{**_agente(t), "situacao": "nao_avaliada", "motivo": motivo} for t in r["destinos"]]} for r in regras]


def _publica(r: dict) -> dict:
    return {k: r[k] for k in ("id", "codigo", "titulo", "versao", "hash_conteudo", "metodo", "metodo_rotulo", "orientacao")}


def _agente(tipo: str) -> dict:
    return {"agente": AGENTES[tipo]["agente"], "nome": AGENTES[tipo]["nome"], "arquivos": AGENTES[tipo]["arquivos"]}


def _norm(texto: str) -> str:
    return re.sub(r"\s+", " ", texto or "").strip().casefold()


def _brutos(texto: str) -> dict:
    m = re.search(r"\{.*\}", texto or "", re.S)
    try:
        d = json.loads(m.group(0)) if m else {}
    except ValueError:
        d = {}
    return d if isinstance(d, dict) else {}


def _resultado(regras: list[dict], linhas: list[dict], itens: list[dict], **extra) -> dict:
    cont = {s: sum(1 for x in linhas if x["situacao"] == s) for s in ("avaliada", "nao_avaliada", "nao_aplicavel")}
    return {"esquema": ESQUEMA, "aviso": AVISO, "regras": linhas, "itens": itens,
            "resumo": {"disponibilizadas": len(regras), "avaliadas": cont["avaliada"], "nao_avaliadas": cont["nao_avaliada"],
                       "nao_aplicaveis": cont["nao_aplicavel"], "itens": len(itens),
                       "por_tipo": {t: sum(1 for i in itens if i["tipo"] == t) for t in interpretacao.TIPOS}},
            "limitacoes": [], "descartados": [], **extra}


def registrar(db: Session, an: Analise, regras: list[dict] | None, *, solicitada: bool, usuario: str = "", provedor=None,
              cfg: configuracao.ConfigIA | None = None, compat: dict | None = None, gravar: bool = True) -> dict:
    """Avalia (ou registra que não avaliou) os critérios contextuais nesta execução e grava em ``resumo["contextual"]``.
    ``regras``: seleção pronta de ``app.regras_contextuais.disponiveis``. Nunca derruba a análise: qualquer falha vira
    "não avaliado", com o motivo."""
    try:
        res = _executar(db, an, list(regras or []), solicitada=solicitada, usuario=usuario, provedor=provedor, cfg=cfg, compat=compat)
    except Exception as e:  # a análise determinística já está gravada e continua válida
        res = _resultado([], [], [], situacao="indisponivel", solicitada=solicitada, modo=None, provedor=None, modelo=None, simulado=False,
                         motivo=f"Falha ao preparar a análise contextual: {type(e).__name__}: {e}"[:400])
    if gravar:
        an.resumo = {**(an.resumo or {}), "contextual": res}
        db.commit()
    return res


def _executar(db: Session, an: Analise, regras: list[dict], *, solicitada: bool, usuario: str, provedor, cfg, compat) -> dict:
    cfg = cfg or configuracao.ia()
    base = {"solicitada": bool(solicitada), "modo": cfg.modo, "provedor": None, "modelo": None, "simulado": False, "motivo": ""}
    if not regras:
        return _resultado(regras, [], [], **{**base, "situacao": "sem_regras",
                                             "motivo": "Não há regras aprovadas dos métodos Contextual com IA ou Híbrida."})
    if not solicitada:
        motivo = "A análise foi executada sem IA: os critérios contextuais não foram avaliados."
        return _resultado(regras, _sem_avaliacao(regras, motivo), [], **{**base, "situacao": "nao_solicitada", "motivo": motivo})
    p = provedor or prov.obter(cfg)
    base.update(modo=getattr(p, "modo", cfg.modo), provedor=p.nome, modelo=p.modelo, simulado=getattr(p, "modo", "") == "simulado")
    ok, porque = p.disponivel()
    if not ok:
        motivo = f"IA indisponível: {porque} Os critérios contextuais não foram avaliados."
        return _resultado(regras, _sem_avaliacao(regras, motivo), [], **{**base, "situacao": "indisponivel", "motivo": motivo})

    evid, notas = interpretacao.montar_evidencias(db, an.projeto_id, an.id, None, incluir_oracle=False, max_evidencias=cfg.max_evidencias,
                                                  max_caracteres=cfg.max_caracteres, compat=compat, incluir_filhos=True)
    conhecidos = interpretacao._objetos_conhecidos(db, an.projeto_id, evid, None)
    validador = {u.get("id"): u for u in (an.regras_utilizadas or [])}
    por_regra: dict[str, list[dict]] = {r["codigo"]: [] for r in regras}
    itens, descartados, limitacoes = [], [], list(notas)
    for tipo in ("sql", "odi", "documento"):
        do_tipo = [r for r in regras if tipo in r["destinos"]]
        if not do_tipo:
            continue
        ev = [e for e in evid if e["tipo"] == tipo]
        if not ev:
            for r in do_tipo:
                por_regra[r["codigo"]].append({**_agente(tipo), "situacao": "nao_aplicavel", "evidencias": [],
                                               "motivo": f"nenhum arquivo do tipo {AGENTES[tipo]['arquivos']} entre os arquivos desta análise"})
            continue
        limitacoes += [f"Arquivo {e['referencia']} enviado só em parte à IA (limite de tamanho): o restante não foi avaliado."
                       for e in ev if e.get("parcial")]
        carga = []
        for r in do_tipo:
            linha = {"codigo": r["codigo"], "versao": r["versao"], "titulo": r["titulo"], "metodo": r["metodo"], "orientacao": r["orientacao"]}
            if r["metodo"] == "hibrida":
                u = validador.get(r["id"]) or {}
                linha["resultado_do_validador"] = {"situacao": u.get("situacao", "nao_registrado"), "avaliados": u.get("avaliados", 0),
                                                   "violacoes": u.get("violacoes", 0)}
            carga.append(linha)
        mensagem = ("<regras>\n" + json.dumps(carga, ensure_ascii=False) + "\n</regras>\n<evidencias>\n"
                    + json.dumps([{k: e[k] for k in ("id", "tipo", "fonte", "referencia", "texto")} for e in ev], ensure_ascii=False)
                    + "\n</evidencias>")
        det = {"provedor": p.nome, "modelo": p.modelo, "agente": AGENTES[tipo]["agente"], "analise_id": an.id, "projeto_id": an.projeto_id,
               "regras": [f"{r['codigo']}@v{r['versao']}" for r in do_tipo], "evidencias": [e["id"] for e in ev],
               "hash_contexto": hashlib.sha256(mensagem.encode()).hexdigest()[:16]}
        t0 = time.perf_counter()

        def falhou(motivo: str, resultado: str) -> None:
            auditoria.registrar("ia", "analise_contextual", resultado=resultado, modo=base["modo"], usuario=usuario,
                                alvo=f"projeto {an.projeto_id} / análise {an.id}", duracao_ms=int((time.perf_counter() - t0) * 1000),
                                detalhes={**det, "erro": motivo[:300]})
            for r in do_tipo:
                por_regra[r["codigo"]].append({**_agente(tipo), "situacao": "nao_avaliada", "motivo": motivo, "evidencias": [e["id"] for e in ev]})

        try:
            texto = p.completar(SISTEMA, mensagem, max_tokens=3000)
        except Exception as e:
            falhou(f"falha do provedor de IA ({type(e).__name__}: {e})"[:300], "erro")
            continue
        val = interpretacao.validar_resposta(texto, ev, conhecidos)
        if not val["valida"]:
            falhou(f"resposta da IA descartada ({val['erro']})", "resposta_invalida")
            continue
        bruto = _brutos(texto)
        brutos_itens = bruto.get("itens") or []
        declarado = {str(x.get("regra") or "").upper(): x for x in bruto.get("regras") or [] if isinstance(x, dict)}
        enviados = {r["codigo"].upper(): r for r in do_tipo}
        textos = {e["id"]: e for e in ev}
        achou: dict[str, int] = {}
        for it in val["itens"]:
            b = brutos_itens[int(it["id"][2:]) - 1]
            cod = str(b.get("regra") or "").upper()
            if cod not in enviados:
                descartados.append({"texto": it["texto"][:300], "motivo": f"o item cita uma regra que não foi disponibilizada ({cod or 'nenhuma'})"})
                continue
            r = enviados[cod]
            trecho = " ".join(str(b.get("trecho") or "").split())[:400]
            onde = next((textos[x] for x in it["evidencias"] if trecho and _norm(trecho) in _norm(textos[x]["texto"])), None)
            motivos, tipo_item, status = list(it["validacao"]["motivos"]), it["tipo"], it["validacao"]["status"]
            if onde is None:   # sem trecho localizável não há fato nem inferência: fica como hipótese a confirmar
                motivos.append("trecho não localizado nos arquivos citados" if trecho else "item sem trecho do arquivo")
                tipo_item, status = "hipotese", "rebaixado"
            categoria = "recomendacao" if b.get("categoria") == "recomendacao" else "inconsistencia"
            itens.append({"id": f"RC{len(itens) + 1}", "regra": r["codigo"], "regra_id": r["id"], "regra_versao": r["versao"], "metodo": r["metodo"],
                          "agente": AGENTES[tipo]["agente"], "agente_nome": AGENTES[tipo]["nome"], "tipo": tipo_item,
                          "tipo_declarado": it.get("tipo_declarado"), "categoria": categoria,
                          "apresentacao": "recomendacao" if categoria == "recomendacao" else "risco_potencial",
                          "texto": it["texto"], "trecho": trecho if onde is not None else "", "evidencias": it["evidencias"],
                          "arquivo": onde["referencia"] if onde is not None else None, "artefato_id": onde.get("artefato_id") if onde is not None else None,
                          "impacto": str(b.get("impacto") or "")[:400], "falta_confirmar": str(b.get("falta_confirmar") or "")[:400],
                          "validacao": {"status": status, "motivos": motivos}, "origem": "ia"})
            achou[cod] = achou.get(cod, 0) + 1
        limitacoes += val["limitacoes"]
        for r in do_tipo:
            cod, d = r["codigo"].upper(), declarado.get(r["codigo"].upper()) or {}
            linha = {**_agente(tipo), "evidencias": [e["id"] for e in ev], "arquivos": [e["referencia"] for e in ev]}
            if achou.get(cod):
                linha.update(situacao="avaliada", resultado="indicios", motivo="")
            elif d.get("resultado") == "sem_indicio":
                linha.update(situacao="avaliada", resultado="sem_indicio", motivo="")
            else:
                linha.update(situacao="nao_avaliada", resultado=None, motivo=str(d.get("motivo") or "a IA não devolveu resultado para este critério")[:300])
            por_regra[r["codigo"]].append(linha)
        auditoria.registrar("ia", "analise_contextual", resultado="ok", modo=base["modo"], usuario=usuario,
                            alvo=f"projeto {an.projeto_id} / análise {an.id}", duracao_ms=int((time.perf_counter() - t0) * 1000),
                            detalhes={**det, "itens": sum(achou.values()), "descartados": len(descartados)})

    linhas = []
    for r in regras:
        ag = por_regra[r["codigo"]]
        if any(a["situacao"] == "avaliada" for a in ag):
            situacao = "avaliada"
            resultado = "indicios" if any(a.get("resultado") == "indicios" for a in ag) else "sem_indicio"
        else:
            situacao, resultado = ("nao_aplicavel" if ag and all(a["situacao"] == "nao_aplicavel" for a in ag) else "nao_avaliada"), None
        pend = [f"{a['nome']}: {a['motivo']}" for a in ag if a["situacao"] != "avaliada" and a.get("motivo")]
        linhas.append({**_publica(r), "situacao": situacao, "resultado": resultado, "motivo": "; ".join(pend),
                       "itens": [i["id"] for i in itens if i["regra"] == r["codigo"]], "agentes": ag,
                       **({"resultado_do_validador": {k: (validador.get(r["id"]) or {}).get(k) for k in ("situacao", "avaliados", "violacoes")}}
                          if r["metodo"] == "hibrida" else {})})
    res = _resultado(regras, linhas, itens, **{**base, "situacao": "executada"})
    res["limitacoes"] = list(dict.fromkeys(limitacoes))
    res["descartados"] = descartados
    res["evidencias"] = interpretacao._resumo([e for e in evid if e["tipo"] in AGENTES])
    return res


def markdown(c: dict | None) -> list[str]:
    """Trecho do relatório integrado."""
    if not c or c.get("situacao") == "sem_regras":
        return []
    L = ["", "### Análise contextual das regras (riscos potenciais e recomendações)", "", f"_{AVISO}_", ""]
    if c.get("situacao") != "executada":
        L.append(f"**Critérios contextuais não avaliados.** {c.get('motivo')}")
    L += ["", "| Regra | Versão | Método | Especialidade | Situação | Motivo |", "|---|---|---|---|---|---|"]
    rot = {"avaliada": "Avaliada", "nao_avaliada": "Não avaliada", "nao_aplicavel": "Não aplicável a esta análise"}
    for r in c.get("regras") or []:
        res = {"indicios": f" — {len(r['itens'])} apontamento(s)", "sem_indicio": " — sem indício (não confirma conformidade)"}.get(r.get("resultado"), "")
        L.append(f"| {r['codigo']} | v{r['versao']} | {r['metodo_rotulo']} | {', '.join(a['nome'] for a in r['agentes'])} | "
                 f"{rot.get(r['situacao'], r['situacao'])}{res} | {(r.get('motivo') or '').replace('|', '/')} |")
    for i in c.get("itens") or []:
        L.append(f"- [{i['tipo']}] {i['regra']} v{i['regra_versao']} — {i['texto']}"
                 + (f" _(arquivo {i['arquivo']}: «{i['trecho']}»)_" if i.get("arquivo") else " _(sem trecho localizado)_"))
    return L
