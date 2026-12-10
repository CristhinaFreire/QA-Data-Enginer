"""Verificações complementares acionadas por gatilhos (doc 51, item 5; decisões de 30/11/2026).

Um APONTAMENTO que é uma HIPÓTESE — plausível, mas não provada — aciona verificações de MÉTODO DIFERENTE do que a gerou:

  estrutural ... DDL e metadados dos artefatos (PK, UK, NOT NULL);
  declarada .... o que o projeto declara (cardinalidade esperada, chave de negócio, granularidade);
  dados ........ amostras em CSV anexadas ao projeto, processadas em memória.

Veredito: confirmada | refutada | inconclusiva. Uma hipótese só é confirmada com evidência positiva e reproduzível;
só é refutada com prova; faltando insumo, é inconclusiva e diz o que é necessário. Hipótese nunca vira não
conformidade sem evidência suficiente.

Limites: nenhuma consulta a banco, rede ou IA. Os dados vêm só de arquivos do escopo da análise. Evidência de dados é
sempre rotulada como AMOSTRA anexada ao projeto (e como dados sintéticos, quando o arquivo se identifica assim): ela
demonstra o comportamento do desenvolvimento diante daqueles dados e nunca afirma nada sobre os dados corporativos.

Declarações reconhecidas (em comentários de SQL ou em documentos do projeto), uma por linha:
  QA-CARDINALIDADE: TABELA_A x TABELA_B = N:1        (1:1 | 1:N | N:1 | N:N — lida da esquerda para a direita)
  QA-CHAVE-NEGOCIO: TABELA = COL1, COL2 | ESCOPO: COL3   (o escopo é opcional: a unicidade vale dentro dele)
  QA-GRANULARIDADE: OBJETO = COL1, COL2               (uma linha por combinação dessas colunas)
Funções puras: recebem dados já lidos e não gravam nada.
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
import unicodedata
from collections import Counter

from ..analysis import diagnosticos
from ..analysis.catalogo import chave

GATILHOS = {
    "G-JOIN-001": {"versao": 1, "titulo": "Multiplicação de registros em JOIN", "severidade": "alta",
                   "hipotese": "a junção multiplica registros em relação à granularidade esperada",
                   "metodos": ["estrutural", "declarada", "dados"]},
    "G-CHAVE-001": {"versao": 1, "titulo": "Duplicidade de chave na carga", "severidade": "alta",
                    "hipotese": "a carga gera mais de uma linha para a mesma chave de negócio",
                    "metodos": ["estrutural", "declarada", "dados"]},
    "G-NOTIN-001": {"versao": 1, "titulo": "NOT IN com valores nulos", "severidade": "media",
                    "hipotese": "a subconsulta do NOT IN pode devolver nulo e a condição deixa de retornar linhas",
                    "metodos": ["estrutural", "dados"]},
}
MAX_HIPOTESES = 200
MAX_LINHAS_AMOSTRA = 200_000
PALAVRAS = {"ON", "WHERE", "JOIN", "LEFT", "RIGHT", "FULL", "INNER", "CROSS", "OUTER", "GROUP", "ORDER", "HAVING", "UNION", "USING",
            "NATURAL", "MINUS", "INTERSECT", "CONNECT", "START", "SET", "VALUES", "SELECT", "AND", "OR", "AS", "WHEN", "THEN", "FETCH"}
_NOME = r'[\w$#".]+'
_RX_DECL_CARD = re.compile(r"QA-CARDINALIDADE\s*:\s*([\w$#.]+)\s*[xX×]\s*([\w$#.]+)\s*=\s*(1:1|1:N|N:1|N:N)", re.I)
_RX_DECL_CHAVE = re.compile(r"QA-CHAVE-NEG[OÓ]CIO\s*:\s*([\w$#.]+)\s*=\s*([\w$#, ]+?)(?:\s*\|\s*ESCOPO\s*:\s*([\w$#, ]+))?\s*$", re.I | re.M)
_RX_DECL_GRAN = re.compile(r"QA-GRANULARIDADE\s*:\s*([\w$#.]+)\s*=\s*([\w$#, ]+?)\s*$", re.I | re.M)
_RX_FROM = re.compile(rf"\bFROM\s+({_NOME})(?:\s+(?:AS\s+)?(\w+))?", re.I)
_RX_JOIN = re.compile(rf"\b((?:(?:LEFT|RIGHT|FULL|INNER)\s+)?(?:OUTER\s+)?JOIN)\s+({_NOME})(?:\s+(?:AS\s+)?(\w+))?\s+ON\b(.*?)"
                      r"(?=\b(?:LEFT|RIGHT|FULL|INNER|CROSS|NATURAL|JOIN|WHERE|GROUP|ORDER|HAVING|UNION|MINUS|INTERSECT|CONNECT)\b|;|$)", re.I | re.S)
_RX_IGUAL = re.compile(r"(\w+)\.(\w+)\s*=\s*(\w+)\.(\w+)")
_RX_NOTIN = re.compile(rf"([\w.]+)\s+NOT\s+IN\s*\(\s*SELECT\s+(?:DISTINCT\s+)?([\w.]+)\s+FROM\s+({_NOME})(?:\s+(?:AS\s+)?(\w+))?(.*?)\)", re.I | re.S)
_SINTETICO = re.compile(r"sint[eé]tic|fict[ií]ci|exemplo|demo|amostra_teste", re.I)


def _sem_acento(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s or "") if unicodedata.category(c) != "Mn")


def _cols(texto: str) -> list[str]:
    return [c.strip().upper() for c in (texto or "").split(",") if c.strip()]


def _id(*partes) -> str:
    return hashlib.sha1("|".join(str(p) for p in partes).encode("utf-8")).hexdigest()[:16]


# ------------------------------------------------------------------ insumos
def declaracoes(artefatos: list) -> dict:
    """O que o projeto declara. Lê o texto de TODOS os artefatos do escopo (SQL com comentários e documentos)."""
    card, chaves, gran = {}, {}, {}
    for a in artefatos:
        texto = getattr(a, "texto_extraido", "") or ""
        if "QA-" not in texto.upper():
            continue
        fonte = {"artefato_id": a.id, "artefato_nome": a.nome_original, "artefato_sha256": a.sha256}
        for m in _RX_DECL_CARD.finditer(texto):
            card[(chave(m.group(1)), chave(m.group(2)))] = {"valor": m.group(3).upper(), "texto": " ".join(m.group(0).split()), **fonte}
        for m in _RX_DECL_CHAVE.finditer(_sem_acento(texto)):
            chaves[chave(m.group(1))] = {"colunas": _cols(m.group(2)), "escopo": _cols(m.group(3) or ""), "texto": " ".join(m.group(0).split()), **fonte}
        for m in _RX_DECL_GRAN.finditer(texto):
            gran[chave(m.group(1))] = {"colunas": _cols(m.group(2)), "texto": " ".join(m.group(0).split()), **fonte}
    return {"cardinalidades": card, "chaves": chaves, "granularidades": gran}


def amostras(csvs: list) -> dict[str, dict]:
    """Amostras em CSV do escopo, por nome de tabela contido no nome do arquivo (mesmo critério do diagnóstico de dados)."""
    out = {}
    for a in csvs:
        texto = getattr(a, "texto_extraido", "") or ""
        if not texto:
            continue
        meta = a.metadados or {}
        linhas = list(csv.reader(io.StringIO(texto), delimiter=meta.get("delimitador", ",")))
        if len(linhas) < 1:
            continue
        cab = [c.strip().upper() for c in linhas[0]]
        out[a.id] = {"artefato_id": a.id, "artefato_nome": a.nome_original, "artefato_sha256": a.sha256, "cabecalho": cab,
                     "linhas": linhas[1:MAX_LINHAS_AMOSTRA + 1], "truncada": len(linhas) - 1 > MAX_LINHAS_AMOSTRA,
                     "sintetico": bool(_SINTETICO.search(_sem_acento(a.nome_original)) or _SINTETICO.search(_sem_acento(texto[:400])))}
    return out


def _amostra_de(tabela: str, am: dict[str, dict]) -> dict | None:
    k = chave(tabela)
    cands = [x for x in am.values() if k and k in x["artefato_nome"].upper()]
    return max(cands, key=lambda x: len(x["linhas"])) if cands else None


def _unica(cat, tabela: str, colunas: set[str]) -> tuple[bool | None, str]:
    """(a tabela é única nessas colunas?, explicação). ``None`` = a DDL não está no escopo."""
    t = cat.tabelas.get(chave(tabela))
    if t is None:
        return None, f"a DDL de {chave(tabela)} não está entre os artefatos"
    for c in t["constraints"]:
        cc = {x.upper() for x in c.get("colunas", [])}
        if c.get("tipo") in ("PK", "UK") and cc and cc <= colunas:
            return True, f"{c['tipo']} de {t['nome']} ({', '.join(sorted(cc))}) está contida nas colunas da junção"
    return False, f"nenhuma PK ou UK de {t['nome']} está contida em ({', '.join(sorted(colunas))})"


def _duplicadas(am: dict, colunas: list[str]) -> tuple[int, int, list[str]] | None:
    """(linhas, linhas que repetem a chave, exemplos) na amostra; ``None`` se a amostra não tem as colunas."""
    if not all(c in am["cabecalho"] for c in colunas):
        return None
    idx = [am["cabecalho"].index(c) for c in colunas]
    cont = Counter(tuple((r[i].strip() if i < len(r) else "") for i in idx) for r in am["linhas"])
    rep = {k: n for k, n in cont.items() if n > 1 and any(k)}
    exemplos = [f"{dict(zip(colunas, k))} × {n}" for k, n in list(rep.items())[:3]]
    return len(am["linhas"]), sum(n - 1 for n in rep.values()), exemplos


def _rotulo_dados(am: dict) -> str:
    return (f"amostra anexada ao projeto ({am['artefato_nome']}, {len(am['linhas'])} linha(s)"
            + ("; DADOS SINTÉTICOS" if am["sintetico"] else "") + ("; amostra truncada" if am["truncada"] else "")
            + "): demonstra o comportamento diante desses dados e não afirma nada sobre os dados corporativos")


def _ev(tipo: str, descricao: str, resultado: str, **extra) -> dict:
    return {"tipo": tipo, "descricao": descricao, "resultado": resultado, **extra}


def _fonte(am: dict | None = None, decl: dict | None = None) -> dict:
    x = am or decl or {}
    return {"artefato_id": x.get("artefato_id"), "artefato_nome": x.get("artefato_nome"), "artefato_sha256": x.get("artefato_sha256")}


def _registro(gatilho: str, alvo: dict, hipotese: str, origem: dict, evidencias: list[dict], veredito: str, justificativa: str,
              requer: str = "") -> dict:
    g = GATILHOS[gatilho]
    return {"id": _id(gatilho, alvo.get("artefato_nome"), alvo.get("objeto"), alvo.get("detalhe")), "gatilho": gatilho, "gatilho_versao": g["versao"],
            "titulo": g["titulo"], "severidade": g["severidade"], "hipotese": hipotese, "origem": origem, "alvo": alvo,
            "evidencias": evidencias, "metodos": sorted({e["tipo"] for e in evidencias}), "veredito": veredito,
            "justificativa": justificativa, "requer": requer, "dados_sinteticos": any(e.get("sintetico") for e in evidencias),
            "bloqueante": False, "coberta_por_unidade": None}


# ------------------------------------------------------------------ G-JOIN-001
def _juncoes(fontes: list) -> list[dict]:
    """Junções com condição de igualdade encontradas nos comandos SQL: tabela juntada, colunas dos dois lados, posição."""
    out = []
    for f in fontes:
        for cmd in f.comandos:
            L = cmd.limpo
            if not re.search(r"\bJOIN\b", L, re.I):
                continue
            apelidos: dict[str, str] = {}
            for m in _RX_FROM.finditer(L):
                tab = chave(m.group(1).replace('"', ""))
                ap = (m.group(2) or "").upper()
                apelidos[tab] = tab
                if ap and ap not in PALAVRAS:
                    apelidos[ap] = tab
            juncoes = list(_RX_JOIN.finditer(L))
            for m in juncoes:
                tab = chave(m.group(2).replace('"', ""))
                ap = (m.group(3) or "").upper()
                apelidos[tab] = tab
                if ap and ap not in PALAVRAS:
                    apelidos[ap] = tab
            for m in juncoes:
                tab = chave(m.group(2).replace('"', ""))
                ap = (m.group(3) or "").upper()
                meus = {tab} | ({ap} if ap and ap not in PALAVRAS else set())
                cols_b, pares = set(), []
                for e in _RX_IGUAL.finditer(m.group(4)):
                    a1, c1, a2, c2 = (x.upper() for x in e.groups())
                    if a1 in meus and a2 not in meus:
                        cols_b.add(c1); pares.append((apelidos.get(a2, a2), c2, c1))
                    elif a2 in meus and a1 not in meus:
                        cols_b.add(c2); pares.append((apelidos.get(a1, a1), c1, c2))
                if not cols_b:
                    continue
                pos = cmd.inicio + m.start()
                out.append({"tabela": tab, "colunas": sorted(cols_b), "pares": pares, "tipo_juncao": " ".join(m.group(1).upper().split()),
                            "artefato_id": f.artefato_id, "rotulo": f.rotulo, "objeto_odi": f.objeto or diagnosticos._nome_objeto(f, pos),
                            "linha": f.tl.linha_de(pos),
                            "trecho": " ".join(f.tl.original[pos:pos + 200].split())})
                if len(out) >= MAX_HIPOTESES:
                    return out
    return out


def _cardinalidade(decl: dict, outras: set[str], tabela: str) -> tuple[str | None, dict | None]:
    """Lado da tabela juntada na cardinalidade declarada: 'um' (não multiplica), 'muitos' (multiplica) ou ``None``."""
    for (a, b), d in decl["cardinalidades"].items():
        if tabela == b and a in outras:
            return ("um" if d["valor"].endswith(":1") else "muitos"), d
        if tabela == a and b in outras:
            return ("um" if d["valor"].startswith("1:") else "muitos"), d
    return None, None


def _g_join(cat, fontes: list, decl: dict, am: dict, nomes: dict[int, dict]) -> list[dict]:
    out = []
    for j in _juncoes(fontes):
        tab, cols = j["tabela"], set(j["colunas"])
        outras = {p[0] for p in j["pares"]}
        art = nomes.get(j["artefato_id"]) or {}
        alvo = {"artefato_id": j["artefato_id"], "artefato_nome": art.get("nome", ""), "artefato_sha256": art.get("sha256", ""),
                "linha": j["linha"], "objeto": j["objeto_odi"] or j["rotulo"], "detalhe": f"{j['tipo_juncao']} {tab} ({', '.join(j['colunas'])})",
                "trecho": j["trecho"]}
        evs = []
        unica, expl = _unica(cat, tab, cols)
        evs.append(_ev("estrutural", f"Unicidade de {tab} nas colunas da junção ({', '.join(j['colunas'])})",
                       "única (não multiplica)" if unica else "não garantida" if unica is False else "não verificável", explicacao=expl))
        lado, d = _cardinalidade(decl, outras, tab)
        if d:
            evs.append(_ev("declarada", "Cardinalidade declarada pelo projeto",
                           "multiplicação não esperada" if lado == "um" else "multiplicação esperada", declaracao=d["texto"], fonte=_fonte(decl=d)))
        else:
            evs.append(_ev("declarada", "Cardinalidade declarada pelo projeto", "não declarada",
                           explicacao=f"não há QA-CARDINALIDADE entre {tab} e {', '.join(sorted(outras)) or 'a outra tabela'}"))
        dup = None
        amb = _amostra_de(tab, am)
        if amb:
            dup = _duplicadas(amb, j["colunas"])
            if dup is not None:
                numeros = {"linhas": dup[0], "linhas_que_repetem_a_chave": dup[1]}
                texto = f"{dup[1]} de {dup[0]} linha(s) repetem a chave da junção" + (f"; exemplos: {'; '.join(dup[2])}" if dup[2] else "")
                # contagem antes e depois, quando também há amostra do outro lado com a coluna correspondente
                for outra, col_a, col_b in j["pares"][:1]:
                    ama = _amostra_de(outra, am)
                    if ama and col_a in ama["cabecalho"] and len(j["pares"]) == 1:
                        ia, ib = ama["cabecalho"].index(col_a), amb["cabecalho"].index(col_b)
                        cont = Counter((r[ib].strip() if ib < len(r) else "") for r in amb["linhas"])
                        antes = len(ama["linhas"])
                        depois = sum(cont.get((r[ia].strip() if ia < len(r) else ""), 0) for r in ama["linhas"])
                        casadas = sum(1 for r in ama["linhas"] if cont.get((r[ia].strip() if ia < len(r) else ""), 0))
                        numeros.update({"linhas_antes": antes, "linhas_depois_da_juncao": depois, "linhas_com_correspondencia": casadas})
                        texto += f"; {antes} linha(s) de {outra} antes, {depois} depois da junção ({casadas} com correspondência)"
                evs.append(_ev("dados", f"Chave da junção na {_rotulo_dados(amb)}", texto, numeros=numeros, sintetico=amb["sintetico"], fonte=_fonte(am=amb)))
        if dup is None:
            evs.append(_ev("dados", "Chave da junção em amostra de dados", "sem amostra utilizável",
                           explicacao=f"não há CSV de {tab} com a(s) coluna(s) {', '.join(j['colunas'])} no escopo"))
        multiplica = bool(dup and dup[1] > 0)
        hip = f"A junção com {tab} por ({', '.join(j['colunas'])}) pode multiplicar registros."
        if unica:
            v, just, req = "refutada", f"{expl}: cada linha encontra no máximo uma correspondência.", ""
            if multiplica:
                just += " A amostra traz chaves repetidas, o que contraria a constraint: trate em duplicidade de chave (G-CHAVE-001)."
        elif lado == "muitos":
            v, just, req = "refutada", "A multiplicação é esperada pela cardinalidade declarada; não é um problema nesta junção.", ""
        elif lado == "um" and multiplica:
            v, just, req = ("confirmada", "A cardinalidade declarada não admite multiplicação, a estrutura não garante a unicidade e a amostra "
                            "mostra chaves repetidas na tabela juntada.", "")
        elif lado == "um":
            v, just = "inconclusiva", "A cardinalidade declarada não admite multiplicação, mas a unicidade não está garantida nem demonstrada."
            req = f"PK ou UK em {tab} ({', '.join(j['colunas'])}) na DDL, ou amostra de {tab} em CSV"
        elif multiplica:
            v, just = "inconclusiva", ("A amostra mostra multiplicação, mas o projeto não declara a cardinalidade nem a granularidade esperada: "
                                       "multiplicar registros não é, por si só, uma não conformidade.")
            req = f"declaração QA-CARDINALIDADE entre {tab} e {', '.join(sorted(outras)) or 'a outra tabela'}"
        else:
            v, just = "inconclusiva", "Não há prova de unicidade nem evidência de multiplicação."
            req = f"DDL com PK/UK de {tab}, declaração QA-CARDINALIDADE ou amostra de {tab} em CSV"
        out.append(_registro("G-JOIN-001", alvo, hip, {"tipo": "detector", "descricao": "junção com condição de igualdade identificada no SQL"},
                             evs, v, just, req))
    return out


# ------------------------------------------------------------------ G-CHAVE-001
def _g_chave(cat, decl: dict, am: dict, achados: list[dict], nomes: dict[int, dict]) -> list[dict]:
    alvos: dict[str, dict] = {}
    for a in achados:                                     # 1) duplicidade já apontada pelo diagnóstico de dados
        if str(a.get("codigo", "")).upper() in ("DIAG-DADOS-001", "DIAG-DADOS-002"):
            t = chave(a.get("objeto") or "")
            tab = t if t in cat.tabelas else next((k for k in cat.tabelas if k in str(a.get("objeto") or "").upper()
                                                   or k in str(a.get("artefato_nome") or "").upper()), None)
            if tab:
                alvos.setdefault(tab, {"achados": [], "cargas": []})["achados"].append(a)
    for op in cat.operacoes:                              # 2) cargas (INSERT/MERGE) em tabela com chave conhecida ou declarada
        if op.get("operacao") in ("INSERT", "MERGE"):
            tab = chave(op.get("tabela") or "")
            if tab in cat.tabelas or tab in decl["chaves"] or tab in decl["granularidades"]:
                alvos.setdefault(tab, {"achados": [], "cargas": []})["cargas"].append(op)
    out = []
    for tab, info in list(alvos.items())[:MAX_HIPOTESES]:
        t = cat.tabelas.get(tab)
        d = decl["chaves"].get(tab) or decl["granularidades"].get(tab)
        pk = next((c for c in (t["constraints"] if t else []) if c.get("tipo") == "PK"), None)
        if d:
            cols = list(dict.fromkeys(d.get("escopo", []) + d["colunas"]))
            origem_chave = f"chave de negócio declarada ({d['texto']})"
        elif pk:
            cols, origem_chave = [c.upper() for c in pk.get("colunas", [])], f"chave primária de {t['nome']} na DDL (não há chave de negócio declarada)"
        else:
            cols, origem_chave = [], ""
        carga = info["cargas"][0] if info["cargas"] else None
        ref = info["achados"][0] if info["achados"] else None
        aid = (carga or {}).get("artefato_id") or (ref or {}).get("artefato_id")
        art = nomes.get(aid) or {}
        alvo = {"artefato_id": aid, "artefato_nome": art.get("nome", ""), "artefato_sha256": art.get("sha256", ""),
                "linha": (carga or {}).get("linha") or (ref or {}).get("linha"), "objeto": tab,
                "detalhe": f"chave ({', '.join(cols)})" if cols else "chave não identificada", "trecho": ""}
        origem = ({"tipo": "achado", "codigos": sorted({str(a["codigo"]) for a in info["achados"]}), "achado_ids": [a.get("id") for a in info["achados"] if a.get("id")],
                   "descricao": "duplicidade apontada pelo diagnóstico de dados"} if info["achados"]
                  else {"tipo": "detector", "descricao": f"carga ({carga['operacao']}) em tabela com chave conhecida"})
        hip = f"A carga em {tab} pode gerar mais de uma linha para a mesma chave" + (f" ({', '.join(cols)})." if cols else ".")
        evs = []
        if d:
            evs.append(_ev("declarada", "Chave de negócio e escopo", "declarada", declaracao=d["texto"], fonte=_fonte(decl=d)))
        else:
            evs.append(_ev("declarada", "Chave de negócio e escopo", "não declarada",
                           explicacao=f"não há QA-CHAVE-NEGOCIO nem QA-GRANULARIDADE para {tab}" + (f"; usada a {origem_chave}" if origem_chave else "")))
        if not cols:
            evs.append(_ev("estrutural", f"Chave de {tab}", "não identificada", explicacao="sem PK na DDL do escopo e sem chave declarada"))
            out.append(_registro("G-CHAVE-001", alvo, hip, origem, evs, "inconclusiva", "Não é possível avaliar duplicidade sem saber qual é a chave.",
                                 f"DDL de {tab} com a PK, ou declaração QA-CHAVE-NEGOCIO"))
            continue
        protegida = bool(t) and any(c.get("tipo") in ("PK", "UK") and {x.upper() for x in c.get("colunas", [])} <= set(cols) and c.get("colunas")
                                    for c in t["constraints"])
        evs.append(_ev("estrutural", f"Constraint única no destino {tab}", "existe" if protegida else "não existe" if t else "não verificável",
                       explicacao=("o banco recusaria a duplicidade (a carga falharia)" if protegida else
                                   "nada impede a gravação de linhas repetidas" if t else f"a DDL de {tab} não está no escopo")))
        origens = sorted({chave(x) for op in info["cargas"] for x in (op.get("le_de") or []) if chave(x) != tab})
        origem_unica = None
        if len(origens) == 1:
            origem_unica, expl = _unica(cat, origens[0], set(cols))
            evs.append(_ev("estrutural", f"Unicidade da origem {origens[0]} na chave", "única" if origem_unica else "não garantida" if origem_unica is False
                           else "não verificável", explicacao=expl))
        elif origens:
            evs.append(_ev("estrutural", "Unicidade da origem na chave", "não verificável",
                           explicacao=f"a carga lê de {len(origens)} tabelas ({', '.join(origens[:6])}): a unicidade depende das junções"))
        dup, amx = None, None
        for cand in [tab] + origens:
            amx = _amostra_de(cand, am)
            if amx:
                dup = _duplicadas(amx, cols)
                if dup is not None:
                    break
        if dup is not None:
            evs.append(_ev("dados", f"Chave ({', '.join(cols)}) na {_rotulo_dados(amx)}",
                           f"{dup[1]} de {dup[0]} linha(s) repetem a chave" + (f"; exemplos: {'; '.join(dup[2])}" if dup[2] else ""),
                           numeros={"linhas": dup[0], "linhas_que_repetem_a_chave": dup[1]}, sintetico=amx["sintetico"], fonte=_fonte(am=amx)))
        else:
            evs.append(_ev("dados", f"Chave ({', '.join(cols)}) em amostra de dados", "sem amostra utilizável",
                           explicacao=f"não há CSV de {tab} ou da origem com as colunas da chave no escopo"))
        if dup is not None and dup[1] > 0:
            v, just, req = "confirmada", (f"A amostra tem {dup[1]} linha(s) que repetem a {origem_chave}. "
                                          + ("O destino tem constraint única: a carga desses dados falharia." if protegida
                                             else "O destino não tem constraint única: as linhas repetidas seriam gravadas.")), ""
        elif origem_unica:
            v, just, req = "refutada", "A origem da carga é única na chave (PK ou UK na DDL): a carga não gera duplicidade.", ""
        else:
            v, just = "inconclusiva", "Não há duplicidade demonstrada nem prova de que ela não ocorre."
            req = "amostra da carga em CSV com as colunas da chave, ou PK/UK da origem na DDL"
        out.append(_registro("G-CHAVE-001", alvo, hip, origem, evs, v, just, req))
    return out


# ------------------------------------------------------------------ G-NOTIN-001
def _g_notin(cat, fontes: list, am: dict, achados: list[dict], nomes: dict[int, dict]) -> list[dict]:
    alvo_achados = [a for a in achados if str(a.get("codigo", "")).upper() == "DIAG-SQL-008"]
    out, usados = [], set()
    for a in alvo_achados[:MAX_HIPOTESES]:
        achou = None
        for f in fontes:
            if f.artefato_id != a.get("artefato_id"):
                continue
            for m in _RX_NOTIN.finditer(f.tl.limpo):
                pos = m.start() + m.group(0).upper().find("NOT")
                if (f.artefato_id, m.start()) not in usados and f.tl.linha_de(pos) == a.get("linha"):
                    achou = (f, m)
                    usados.add((f.artefato_id, m.start()))
                    break
            if achou:
                break
        art = nomes.get(a.get("artefato_id")) or {}
        alvo = {"artefato_id": a.get("artefato_id"), "artefato_nome": art.get("nome", ""), "artefato_sha256": art.get("sha256", ""),
                "linha": a.get("linha"), "objeto": a.get("objeto") or "", "detalhe": "", "trecho": " ".join(str(a.get("evidencia") or "").split())[:200]}
        origem = {"tipo": "achado", "codigos": ["DIAG-SQL-008"], "achado_ids": [a["id"]] if a.get("id") else [],
                  "descricao": "NOT IN com subconsulta apontado pelo diagnóstico"}
        if not achou:
            alvo["detalhe"] = f"linha {a.get('linha')}"
            out.append(_registro("G-NOTIN-001", alvo, "A subconsulta do NOT IN pode devolver nulo.", origem,
                                 [_ev("estrutural", "Coluna devolvida pela subconsulta", "não identificada",
                                      explicacao="a subconsulta não tem a forma SELECT coluna FROM tabela")],
                                 "inconclusiva", "Não foi possível identificar a coluna e a tabela da subconsulta.",
                                 "revisão manual da subconsulta"))
            continue
        _, m = achou
        col = m.group(2).split(".")[-1].upper()
        tab = chave(m.group(3).replace('"', ""))
        resto = m.group(5) or ""
        alvo["detalhe"] = f"{tab}.{col}"
        hip = f"A subconsulta do NOT IN devolve {tab}.{col}; se houver nulo, a condição não retorna nenhuma linha."
        evs = []
        t = cat.tabelas.get(tab)
        c = (t["colunas"].get(col) if t else None) or next((x for k, x in (t["colunas"].items() if t else []) if k.upper() == col), None)
        na_pk = bool(t) and any(k.get("tipo") == "PK" and col in {x.upper() for x in k.get("colunas", [])} for k in t["constraints"])
        aceita_nulo = None if c is None else (bool(c.get("nulo", True)) and not na_pk)
        evs.append(_ev("estrutural", f"A coluna {tab}.{col} aceita nulo?", "não" if aceita_nulo is False else "sim" if aceita_nulo else "não verificável",
                       explicacao=("NOT NULL ou parte da PK na DDL" if aceita_nulo is False else "a DDL não declara NOT NULL" if aceita_nulo
                                   else f"a DDL de {tab} (ou a coluna {col}) não está no escopo")))
        filtra = bool(re.search(rf"\b(?:\w+\.)?{re.escape(col)}\s+IS\s+NOT\s+NULL\b", resto, re.I))
        evs.append(_ev("estrutural", "A subconsulta exclui nulos (IS NOT NULL)?", "sim" if filtra else "não"))
        nulos, amx = None, _amostra_de(tab, am)
        if amx and col in amx["cabecalho"]:
            i = amx["cabecalho"].index(col)
            nulos = sum(1 for r in amx["linhas"] if (r[i].strip() if i < len(r) else "") in ("", "NULL", "null"))
            evs.append(_ev("dados", f"Valores nulos de {col} na {_rotulo_dados(amx)}", f"{nulos} de {len(amx['linhas'])} linha(s) com {col} nulo",
                           numeros={"linhas": len(amx["linhas"]), "nulos": nulos}, sintetico=amx["sintetico"], fonte=_fonte(am=amx)))
        else:
            evs.append(_ev("dados", f"Valores nulos de {col} em amostra de dados", "sem amostra utilizável",
                           explicacao=f"não há CSV de {tab} com a coluna {col} no escopo"))
        if aceita_nulo is False:
            v, just, req = "refutada", f"{tab}.{col} não aceita nulo: a subconsulta não pode devolver nulo.", ""
        elif filtra:
            v, just, req = "refutada", "A própria subconsulta exclui os nulos (IS NOT NULL).", ""
        elif nulos:
            v, just, req = "confirmada", (f"{tab}.{col} aceita nulo, a subconsulta não os exclui e a amostra tem {nulos} linha(s) com nulo: "
                                          "com esses dados a condição NOT IN não retorna nenhuma linha."), ""
        else:
            v, just = "inconclusiva", ("O defeito é possível (a coluna pode ser nula e a subconsulta não filtra), mas não há evidência de que ocorra."
                                       if aceita_nulo else "Não foi possível verificar se a coluna aceita nulo.")
            req = f"DDL de {tab} com NOT NULL em {col}, filtro IS NOT NULL na subconsulta, ou amostra de {tab} em CSV"
        out.append(_registro("G-NOTIN-001", alvo, hip, origem, evs, v, just, req))
    return out


# ------------------------------------------------------------------ entrada
def executar(*, catalogo, fontes: list, artefatos: list, csvs: list, achados: list[dict]) -> dict:
    """Todas as verificações complementares do escopo. ``achados``: dicts com id, codigo, objeto, artefato_id, artefato_nome,
    linha, evidencia, classificacao. Uma falha num gatilho não impede os demais (vira limitação)."""
    nomes = {a.id: {"nome": a.nome_original, "sha256": a.sha256} for a in artefatos}
    decl = declaracoes(artefatos)
    am = amostras(csvs)
    registros, falhas = [], []
    for cod, fn in (("G-JOIN-001", lambda: _g_join(catalogo, fontes, decl, am, nomes)),
                    ("G-CHAVE-001", lambda: _g_chave(catalogo, decl, am, achados, nomes)),
                    ("G-NOTIN-001", lambda: _g_notin(catalogo, fontes, am, achados, nomes))):
        try:
            registros += fn()
        except Exception as e:                            # um gatilho com defeito não invalida os demais
            falhas.append({"gatilho": cod, "erro": f"{type(e).__name__}: {e}"})
    vistos, unicos = set(), []
    for r in registros:                                   # a mesma hipótese no mesmo alvo aparece uma vez
        if r["id"] not in vistos:
            vistos.add(r["id"])
            unicos.append(r)
    return {"registros": unicos, "falhas": falhas,
            "declaracoes": {"cardinalidades": len(decl["cardinalidades"]), "chaves": len(decl["chaves"]), "granularidades": len(decl["granularidades"])},
            "amostras": [{"artefato_nome": x["artefato_nome"], "artefato_sha256": x["artefato_sha256"], "linhas": len(x["linhas"]),
                          "sintetico": x["sintetico"]} for x in am.values()]}
