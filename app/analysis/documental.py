"""Análise documental determinística.

Interpreta documentos de projeto (Markdown, TXT, texto extraído de PDF/DOCX/XLSX)
sem depender de SQL, XML ODI ou IA:
  1. estrutura em seções e classificação por assunto;
  2. objetivo, sistemas de origem e destino;
  3. tabelas, views, mappings, packages, procedures e variáveis mencionados;
  4. regras de negócio, transformações, requisitos e dependências;
  5. estratégia e periodicidade de carga;
  6. completude e consistência documental;
  7. verificações técnicas que dependem de SQL/DDL, XML ODI ou consulta Oracle.

Nada aqui declara conformidade técnica: o resultado descreve o que o documento
afirma, não o que foi implementado. Quando a IA estiver habilitada e autorizada,
`integrations/interpretacao_ia.py` complementa este resultado (sem substituí-lo).
"""
from __future__ import annotations

import re
import unicodedata
from collections import OrderedDict

# ------------------------------------------------------------------ vocabulário
CATEGORIAS_SECAO: list[tuple[str, list[str]]] = [
    ("objetivo", ["objetivo", "proposito", "finalidade", "escopo", "visao geral", "contexto", "resumo", "introducao",
                  "descricao do projeto", "sobre o projeto", "justificativa"]),
    ("regras", ["regra", "criterio", "politica de negocio"]),
    ("erros", ["erro", "falha", "reprocess", "contingencia", "monitora", "alerta", "tratamento de excec"]),
    ("transformacoes", ["transforma", "calculo", "derivac", "de-para", "de/para", "depara", "mapeamento de campo",
                        "tratamento", "enriquec"]),
    ("requisitos", ["requisito", "nao funciona", "sla", "restric", "premissa", "desempenho", "seguranca"]),
    ("dependencias", ["dependenc", "pre-requisito", "pre requisito", "integracao", "integracoes"]),
    ("origem", ["origem", "origens", "fonte", "fontes", "entrada", "source", "extracao"]),
    ("destino", ["destino", "alvo", "target", "saida", "consumo", "publicacao", "camada de apresentacao"]),
    ("objetos", ["objetos", "tabelas", "entidades", "modelo de dados", "dicionario", "estrutura de dados", "artefatos"]),
    ("indicadores", ["indicador", "metrica", "kpi", "medida"]),
    ("responsaveis", ["responsav", "contato", "stakeholder", "area de negocio", "area demandante", "owner", "equipe",
                      "papeis"]),
    ("fluxo", ["fluxo", "carga", "processo", "etl", "pipeline", "orquestr", "odi", "execucao", "agendamento", "rotina",
               "arquitetura"]),
]

PREFIXO_TIPO = {
    **{p: "TABELA" for p in ("ODS", "STG", "DIM", "FAT", "FT", "AGG", "AUX", "TMP", "LOG", "HST", "BKP", "TB", "TAB", "BI")},
    **{p: "VIEW" for p in ("VW", "MV", "VIEW")},
    **{p: "MAPPING_ODI" for p in ("MAP", "INT")},
    "PKG": "PACKAGE", "PRC": "PROCEDURE", "SP": "PROCEDURE", "FNC": "FUNCTION", "FN": "FUNCTION",
    "VAR": "VARIAVEL_ODI", "SEQ": "SEQUENCE", "IDX": "INDEX", "BIX": "INDEX", "SCN": "CENARIO_ODI", "TRG": "TRIGGER",
}
PREFIXO_COLUNA = {"DT", "DH", "CD", "NR", "NM", "VL", "QT", "DS", "FL", "ID", "SK", "TP", "SG", "IN", "PC", "HR", "NU"}
CONTEXTO_TIPO = [
    (r"tabela|tabelas|table|fato|dimens", "TABELA"),
    (r"views?|vis[aã]o|vis[oõ]es", "VIEW"),
    (r"mappings?|interfaces?|mapeamentos?", "MAPPING_ODI"),
    (r"packages?|pacotes?", "PACKAGE"),
    (r"procedures?|procedimentos?|procs?", "PROCEDURE"),
    (r"fun[cç][aã]o|function", "FUNCTION"),
    (r"vari[aá]ve(?:l|is)", "VARIAVEL_ODI"),
    (r"esquemas?|schemas?|owner", "ESQUEMA"),
    (r"colunas?|campos?|atributos?", "COLUNA"),
    (r"sequences?|sequ[eê]ncias?", "SEQUENCE"),
    (r"cen[aá]rios?", "CENARIO_ODI"),
]
SISTEMAS = {
    "SGE": r"\bSGE\b", "Protheus": r"\bprotheus\b", "SAP": r"\bSAP\b", "TOTVS": r"\btotvs\b", "RM": r"\bTOTVS RM\b|\bRM\b",
    "Oracle Database": r"\boracle\b(?! data integrator)", "ODI": r"\bODI\b|oracle data integrator",
    "Power BI": r"power ?bi", "Excel / planilha": r"\bexcel\b|planilhas?", "SharePoint": r"sharepoint",
    "Microsoft Fabric": r"\bfabric\b|onelake", "Databricks": r"databricks", "Data Lake": r"data ?lake",
    "Data Warehouse": r"data ?warehouse|\bDW\b", "CRM": r"\bCRM\b|dynamics", "Salesforce": r"salesforce",
    "SOGI": r"\bSOGI\b", "API / Web Service": r"\bAPIs?\b|web ?services?|\bREST\b", "Arquivo (CSV/TXT)": r"arquivos? (csv|txt|texto)|\bCSV\b",
    "SFTP/FTP": r"\bs?ftp\b", "SQL Server": r"sql ?server", "PostgreSQL": r"postgres", "MySQL": r"mysql",
}
VERBOS_TRANSFORMACAO = r"\b(convert\w*|calcul\w*|agreg\w*|agrup\w*|dedupl\w*|remov\w* duplic\w*|filtr\w*|padroniz\w*|som\w*|concaten\w*|" \
                       r"normaliz\w*|deriv\w*|classific\w*|traduz\w*|de-para|de/para|arredond\w*|truncar|substitu\w*|enriquec\w*|cruz\w*|unific\w*)\b"
RX_ID_REGRA = re.compile(r"^\s*(?:[-*•+>|#]\s*)*\**\s*((?:RN|RF|RNF|REQ|CA|RT|RG)[\s\-_.]*\d+)\**\s*[:\-–—.|)]?\s*(.+)$", re.I)
RX_IDENT = re.compile(r"\b(?:([A-Za-z][A-Za-z0-9$#]*)\.)?([A-Z][A-Z0-9]*_[A-Z0-9_]*[A-Z0-9]|(?:ods|stg|dim|fat|agg|aux|tmp|vw|mv|map|pkg|prc|fnc|var|seq)_[a-z0-9_]*[a-z0-9])\b")
RX_BULLET = re.compile(r"^\s*(?:[-*•+]|\d{1,2}[.)])\s+(.*)$")
RX_HEADING_MD = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")

ITENS_COMPLETUDE = [
    ("objetivo", "Objetivo do projeto", "alta"),
    ("origem", "Sistemas/objetos de origem", "alta"),
    ("destino", "Destino dos dados", "alta"),
    ("objetos_destino", "Tabelas/views de destino identificadas", "alta"),
    ("regras", "Regras de negócio", "alta"),
    ("transformacoes", "Transformações descritas", "media"),
    ("estrategia_carga", "Estratégia de carga (incremental/total)", "media"),
    ("periodicidade", "Periodicidade/agendamento", "media"),
    ("fluxo", "Fluxo de execução (mappings/packages/procedures)", "media"),
    ("erros", "Tratamento de erros e reprocessamento", "media"),
    ("granularidade", "Granularidade e chaves", "media"),
    ("requisitos", "Requisitos não funcionais", "baixa"),
    ("responsaveis", "Responsáveis/área de negócio", "baixa"),
]
REQUISITO_POR_TIPO = {
    "TABELA": ("Estrutura, tipos, PK/FK e comentários", ["SQL/DDL", "Consulta Oracle (MCP)"], "sql"),
    "VIEW": ("Definição e dependências da view", ["SQL/DDL", "Consulta Oracle (MCP)"], "sql"),
    "SEQUENCE": ("Definição da sequence", ["SQL/DDL", "Consulta Oracle (MCP)"], "sql"),
    "INDEX": ("Colunas e tipo do índice", ["SQL/DDL", "Consulta Oracle (MCP)"], "sql"),
    "PROCEDURE": ("Código, operações DML e tratamento de exceções", ["SQL/PL-SQL", "XML ODI"], "sql"),
    "FUNCTION": ("Código da função", ["SQL/PL-SQL"], "sql"),
    "TRIGGER": ("Código do trigger", ["SQL/PL-SQL"], "sql"),
    "MAPPING_ODI": ("Fontes, alvo, KM e transformações do mapping", ["XML ODI"], "odi"),
    "PACKAGE": ("Passos, ordem e caminho de falha (KO) do package", ["XML ODI", "SQL/PL-SQL"], "odi"),
    "VARIAVEL_ODI": ("Consulta de refresh e valor padrão da variável", ["XML ODI"], "odi"),
    "CENARIO_ODI": ("Versão e origem do cenário", ["XML ODI"], "odi"),
}


def _sem_acento(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c)).lower()


def _categoria(titulo: str) -> str | None:
    t = _sem_acento(titulo)
    for cat, chaves in CATEGORIAS_SECAO:
        if any(k in t for k in chaves):
            return cat
    return None


def _eh_titulo(linha: str, proxima: str) -> str | None:
    m = RX_HEADING_MD.match(linha)
    if m:
        return m.group(2).strip("*_ ")
    s = linha.strip().strip("*_").strip()
    if not s or len(s) > 70 or s.endswith((".", ";", ",")):
        return None
    if re.fullmatch(r"(\d{1,2}(\.\d{1,2})*[.)]?\s+)?[A-ZÀ-Ú][^:]{2,60}:", s) and _categoria(s):
        return s.rstrip(":")
    if s.isupper() and len(s.split()) <= 6 and _categoria(s) and proxima.strip():
        return s.title()
    if re.fullmatch(r"\d{1,2}(\.\d{1,2})*[.)]?\s+[A-ZÀ-Ú][\w\sÀ-ú/()-]{2,60}", s) and _categoria(s) and proxima.strip():
        return re.sub(r"^\d{1,2}(\.\d{1,2})*[.)]?\s+", "", s)
    return None


def _secoes(texto: str) -> list[dict]:
    linhas = texto.replace("\r", "").split("\n")
    secoes = [{"titulo": "(início do documento)", "categoria": None, "linhas": []}]
    for i, l in enumerate(linhas):
        prox = linhas[i + 1] if i + 1 < len(linhas) else ""
        t = _eh_titulo(l, prox)
        if t:
            m = RX_HEADING_MD.match(l)
            secoes.append({"titulo": t, "categoria": _categoria(t), "linha": i + 1, "linhas": [], "nivel": len(m.group(1)) if m else 9})
            continue
        if l.strip():
            secoes[-1]["linhas"].append((i + 1, l.rstrip()))
    # o título do documento (único H1 seguido de outras seções) descreve o documento, não uma seção de assunto
    titulos = [s for s in secoes if s.get("linha")]
    if len(titulos) > 1 and titulos[0].get("nivel") == 1 and not any(s.get("nivel") == 1 for s in titulos[1:]):
        titulos[0]["categoria"] = None
    return [s for s in secoes if s["linhas"] or s.get("linha")]


def _itens(sec: dict) -> list[tuple[int, str]]:
    """Itens de lista ou parágrafos de uma seção (ignora linhas de tabela-separador e cercas de código)."""
    out, em_codigo = [], False
    for n, l in sec["linhas"]:
        if l.strip().startswith("```"):
            em_codigo = not em_codigo
            continue
        if em_codigo or re.fullmatch(r"\s*\|?[\s:|-]+\|?\s*", l):
            continue
        m = RX_BULLET.match(l)
        texto = (m.group(1) if m else l).strip().strip("|").lstrip("> ").strip()
        texto = re.sub(r"\s*\|\s*", " | ", texto)
        if texto and not re.fullmatch(r"[-=_*]{3,}", texto):
            out.append((n, texto))
    return out


def _tipo_por_contexto(antes: str) -> str | None:
    janela = " ".join(antes.split()[-4:]).lower()
    melhor, pos = None, -1
    for rx, tipo in CONTEXTO_TIPO:
        for m in re.finditer(rf"\b(?:{rx})\b", janela):
            if m.start() > pos:
                melhor, pos = tipo, m.start()
    return melhor


def _classificar(nome: str, antes: str, categoria_secao: str | None) -> tuple[str, str]:
    pref = nome.split("_", 1)[0].upper()
    ctx = _tipo_por_contexto(antes)
    if ctx == "ESQUEMA":
        return "ESQUEMA", "contexto"
    if pref in PREFIXO_TIPO:
        tipo = PREFIXO_TIPO[pref]
        if tipo == "PACKAGE" and (categoria_secao == "fluxo" or (ctx == "PACKAGE" and "odi" in antes.lower())):
            tipo = "PACKAGE"
        return tipo, "prefixo"
    if ctx:
        return ctx, "contexto"
    if pref in PREFIXO_COLUNA:
        return "COLUNA", "prefixo"
    if categoria_secao in ("origem", "destino", "objetos"):
        return "TABELA", "secao"
    return "IDENTIFICADOR", "baixa"


def analisar_documento(texto: str, nome_arquivo: str = "") -> dict:
    secoes = _secoes(texto)
    por_cat: dict[str, list[dict]] = {}
    for s in secoes:
        if s["categoria"]:
            por_cat.setdefault(s["categoria"], []).append(s)
    corpo = "\n".join(l for s in secoes for _, l in s["linhas"])
    corpo_sa = _sem_acento(corpo + "\n" + "\n".join(s["titulo"] for s in secoes))

    def itens_de(cat: str) -> list[tuple[int, str]]:
        return [it for s in por_cat.get(cat, []) for it in _itens(s)]

    # objetivo
    objetivo = " ".join(t for _, t in itens_de("objetivo"))[:1200]
    if not objetivo:
        m = re.search(r"(?:objetivo|finalidade|prop[oó]sito)\s*(?:do projeto|é|:|de)\s*(.{20,400}?)(?:\.|\n|$)", corpo, re.I)
        objetivo = m.group(1).strip() if m else ""

    # objetos mencionados
    objetos: "OrderedDict[str, dict]" = OrderedDict()
    for s in secoes:
        for n, l in s["linhas"]:
            for m in RX_IDENT.finditer(l):
                esquema, nome = (m.group(1) or ""), m.group(2).upper()
                if re.fullmatch(r"(RN|RF|RNF|REQ|CA)_?\d+", nome):
                    continue
                tipo, conf = _classificar(nome, l[:m.start()], s["categoria"])
                if esquema and esquema.upper() not in ("E", "OU"):
                    obj_esq = objetos.setdefault(esquema.upper(), {"nome": esquema.upper(), "tipo": "ESQUEMA", "esquema": "",
                                                                   "confianca": "contexto", "linhas": [], "secoes": [], "papeis": set()})
                    obj_esq["linhas"].append(n)
                o = objetos.get(nome)
                if o is None:
                    o = objetos[nome] = {"nome": nome, "tipo": tipo, "esquema": esquema.upper(), "confianca": conf,
                                         "linhas": [], "secoes": [], "papeis": set(), "trecho": l.strip()[:200]}
                elif o["confianca"] in ("baixa", "secao") and conf in ("prefixo", "contexto"):
                    o["tipo"], o["confianca"] = tipo, conf
                o["linhas"].append(n)
                if s["titulo"] not in o["secoes"]:
                    o["secoes"].append(s["titulo"])
                if s["categoria"] in ("origem", "destino"):
                    o["papeis"].add(s["categoria"])
                antes = _sem_acento(l[:m.start()])
                if re.search(r"(a partir d[eoa]s?|origem|extra\w* d[eoa]s?|l[eê] d[eoa]s?)\s*(\S+\s+){0,3}$", antes):
                    o["papeis"].add("origem")
                elif re.search(r"\b(carreg\w*|aliment\w*|grav\w*|popul\w*|atualiz\w*|insere\w*)\s+(a|o|as|os)?\s*(tabela|view|dimensao|fato|staging)?\s*$", antes):
                    o["papeis"].add("destino")

    # sistemas
    sistemas = []
    for nome, rx in SISTEMAS.items():
        ocorr = [(n, l) for s in secoes for n, l in s["linhas"] if re.search(rx, l, re.I)]
        if not ocorr:
            continue
        papeis = set()
        for s in secoes:
            if s["categoria"] in ("origem", "destino") and any(re.search(rx, l, re.I) for _, l in s["linhas"]):
                papeis.add(s["categoria"])
        sistemas.append({"nome": nome, "papeis": sorted(papeis) or ["citado"], "linha": ocorr[0][0], "trecho": ocorr[0][1].strip()[:200]})
    origem_txt = [t for _, t in itens_de("origem")]
    destino_txt = [t for _, t in itens_de("destino")]

    # regras, requisitos, transformações, dependências
    regras, requisitos, vistos = [], [], set()
    for s in secoes:
        for n, l in s["linhas"]:
            m = RX_ID_REGRA.match(l)
            if not m:
                continue
            ident = re.sub(r"[\s\-_.]+", "", m.group(1).upper())
            item = {"id": ident, "texto": m.group(2).strip().strip("*")[:500], "linha": n}
            (requisitos if ident.startswith(("RNF", "RF", "REQ")) else regras).append(item)
            vistos.add(n)
    for i, (n, t) in enumerate(itens_de("regras"), 1):
        if n not in vistos:
            regras.append({"id": f"REGRA-{i}", "texto": t[:500], "linha": n})
            vistos.add(n)
    for i, (n, t) in enumerate(itens_de("requisitos"), 1):
        if n not in vistos:
            requisitos.append({"id": f"REQ-{i}", "texto": t[:500], "linha": n})
            vistos.add(n)
    transformacoes = [{"texto": t[:400], "linha": n} for n, t in itens_de("transformacoes") if n not in vistos]
    for s in secoes:
        if s["categoria"] in ("transformacoes", "regras", "requisitos"):
            continue
        for n, l in s["linhas"]:
            if n not in vistos and re.search(VERBOS_TRANSFORMACAO, l, re.I) and not RX_HEADING_MD.match(l):
                transformacoes.append({"texto": (RX_BULLET.match(l).group(1) if RX_BULLET.match(l) else l).strip()[:400], "linha": n})
    fluxo = [{"texto": t[:400], "linha": n} for n, t in itens_de("fluxo")]
    dependencias = [{"texto": t[:400], "linha": n} for n, t in itens_de("dependencias")]
    for n, l in ((n, l) for s in secoes for n, l in s["linhas"]):
        if re.search(r"depende|ap[oó]s a (carga|execu)|antes d[ao] (carga|execu)|pr[eé]-requisito", l, re.I) and \
                not any(d["linha"] == n for d in dependencias):
            dependencias.append({"texto": l.strip().lstrip("-*• ")[:400], "linha": n})
    arestas = []
    for s in secoes:
        for n, l in s["linhas"]:
            m = re.search(r"a partir d[aeo]s?\s+(.+)$", l, re.I)
            if not m:
                continue
            fontes = [x.group(2).upper() for x in RX_IDENT.finditer(m.group(1))]
            alvos = [x.group(2).upper() for x in RX_IDENT.finditer(l[:m.start()])
                     if objetos.get(x.group(2).upper(), {}).get("tipo") in ("TABELA", "VIEW")]
            via = next((x.group(2).upper() for x in RX_IDENT.finditer(l[:m.start()])
                        if objetos.get(x.group(2).upper(), {}).get("tipo") in ("MAPPING_ODI", "PROCEDURE", "PACKAGE")), "")
            for f in fontes:
                for a in alvos:
                    if f != a:
                        arestas.append({"origem": f, "destino": a, "via": via or "descrito no documento", "linha": n})

    # carga
    incremental = bool(re.search(r"incremental|delta|\bcdc\b|ultima carga|data de atualizacao|dt_atualizacao", corpo_sa))
    total = bool(re.search(r"carga (total|completa|full)|\bfull load\b|recarga (total|completa)|truncate", corpo_sa))
    periodicidade = sorted({m.group(0).strip() for m in re.finditer(
        r"\b(diari\w*|semana\w*|mensa\w*|quinzena\w*|anua\w*|a cada \d+ ?(min\w*|hora\w*|h)|tempo real|near real time|\d{1,2}h\d{0,2}|\d{1,2}:\d{2})\b", corpo_sa)})

    # completude
    tabelas_destino = [o for o in objetos.values() if o["tipo"] in ("TABELA", "VIEW") and ("destino" in o["papeis"] or
                       o["nome"].split("_")[0] in ("FAT", "DIM", "AGG", "VW", "MV"))]
    tem_fluxo = bool(fluxo) or any(o["tipo"] in ("MAPPING_ODI", "PACKAGE", "PROCEDURE") for o in objetos.values())
    presente = {
        "objetivo": bool(objetivo),
        "origem": bool(origem_txt) or any("origem" in s["papeis"] for s in sistemas) or any("origem" in o["papeis"] for o in objetos.values()),
        "destino": bool(destino_txt) or any("destino" in s["papeis"] for s in sistemas) or bool(tabelas_destino),
        "objetos_destino": bool(tabelas_destino),
        "regras": bool(regras),
        "transformacoes": bool(transformacoes),
        "estrategia_carga": incremental or total,
        "periodicidade": bool(periodicidade),
        "fluxo": tem_fluxo,
        "erros": "erros" in por_cat or bool(re.search(r"reprocess|em caso de (erro|falha)|notifica\w* (de )?falh|alerta|tratamento de erro|log de (erro|execucao)", corpo_sa)),
        "granularidade": bool(re.search(r"granularidade|\bgrao\b|uma linha por|chave (primaria|natural|de negocio|unica)|\bPK\b", corpo_sa, re.I)),
        "requisitos": bool(requisitos),
        "responsaveis": "responsaveis" in por_cat or bool(re.search(r"responsavel|area de negocio|area demandante|gestor\w* do produto|product owner", corpo_sa)),
    }
    completude = [{"id": i, "item": t, "importancia": imp, "presente": presente[i]} for i, t, imp in ITENS_COMPLETUDE]

    # consistência
    inconsistencias = []
    ids = {}
    for r in regras + requisitos:
        if r["id"] in ids and ids[r["id"]]["texto"] != r["texto"] and not r["id"].startswith(("REGRA-", "REQ-")):
            inconsistencias.append({"codigo": "DOC-CONS-001", "titulo": f"Identificador {r['id']} usado para itens diferentes",
                                    "evidencia": f"linhas {ids[r['id']]['linha']} e {r['linha']}", "linha": r["linha"]})
        ids.setdefault(r["id"], r)
    if incremental and total:
        inconsistencias.append({"codigo": "DOC-CONS-002", "titulo": "Estratégia de carga ambígua: incremental e total citadas",
                                "evidencia": "O documento menciona carga incremental e carga total/recarga completa.", "linha": None})
    nomes_tab = {o["nome"] for o in objetos.values() if o["tipo"] in ("TABELA", "VIEW")}
    for o in objetos.values():
        if o["tipo"] == "MAPPING_ODI":
            base = o["nome"].split("_", 1)[1] if "_" in o["nome"] else o["nome"]
            if nomes_tab and not any(t == base or t.endswith(base) or base.endswith(t) for t in nomes_tab):
                inconsistencias.append({"codigo": "DOC-CONS-003", "titulo": f"Mapping {o['nome']} sem tabela-alvo correspondente descrita",
                                        "evidencia": f"Nenhuma tabela/view citada corresponde ao sufixo '{base}'.", "linha": o["linhas"][0]})
    if presente["destino"] and not presente["origem"]:
        inconsistencias.append({"codigo": "DOC-CONS-004", "titulo": "Destino descrito sem origem dos dados",
                                "evidencia": "Há destino/tabelas de destino, mas nenhuma origem identificada.", "linha": None})
    for r in regras:
        refs = [m.group(2).upper() for m in RX_IDENT.finditer(r["texto"])]
        for ref in refs:
            if ref in objetos and objetos[ref]["tipo"] in ("TABELA", "VIEW") and len(objetos[ref]["linhas"]) == 1:
                inconsistencias.append({"codigo": "DOC-CONS-005", "titulo": f"{ref} citado apenas na regra {r['id']}",
                                        "evidencia": "Objeto usado em regra de negócio, mas não descrito como origem, destino ou no fluxo.", "linha": r["linha"]})

    lista_obj = []
    for o in objetos.values():
        lista_obj.append({**o, "papeis": sorted(o["papeis"]), "linhas": sorted(set(o["linhas"]))})
    return {
        "arquivo": nome_arquivo,
        "secoes": [{"titulo": s["titulo"], "categoria": s["categoria"], "linha": s.get("linha")} for s in secoes if s.get("linha")],
        "objetivo": objetivo,
        "sistemas": sistemas, "origem_descrita": origem_txt[:30], "destino_descrito": destino_txt[:30],
        "objetos": lista_obj, "regras": regras, "transformacoes": transformacoes[:60], "requisitos": requisitos,
        "fluxo": fluxo[:60], "dependencias": dependencias[:40], "arestas": arestas,
        "carga": {"incremental": incremental, "total": total, "periodicidade": periodicidade},
        "completude": completude, "inconsistencias": inconsistencias,
        "tamanho": {"linhas": texto.count("\n") + 1, "caracteres": len(texto)},
    }


def consolidar(analises: list[dict]) -> dict:
    """Une as análises de vários documentos em uma visão de projeto."""
    if not analises:
        return {}
    obj: "OrderedDict[str, dict]" = OrderedDict()
    for a in analises:
        for o in a["objetos"]:
            atual = obj.get(o["nome"])
            item = {**o, "fontes": [f"{a['arquivo']}:{ln}" for ln in o["linhas"][:5]]}
            if atual is None:
                obj[o["nome"]] = item
            else:
                atual["fontes"] += item["fontes"]
                atual["papeis"] = sorted(set(atual["papeis"]) | set(o["papeis"]))
                if atual["confianca"] in ("baixa", "secao") and o["confianca"] in ("prefixo", "contexto"):
                    atual["tipo"], atual["confianca"] = o["tipo"], o["confianca"]

    def junta(chave):
        return [{**x, "fonte": f"{a['arquivo']}:{x.get('linha')}" if x.get("linha") else a["arquivo"]} for a in analises for x in a[chave]]
    sistemas: "OrderedDict[str, dict]" = OrderedDict()
    for a in analises:
        for s in a["sistemas"]:
            atual = sistemas.setdefault(s["nome"], {**s, "fonte": f"{a['arquivo']}:{s['linha']}", "papeis": []})
            atual["papeis"] = sorted((set(atual["papeis"]) | set(s["papeis"])) - ({"citado"} if len(set(atual["papeis"]) | set(s["papeis"])) > 1 else set()))
    completude = []
    for i, (cid, titulo, imp) in enumerate(ITENS_COMPLETUDE):
        fontes = [a["arquivo"] for a in analises if a["completude"][i]["presente"]]
        completude.append({"id": cid, "item": titulo, "importancia": imp, "presente": bool(fontes), "fontes": fontes})
    return {
        "documentos": [a["arquivo"] for a in analises],
        "objetivo": next((a["objetivo"] for a in analises if a["objetivo"]), ""),
        "sistemas": list(sistemas.values()),
        "origem_descrita": [t for a in analises for t in a["origem_descrita"]],
        "destino_descrito": [t for a in analises for t in a["destino_descrito"]],
        "objetos": list(obj.values()), "regras": junta("regras"), "transformacoes": junta("transformacoes"),
        "requisitos": junta("requisitos"), "fluxo": junta("fluxo"), "dependencias": junta("dependencias"),
        "arestas": junta("arestas"), "inconsistencias": junta("inconsistencias"),
        "carga": {"incremental": any(a["carga"]["incremental"] for a in analises), "total": any(a["carga"]["total"] for a in analises),
                  "periodicidade": sorted({p for a in analises for p in a["carga"]["periodicidade"]})},
        "completude": completude,
        "completude_resumo": {"presentes": sum(c["presente"] for c in completude), "total": len(completude)},
        "secoes": {a["arquivo"]: a["secoes"] for a in analises},
    }


def verificacoes_dependentes(doc: dict, tem_sql: bool, tem_odi: bool, catalogo=None) -> list[dict]:
    """Verificações técnicas que dependem de artefatos não fornecidos (ou atendidas quando fornecidos)."""
    out = []
    for o in doc.get("objetos", []):
        req = REQUISITO_POR_TIPO.get(o["tipo"])
        if not req:
            continue
        verif, artefatos, familia = req
        disponivel = (familia == "sql" and tem_sql) or (familia == "odi" and tem_odi)
        encontrado = False
        if catalogo is not None:
            k = o["nome"]
            encontrado = catalogo.existe(k) or k in catalogo.programas or any(k in g for g in catalogo.odi.values())
        situacao = "atendida" if encontrado else ("divergente" if disponivel else "pendente")
        out.append({"verificacao": f"{verif} — {o['nome']}", "objeto": o["nome"], "tipo_objeto": o["tipo"],
                    "requer": artefatos, "situacao": situacao, "fontes": o.get("fontes", [])[:3]})
    if doc.get("regras"):
        out.append({"verificacao": f"Implementação das {len(doc['regras'])} regra(s) de negócio documentadas", "objeto": "(regras)",
                    "tipo_objeto": "REGRA", "requer": ["SQL/PL-SQL", "XML ODI"],
                    "situacao": "parcial" if (tem_sql or tem_odi) else "pendente", "fontes": []})
    if doc.get("carga", {}).get("incremental"):
        out.append({"verificacao": "Filtro/controle de carga incremental", "objeto": "(carga)", "tipo_objeto": "CARGA",
                    "requer": ["SQL/PL-SQL", "XML ODI"], "situacao": "parcial" if (tem_sql or tem_odi) else "pendente", "fontes": []})
    out.append({"verificacao": "Volumetria, duplicidades e reconciliação origem × destino", "objeto": "(dados)", "tipo_objeto": "DADOS",
                "requer": ["Consulta Oracle (MCP)", "Amostra CSV"], "situacao": "pendente", "fontes": []})
    return out
