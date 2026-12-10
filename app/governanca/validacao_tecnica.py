"""Validação técnica: prova, com casos positivos e negativos, que o validador de uma regra faz o que o critério pede.

Aprovar a regra confirma o CRITÉRIO; validar tecnicamente confirma o CÓDIGO que o verifica. São registros diferentes.

Os casos vêm de DUAS origens, sempre executadas sobre o critério da versão que está sendo validada:

* ``dados/casos_validacao.yaml`` (artefatos sintéticos, por código de regra); e
* os EXEMPLOS da própria regra (``exemplo_conforme`` / ``exemplo_nao_conforme``), quando são SQL que o validador consegue
  avaliar. É o que impede o texto aprovado de dizer uma coisa e o critério executado fazer outra: se o exemplo conforme da
  regra viola o critério (ou o exemplo não conforme passa), a validação REPROVA e a regra não entra no QA.

A execução usa exatamente as funções que a
análise usa — detecção, extração, catálogo, diagnósticos e ``rules.engine.avaliar`` — mas tudo em memória: não cria
projeto, não grava arquivo e não toca no banco. Este módulo só calcula; quem grava o resultado é ``cadastro``.
"""
from __future__ import annotations

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path

import yaml

ARQUIVO_CASOS = Path(__file__).parent / "dados" / "casos_validacao.yaml"
TIPOS_DE_CASO = ("positivo", "negativo", "nao_aplicavel")


@lru_cache(maxsize=1)
def _casos() -> dict:
    return yaml.safe_load(ARQUIVO_CASOS.read_text(encoding="utf-8"))


ORIGEM_CATALOGO, ORIGEM_EXEMPLO = "catalogo_de_casos", "exemplo_da_regra"
_memo_exemplos: dict[str, tuple[list[dict], list[str]]] = {}  # só resultado de cálculo puro (critério + exemplos)
_INICIO_DE_COMANDO = re.compile(r"\n(?=[ \t]*CREATE\b)", re.IGNORECASE)


def _trechos(texto: str) -> list[str]:
    """Um exemplo por comando ``CREATE`` iniciado em linha própria (o texto inteiro, se houver um só)."""
    return [t.strip() for t in _INICIO_DE_COMANDO.split((texto or "").strip()) if t.strip()]


def casos_dos_exemplos(conteudo: dict | None) -> tuple[list[dict], list[str]]:
    """Casos derivados dos exemplos da regra e a lista dos exemplos que NÃO viraram caso (o validador não avalia nenhum
    objeto neles — texto livre, nome solto, objeto de outro tipo ou critério que depende de declaração de escopo)."""
    c = conteudo or {}
    verificacao = c.get("verificacao") or {}
    chave = json.dumps([verificacao, c.get("exemplo_conforme") or "", c.get("exemplo_nao_conforme") or ""], sort_keys=True, default=str)
    if chave in _memo_exemplos:
        return _memo_exemplos[chave]
    casos, fora = [], []
    for campo, tipo, rotulo in (("exemplo_conforme", "positivo", "Exemplo conforme"), ("exemplo_nao_conforme", "negativo", "Exemplo não conforme")):
        for i, trecho in enumerate(_trechos(c.get(campo) or ""), start=1):
            artefatos = [{"nome": f"{campo}_{i}.sql", "conteudo": trecho}]
            try:
                avaliados = avaliar_em_memoria(verificacao, artefatos).avaliados
            except Exception:  # exemplo que o leitor de artefatos não entende não é caso de teste
                avaliados = 0
            if not avaliados:
                fora.append(f"{rotulo} {i}: «{trecho[:80]}»")
                continue
            casos.append({"nome": f"{rotulo} {i} da regra: {trecho[:80]}", "tipo": tipo, "artefatos": artefatos,
                          "origem": ORIGEM_EXEMPLO, **({"qualquer_violacao": True} if tipo == "negativo" else {})})
    if len(_memo_exemplos) > 500:
        _memo_exemplos.clear()
    _memo_exemplos[chave] = (casos, fora)
    return casos, fora


def casos_da_regra(codigo: str, conteudo: dict | None = None) -> dict:
    """Casos do catálogo de casos (por código) e, quando ``conteudo`` é informado, os derivados dos exemplos da regra."""
    r = (_casos().get("regras") or {}).get(codigo) or {}
    fixos = [{**c, "origem": ORIGEM_CATALOGO} for c in r.get("casos") or []]
    derivados, fora = casos_dos_exemplos(conteudo) if conteudo is not None else ([], [])
    return {"casos": fixos + derivados, "ressalvas": r.get("ressalvas") or [], "exemplos_nao_executaveis": fora,
            "do_catalogo": len(fixos), "dos_exemplos": len(derivados)}


def suficientes(codigo: str, conteudo: dict | None = None) -> bool:
    tipos = [c["tipo"] for c in casos_da_regra(codigo, conteudo)["casos"]]
    return "positivo" in tipos and "negativo" in tipos


def conferir_exemplos(conteudo: dict) -> list[str]:
    """Avisos, na hora de cadastrar ou propor: exemplos da regra que contradizem o critério informado. Não grava nada."""
    avisos = []
    casos, _ = casos_dos_exemplos(conteudo)
    for caso in casos:
        res = _executar_caso(conteudo.get("verificacao") or {}, caso)
        if not res["aprovado"]:
            avisos.append(("O exemplo CONFORME viola o critério informado: " if caso["tipo"] == "positivo"
                           else "O exemplo NÃO CONFORME é aceito pelo critério informado: ") + caso["artefatos"][0]["conteudo"][:120]
                          + ". Texto e critério da regra estão em contradição; a validação técnica reprovaria esta versão.")
    return avisos


def avaliar_em_memoria(verificacao: dict, artefatos: list[dict]):
    """Roda o validador sobre artefatos dados como texto. Devolve o resultado do motor (avaliados, violações)."""
    from ..analysis import catalogo as cat_mod
    from ..analysis import diagnosticos
    from ..ingestion.detectors import detectar
    from ..ingestion.extractors import extrair
    from ..models import Artefato, ObjetoTecnico
    from ..rules import nomenclatura
    from ..rules.engine import avaliar

    arts, objs = [], []
    for i, a in enumerate(artefatos, start=1):
        conteudo = a["conteudo"].encode("utf-8")
        det = detectar(a["nome"], conteudo)
        res = extrair(det.tipo, conteudo)
        arts.append(Artefato(id=i, projeto_id=0, nome_original=a["nome"], caminho_relativo="", sha256=hashlib.sha256(conteudo).hexdigest(),
                             tipo_detectado=det.tipo, status_extracao=res.status, texto_extraido=res.texto or "",
                             metadados=dict(res.metadados or {})))
        for o in res.objetos:
            objs.append(ObjetoTecnico(id=len(objs) + 1, projeto_id=0, artefato_id=i, plataforma=o.get("plataforma", "oracle"), tipo=o["tipo"],
                                      esquema=o.get("esquema", ""), nome=o.get("nome") or "(sem nome)", linha=o.get("linha"),
                                      detalhes=o.get("detalhes", {})))
    cat = cat_mod.construir(arts, objs)
    dados = diagnosticos.DadosAnalise(catalogo=cat, fontes=diagnosticos.montar_fontes(cat), nomenclatura=nomenclatura.contexto_de(cat, arts, None))
    diag, _ = diagnosticos.executar(dados)
    return avaliar(verificacao, dados, diag)


def _executar_caso(verificacao: dict, caso: dict) -> dict:
    ev = avaliar_em_memoria(verificacao, caso["artefatos"])
    violacoes = [{"objeto": v.get("objeto") or "", "evidencia": v.get("evidencia") or ""} for v in ev.violacoes]
    objetos = sorted({v["objeto"] for v in violacoes})
    evidencias = " | ".join(v["evidencia"] for v in violacoes)
    if caso["tipo"] == "positivo":
        ok = ev.avaliados >= 1 and not violacoes
        esperado = "ao menos um objeto avaliado e nenhuma violação"
    elif caso["tipo"] == "negativo" and caso.get("qualquer_violacao"):
        ok = ev.avaliados >= 1 and bool(violacoes)
        esperado = "o exemplo não conforme da regra deve ser apontado como violação"
    elif caso["tipo"] == "negativo":
        faltam = [t for t in caso.get("evidencia_contem") or [] if t not in evidencias]
        ok = ev.avaliados >= 1 and objetos == sorted(caso.get("objetos") or []) and not faltam
        esperado = "violação em " + ", ".join(caso.get("objetos") or []) + (
            "; evidência contendo " + ", ".join(f"«{t}»" for t in caso.get("evidencia_contem") or []) if caso.get("evidencia_contem") else "")
    else:
        ok = ev.avaliados == 0 and not violacoes
        esperado = "nenhum objeto aplicável: sem violação e sem conformidade presumida"
    return {"nome": caso["nome"], "tipo": caso["tipo"], "origem": caso.get("origem") or ORIGEM_CATALOGO,
            "artefatos_texto": (caso["artefatos"][0]["conteudo"][:160] if caso.get("origem") == ORIGEM_EXEMPLO else ""),
            "esperado": esperado, "aprovado": bool(ok),
            "obtido": {"avaliados": ev.avaliados, "violacoes": violacoes},
            "artefatos": [{"nome": a["nome"], "sha256": hashlib.sha256(a["conteudo"].encode("utf-8")).hexdigest()} for a in caso["artefatos"]]}


def executar(codigo: str, verificacao: dict, conteudo: dict | None = None) -> dict:
    """Executa todos os casos da regra (catálogo de casos + exemplos da versão informada) sobre o critério informado.
    Não grava nada."""
    doc = casos_da_regra(codigo, conteudo)
    resultados = [_executar_caso(verificacao, c) for c in doc["casos"]]
    pos = [r for r in resultados if r["tipo"] == "positivo"]
    neg = [r for r in resultados if r["tipo"] == "negativo"]
    completos = bool(pos) and bool(neg)
    aprovada = completos and all(r["aprovado"] for r in resultados)
    return {"casos": resultados, "positivos": len(pos), "negativos": len(neg),
            "nao_aplicaveis": len([r for r in resultados if r["tipo"] == "nao_aplicavel"]),
            "reprovados": [r["nome"] for r in resultados if not r["aprovado"]],
            "resultado": "aprovada" if aprovada else "reprovada",
            "motivo": "" if aprovada else ("faltam casos: é preciso ao menos um positivo e um negativo" if not completos
                                           else "caso(s) reprovado(s): " + "; ".join(r["nome"] for r in resultados if not r["aprovado"])),
            "ressalvas": doc["ressalvas"], "origem_dos_casos": _casos().get("origem"),
            "casos_do_catalogo": doc["do_catalogo"], "casos_dos_exemplos": doc["dos_exemplos"],
            "exemplos_nao_executaveis": doc["exemplos_nao_executaveis"]}

# ====================================================================== verificação automática por família de validador
# A comprovação é do VALIDADOR (uma vez por família), não de cada regra — quem aprova um padrão não escreve teste:
#   tipo parametrizável  → casos genéricos do tipo (seção ``tipos`` do arquivo de casos, ou os casos da regra representante);
#   critério do Padrão   → casos do critério (seção ``criterios``), com o estado esperado por objeto;
#   diagnóstico embutido → casos do diagnóstico (seção ``diagnosticos``).
# Além disso, cada VERSÃO aprovada tem os seus parâmetros conferidos e, quando a regra traz exemplos em SQL, eles são
# executados como conferência complementar: exemplo que contradiz o critério impede a ativação.
PARAMETRIZAVEIS = ("nomenclatura", "colunas_obrigatorias", "padrao_proibido", "padrao_obrigatorio", "tipo_dado_proibido",
                   "comentario_obrigatorio", "descricao_odi_obrigatoria", "constraint_nomeada")
ATIVA, FALHA, AGUARDA, LIMITACAO = "ativa", "falha_verificacao", "aguardando_aplicacao", "limitacao"
CONTEXTUAL = "contextual"   # critério sem validador: aprovado e disponível para a análise contextual (IA); nunca "ativa no QA"
FAMILIA_CONTEXTUAL = "tipo:analise_contextual"
LIMITACAO_CONTEXTUAL = ("Critério contextual: não tem validador e não gera conformidade nem não conformidade. Só é avaliado quando a análise é "
                        "executada com IA; o resultado é risco potencial ou recomendação, a confirmar por uma pessoa. Sem IA, a execução "
                        "registra que o critério não foi avaliado. Ausência de apontamento não confirma conformidade.")
NOTA_HIBRIDA = ("Método híbrido: o validador decide conformidade e não conformidade. A orientação para a IA só acrescenta riscos "
                "potenciais ou recomendações nas análises executadas com IA e nunca altera o resultado do validador.")
RESP_APLICACAO = "Aplicação (desenvolvimento)"
RESP_PROPONENTE = "Quem propôs ou aprovou a regra"
LIMITACAO_PADRAO_NOMES = ("Critério do Padrão de Nomenclatura: vale só para objetos novos. O resultado só é conclusivo quando quem executa a "
                          "análise declara, em Nova análise, que os objetos são novos (ou o envio traz a declaração de escopo nomenclatura_qa, "
                          "ou a data de criação no ODI); sem isso, a análise registra aplicabilidade indeterminada, nunca não conformidade.")


def familia_de(verificacao: dict | None) -> str:
    v = verificacao or {}
    if v.get("tipo") == "nomenclatura_padrao":
        return f"criterio:{v.get('criterio')}"
    if v.get("tipo") == "builtin":
        return f"diagnostico:{str(v.get('verificacao') or '').upper()}"
    return f"tipo:{v.get('tipo')}"


def _criterio_do_catalogo(codigo: str) -> dict | None:
    from ..rules import service
    doc = yaml.safe_load(service.CATALOGO_INICIAL.read_text(encoding="utf-8"))
    return next((r["verificacao"] for r in doc["regras"] if str(r["codigo"]).upper() == codigo), None)


def _executar_caso_de_estados(verificacao: dict, caso: dict) -> dict:
    """Critério do Padrão de Nomenclatura: confere o estado de cada objeto esperado (conforme, divergente, indeterminado, inaplicavel)."""
    ev = avaliar_em_memoria({**verificacao, **(caso.get("parametros") or {})}, caso["artefatos"])
    obtido = {r.item.rotulo: r.estado for r in ev.itens}
    linhas, ok = [], True
    for rotulo, esperado in caso["estados"].items():
        achados = [k for k in obtido if k == rotulo] or [k for k in obtido if k.endswith("." + rotulo)]
        real = obtido[achados[0]] if len(achados) == 1 else ("ausente" if not achados else "ambíguo")
        ok = ok and real == esperado
        linhas.append({"objeto": rotulo, "esperado": esperado, "obtido": real, "ok": real == esperado})
    return {"nome": caso["nome"], "tipo": "estados", "origem": "catalogo_de_casos", "aprovado": bool(ok),
            "esperado": "; ".join(f"{x['objeto']}: {x['esperado']}" for x in linhas),
            "obtido": {"avaliados": ev.avaliados, "violacoes": [{"objeto": x["objeto"], "evidencia": f"esperado {x['esperado']}, obtido {x['obtido']}"}
                                                               for x in linhas if not x["ok"]]},
            "estados": linhas,
            "artefatos": [{"nome": a["nome"], "sha256": hashlib.sha256(a["conteudo"].encode("utf-8")).hexdigest()} for a in caso["artefatos"]]}


@lru_cache(maxsize=64)
def comprovar_validador(familia: str) -> dict:
    """Executa os casos da família e diz se o validador está comprovado. Resultado em memória (o código não muda com o
    processo no ar); quem grava a evidência é ``cadastro``."""
    if familia == FAMILIA_CONTEXTUAL:   # não há validador a comprovar: a aplicação só confere os parâmetros da versão
        return {"familia": familia, "disponivel": True, "comprovado": True, "contextual": True, "casos": [], "nota": LIMITACAO_CONTEXTUAL,
                "sem_conforme": "", "motivo": "", "fonte": "critério contextual, avaliado pela IA (integracoes/ia/contextual.py); sem validador"}
    doc = _casos()
    especie, chave = familia.split(":", 1)
    resultados, nota, sem_conforme, fonte = [], "", "", ""
    if especie == "tipo":
        grupos = (doc.get("tipos") or {}).get(chave) or []
        representante = (doc.get("tipos_reaproveitam_casos_da_regra") or {}).get(chave)
        for g in grupos:
            resultados += [{**_executar_caso(g["verificacao"], c), "grupo": g.get("descricao", "")} for c in g["casos"]]
        if representante:
            criterio = _criterio_do_catalogo(representante)
            for c in ((doc.get("regras") or {}).get(representante) or {}).get("casos") or []:
                resultados.append({**_executar_caso(criterio, c), "grupo": f"casos da regra {representante}"})
        fonte = "comportamento descrito do tipo de verificação (rules/engine.py · TIPOS_VERIFICACAO)"
    elif especie == "criterio":
        c = (doc.get("criterios") or {}).get(chave) or {}
        resultados = [_executar_caso_de_estados({"tipo": "nomenclatura_padrao", "criterio": chave}, x) for x in c.get("casos") or []]
        nota, sem_conforme, fonte = c.get("nota", ""), c.get("sem_conforme", ""), c.get("fonte", "")
    else:
        d = (doc.get("diagnosticos") or {}).get(chave) or {}
        resultados = [_executar_caso({"tipo": "builtin", "verificacao": chave}, x) for x in d.get("casos") or []]
        fonte = d.get("descricao", "")
    if not resultados:
        return {"familia": familia, "disponivel": False, "comprovado": False, "casos": [], "fonte": fonte, "nota": nota, "sem_conforme": sem_conforme,
                "motivo": "a aplicação ainda não traz casos de comprovação para este validador"}
    if especie == "criterio":
        esperados = [e["esperado"] for r in resultados for e in r["estados"]]
        completo = "divergente" in esperados and ("conforme" in esperados or bool(sem_conforme))
    else:
        tipos = [r["tipo"] for r in resultados]
        completo = "positivo" in tipos and "negativo" in tipos
    reprovados = [r["nome"] for r in resultados if not r["aprovado"]]
    ok = completo and not reprovados
    return {"familia": familia, "disponivel": True, "comprovado": ok, "casos": resultados, "fonte": fonte, "nota": nota, "sem_conforme": sem_conforme,
            "motivo": "" if ok else ("casos de comprovação incompletos" if not completo else "caso(s) de comprovação reprovado(s): " + "; ".join(reprovados))}


def conferir_parametros(conteudo: dict) -> list[dict]:
    """Conferências dos parâmetros DESTA versão da regra: obrigatórios, expressões, valores e compatibilidade com a tecnologia."""
    from ..rules.engine import ALVOS_ODI, ALVOS_ORACLE, TIPOS_VERIFICACAO, VerificacaoInvalida, validar_verificacao
    v = (conteudo or {}).get("verificacao") or {}
    categoria = (conteudo or {}).get("categoria") or ""
    out = []

    def reg(nome, ok, detalhe=""):
        out.append({"verificacao": nome, "ok": bool(ok), "detalhe": detalhe})

    try:
        v = validar_verificacao(dict(v))
        reg("Tipo de verificação conhecido e parâmetros obrigatórios preenchidos", True, str(v.get("tipo")))
    except VerificacaoInvalida as e:
        reg("Tipo de verificação conhecido e parâmetros obrigatórios preenchidos", False, str(e))
        return out
    tipo = v["tipo"]
    expressoes = [(k, v[k]) for k in ("padrao", "filtro", "filtro_esquema", "filtro_tabela") if v.get(k)] + [("colunas", x) for x in v.get("colunas") or []]
    if expressoes:
        reg("Expressões regulares válidas", True, "; ".join(f"{k}: {x}" for k, x in expressoes))
    for k in ("padrao",):
        if v.get(k) and re.search(v[k], "", re.I):
            reg("A expressão do critério distingue alguma coisa", False, f"'{k}' casa com texto vazio: aceitaria (ou apontaria) qualquer conteúdo")
    alvos = [str(a).upper() for a in v.get("alvo") or []]
    if alvos:
        odi, ora = [a for a in alvos if a in ALVOS_ODI], [a for a in alvos if a in ALVOS_ORACLE]
        if categoria == "odi" and ora:
            reg("Tipo de objeto compatível com a tecnologia da regra", False, f"regra de ODI com objeto(s) Oracle: {', '.join(ora)}")
        elif categoria == "oracle" and odi:
            reg("Tipo de objeto compatível com a tecnologia da regra", False, f"regra de Oracle com objeto(s) ODI: {', '.join(odi)}")
        else:
            reg("Tipo de objeto compatível com a tecnologia da regra", True, ", ".join(alvos))
        if tipo == "padrao_obrigatorio":
            fora = [a for a in alvos if a not in ("PROCEDURE", "FUNCTION", "PACKAGE", "PACKAGE BODY", "TRIGGER", "ODI_PROCEDURE")]
            reg("Operação compatível com o tipo de objeto", not fora, "este tipo só examina o código de programas" + (f"; não se aplica a {', '.join(fora)}" if fora else ""))
        if tipo == "descricao_odi_obrigatoria":
            reg("Operação compatível com o tipo de objeto", not ora, "este tipo só examina objetos ODI" + (f"; não se aplica a {', '.join(ora)}" if ora else ""))
    valores = {"comentario_obrigatorio": lambda: (v.get("nivel") in ("tabela", "coluna", "ambos"), f"nivel = {v.get('nivel')}"),
               "constraint_nomeada": lambda: (set(v.get("tipos") or []) <= {"PK", "FK", "UK", "CK"}, f"tipos = {v.get('tipos') or 'todos'}"),
               "tipo_dado_proibido": lambda: (all(isinstance(x, str) and x.strip() for x in v.get("tipos") or []), f"tipos = {v.get('tipos')}"),
               "padrao_proibido": lambda: (set(v.get("escopo") or ["sql", "odi"]) <= {"sql", "odi"}, f"escopo = {v.get('escopo') or ['sql', 'odi']}"),
               "nomenclatura": lambda: (v.get("max_tamanho") in (None, "") or (isinstance(v.get("max_tamanho"), int) and v["max_tamanho"] > 0),
                                        f"max_tamanho = {v.get('max_tamanho')}"),
               "colunas_obrigatorias": lambda: (set((v.get("tipos_coluna") or {})) <= set(v.get("colunas") or []), "tipos_coluna referem-se às colunas exigidas")}
    if tipo in valores:
        ok, det = valores[tipo]()
        reg("Valores dos parâmetros compatíveis com o tipo de verificação", ok, det)
    if tipo == "analise_contextual":
        reg("Orientação descreve o que deve ser observado", True, f"{len(v['orientacao'].strip())} caracteres")
        reg("Tecnologia define os arquivos e o agente que recebem a regra", True, str(v.get("tecnologia") or "todas").lower())
    elif v.get("orientacao_ia"):
        reg("Orientação para a IA presente (método híbrido)", True, "a IA complementa; o resultado do validador não muda")
    desconhecidos = sorted(set(v) - set(TIPOS_VERIFICACAO[tipo]["parametros"]) - {"tipo", "fonte", "pendencias", "verificacao", "criterio", "orientacao_ia"})
    reg("Sem parâmetros que o validador ignora", not desconhecidos, ("ignorado(s): " + ", ".join(desconhecidos)) if desconhecidos else "todos os parâmetros são lidos pelo validador")
    return out


def verificar_versao(codigo: str, conteudo: dict) -> dict:
    """Verificação automática de uma versão de regra. Não grava nada."""
    verificacao = (conteudo or {}).get("verificacao") or {}
    parametros = conferir_parametros(conteudo)
    familia = familia_de(verificacao)
    base = {"familia": familia, "parametros": parametros, "casos": [], "ressalvas": [], "limitacao": "", "exemplos_nao_executaveis": [],
            "casos_do_validador": 0, "casos_da_regra": 0, "casos_dos_exemplos": 0, "origem_dos_casos": _casos().get("origem")}

    def fim(categoria, motivo, proxima, responsavel, acao_do_aprovador=False, **extra):
        casos = extra.pop("casos", base["casos"])
        return {**base, **extra, "casos": casos, "categoria": categoria,
                "resultado": "aprovada" if categoria in (ATIVA, CONTEXTUAL) else ("indisponivel" if categoria == AGUARDA else "reprovada"),
                "motivo": motivo, "proxima_acao": proxima, "responsavel": responsavel, "acao_do_aprovador": acao_do_aprovador,
                "positivos": len([c for c in casos if c["tipo"] == "positivo"]), "negativos": len([c for c in casos if c["tipo"] == "negativo"]),
                "nao_aplicaveis": len([c for c in casos if c["tipo"] == "nao_aplicavel"]), "reprovados": [c["nome"] for c in casos if not c["aprovado"]]}

    ruins = [p for p in parametros if not p["ok"]]
    if ruins:
        return fim(FALHA, "parâmetros da regra inválidos — " + "; ".join(f"{p['verificacao']}: {p['detalhe']}" for p in ruins),
                   "Corrigir os parâmetros numa nova proposta de alteração e aprovar de novo.", RESP_PROPONENTE, True)
    val = comprovar_validador(familia)
    if val.get("contextual"):
        return fim(CONTEXTUAL, "Critério contextual: não gera conformidade nem não conformidade. É avaliado pela IA nas análises executadas "
                               "com IA, e o resultado aparece como risco potencial ou recomendação.",
                   "Nenhuma. Para a regra ser avaliada, a análise precisa ser executada com a opção de IA.", "", limitacao=LIMITACAO_CONTEXTUAL)
    casos = [{**c, "papel": "comprovação do validador"} for c in val["casos"]]
    limitacao = " ".join(x for x in (LIMITACAO_PADRAO_NOMES if familia.startswith("criterio:") else "", val["nota"], val["sem_conforme"],
                                     NOTA_HIBRIDA if verificacao.get("orientacao_ia") else "") if x)
    comum = {"casos": casos, "casos_do_validador": len(casos), "limitacao": limitacao}
    if not val["disponivel"]:
        return fim(AGUARDA, "A aplicação ainda não comprova este validador: " + val["motivo"] + ".",
                   "Nenhuma ação do aprovador é necessária. O desenvolvimento inclui a comprovação deste validador numa próxima versão da aplicação.",
                   RESP_APLICACAO, **comum)
    if not val["comprovado"]:
        return fim(AGUARDA, "O validador não passou na comprovação da própria aplicação — " + val["motivo"] + ".",
                   "Nenhuma ação do aprovador é necessária. O desenvolvimento corrige o validador numa próxima versão da aplicação.", RESP_APLICACAO, **comum)
    # casos registrados para ESTA regra: só valem enquanto o critério é o do catálogo (não representam um critério alterado)
    proprios = []
    fixos = ((_casos().get("regras") or {}).get(codigo) or {})
    from ..rules import service
    original = _criterio_do_catalogo(codigo)
    representa_o_tipo = (_casos().get("tipos_reaproveitam_casos_da_regra") or {}).get(str(verificacao.get("tipo"))) == codigo
    if fixos.get("casos") and not representa_o_tipo and original is not None and service.canonica(original) == service.canonica(verificacao):
        proprios = [{**_executar_caso(verificacao, c), "papel": "caso da regra"} for c in fixos["casos"]]
        base["ressalvas"] = fixos.get("ressalvas") or []
    derivados, fora = casos_dos_exemplos(conteudo)
    exemplos = [{**_executar_caso(verificacao, c), "papel": "exemplo da regra"} for c in derivados]
    comum = {**comum, "casos": casos + proprios + exemplos, "casos_da_regra": len(proprios), "casos_dos_exemplos": len(exemplos), "exemplos_nao_executaveis": fora}
    falhos_ex = [c for c in exemplos if not c["aprovado"]]
    if falhos_ex:
        return fim(FALHA, "exemplo da regra contradiz o critério aprovado — " + "; ".join(
            ("o exemplo CONFORME viola o critério: " if c["tipo"] == "positivo" else "o exemplo NÃO CONFORME é aceito pelo critério: ") + c["artefatos_texto"] for c in falhos_ex),
            "Corrigir o critério ou o exemplo numa nova proposta de alteração e aprovar de novo.", RESP_PROPONENTE, True, **comum)
    falhos_pr = [c for c in proprios if not c["aprovado"]]
    if falhos_pr:
        return fim(AGUARDA, "Caso(s) de teste desta regra reprovado(s): " + "; ".join(c["nome"] for c in falhos_pr) + ".",
                   "Nenhuma ação do aprovador é necessária. O desenvolvimento analisa a divergência entre o validador e o critério.", RESP_APLICACAO, **comum)
    return fim(ATIVA, "", "Nenhuma: a regra será considerada nas próximas análises aplicáveis.", "", **comum)


def testar_criterio(conteudo: dict, amostra: str = "", nome_amostra: str = "amostra.sql") -> dict:
    """Teste opcional de um critério antes de propor ou aprovar. Só calcula; nada é gravado."""
    r = verificar_versao(str((conteudo or {}).get("codigo") or "").upper(), conteudo)
    saida = {k: r[k] for k in ("categoria", "motivo", "proxima_acao", "parametros", "limitacao", "exemplos_nao_executaveis", "familia")}
    saida["exemplos"] = [{"nome": c["nome"], "tipo": c["tipo"], "aprovado": c["aprovado"], "esperado": c["esperado"], "obtido": c["obtido"]}
                         for c in r["casos"] if c.get("papel") == "exemplo da regra"]
    saida["validador_comprovado"] = r["categoria"] != AGUARDA
    if (amostra or "").strip() and all(p["ok"] for p in r["parametros"]):
        ev = avaliar_em_memoria(conteudo["verificacao"], [{"nome": nome_amostra, "conteudo": amostra}])
        saida["amostra"] = {"avaliados": ev.avaliados, "violacoes": [{"objeto": x.get("objeto") or "", "evidencia": x.get("evidencia") or ""} for x in ev.violacoes],
                            "estados": [{"objeto": i.item.rotulo, "estado": i.estado} for i in ev.itens], "observacao": ev.nao_verificado or ""}
    return saida
