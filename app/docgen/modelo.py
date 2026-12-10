"""Modelo da Documentação Técnica no padrão QA Local (Equipe Engenharia de Dados — Local).

Estrutura espelhada nos documentos de referência "Modelo de Carga do B.I. – Transportes GESAD"
e "Modelo Dimensional do B.I. – QBL Posições e Vagas":
  capa · sumário · ficha Item × Valor · 1. Contexto e objetivo · 2. Fluxo da carga · 3. Padrões ·
  4. Matriz fato × dimensão · 5. Fatos · 6. Dimensões · 7. Ordem da carga · 8. Regras de transformação ·
  9. Regras de qualidade · 10. Limitações das fontes · 11. Pontos a confirmar · anexos.

O modelo é neutro de formato (blocos); `render_md` e `render_docx` o convertem.
Nada é inventado: o que não tem evidência nos artefatos vira "a confirmar" e entra em Pontos a confirmar.
Seções sem conteúdo aplicável são omitidas e a numeração é recalculada.
"""
from __future__ import annotations

import re
from collections import Counter, OrderedDict
from dataclasses import dataclass, field

from ..analysis.catalogo import Catalogo, chave
from ..models import agora

PREF_FATO = ("FATO_", "FAT_", "FT_", "F_")
PREF_DIM = ("DIM_", "DM_", "D_")
PREF_MEDIDA = ("VL_", "VR_", "QT_", "QTD_", "PC_", "PERC_", "MD_", "TX_", "VLR_")
A_CONFIRMAR = "a confirmar"


def eh_fato(nome: str) -> bool:
    return chave(nome).startswith(PREF_FATO)


def eh_dim(nome: str) -> bool:
    return chave(nome).startswith(PREF_DIM)


def _prefixo(nome: str) -> str:
    n = chave(nome)
    return n.split("_", 1)[0] + "_" if "_" in n else n


def _lista(itens, vazio="—", limite=12) -> str:
    itens = [i for i in itens if i]
    if not itens:
        return vazio
    extra = len(itens) - limite
    return ", ".join(itens[:limite]) + (f" e mais {extra}" if extra > 0 else "")


@dataclass
class Secao:
    titulo: str
    blocos: list[dict] = field(default_factory=list)
    subsecoes: list["Secao"] = field(default_factory=list)


@dataclass
class DocumentoTecnico:
    titulo: str
    tipo_documento: str
    equipe: str
    subtitulo: str
    ficha: list[tuple[str, str]]
    introducao: str
    secoes: list[Secao]
    anexos: list[Secao]
    preliminar: bool
    imagens: dict[str, bytes] = field(default_factory=dict)  # nome -> png
    pontos: int = 0


# ---------------------------------------------------------------- blocos
def P(texto: str) -> dict:
    return {"tipo": "p", "texto": texto}


def T(cab: list[str], linhas: list[list[str]], pesos: list[float] | None = None) -> dict:
    return {"tipo": "tabela", "cabecalho": cab, "linhas": [[str(c if c not in (None, "") else "—") for c in l] for l in linhas], "pesos": pesos}


def L(itens: list[str]) -> dict:
    return {"tipo": "lista", "itens": itens}


def IMG(nome: str, legenda: str) -> dict:
    return {"tipo": "imagem", "nome": nome, "legenda": legenda}


def F(texto: str) -> dict:
    return {"tipo": "formula", "texto": texto}


# ---------------------------------------------------------------- análise do catálogo
@dataclass
class Fato:
    nome: str
    esquema: str = ""
    grao: str = A_CONFIRMAR
    fonte: str = A_CONFIRMAR
    chaves_naturais: list[str] = field(default_factory=list)
    medidas: list[str] = field(default_factory=list)
    dimensoes: list[dict] = field(default_factory=list)  # {coluna, dimensao, tipo, inferido}
    colunas: list[dict] = field(default_factory=list)
    comentario: str = ""
    evidencia: str = ""
    so_documento: bool = False


def _fontes_da_tabela(cat: Catalogo | None, nome: str) -> list[str]:
    if cat is None:
        return []
    k = chave(nome)
    fontes = []
    for op in cat.operacoes:
        if chave(op["tabela"]) == k and op["operacao"] in ("INSERT", "MERGE"):
            fontes += [chave(t) for t in op.get("le_de", []) if chave(t) != k]
    for m in cat.odi.get("ODI_MAPPING", {}).values():
        if chave(m["detalhes"].get("alvo", "")) == k:
            fontes += [chave(f) for f in m["detalhes"].get("fontes", [])]
    return list(OrderedDict.fromkeys(fontes))


def _carregado_por(cat: Catalogo | None, nome: str) -> list[str]:
    if cat is None:
        return []
    k = chave(nome)
    via = [op["origem"] for op in cat.operacoes if chave(op["tabela"]) == k and op["operacao"] in ("INSERT", "MERGE", "UPDATE")]
    via += [f"mapping {m['nome']}" for m in cat.odi.get("ODI_MAPPING", {}).values() if chave(m["detalhes"].get("alvo", "")) == k]
    return list(OrderedDict.fromkeys(via))


def analisar_fatos(cat: Catalogo | None, doc: dict | None) -> tuple[list[Fato], list[dict]]:
    """Fatos e dimensões a partir do catálogo técnico; complementa com objetos citados nos documentos."""
    fatos: list[Fato] = []
    dims: "OrderedDict[str, dict]" = OrderedDict()
    tabelas = cat.tabelas if cat else {}
    for k, t in tabelas.items():
        if eh_dim(k):
            pk = next((c["colunas"] for c in t["constraints"] if c["tipo"] == "PK"), [])
            dims[k] = {"nome": k, "esquema": t["esquema"], "chave": ", ".join(pk) or A_CONFIRMAR,
                       "conteudo": t.get("comentario") or _lista([c for c in t["colunas"] if c not in pk], limite=8),
                       "tipo": "do projeto", "fonte": _lista(_fontes_da_tabela(cat, k), A_CONFIRMAR),
                       "evidencia": cat.local(t), "pk": pk}
    pk_dim = {tuple(d["pk"]): d["nome"] for d in dims.values() if len(d["pk"]) == 1}
    for k, t in tabelas.items():
        if not eh_fato(k):
            continue
        f = Fato(k, t["esquema"], comentario=t.get("comentario") or "", evidencia=cat.local(t))
        pk = next((c["colunas"] for c in t["constraints"] if c["tipo"] == "PK"), [])
        usadas = set()
        for c in t["constraints"]:
            if c["tipo"] == "FK":
                ref = chave(c.get("ref_tabela", ""))
                tipo = "do projeto" if ref in tabelas else "externa (fora do projeto)"
                for col in c["colunas"]:
                    f.dimensoes.append({"coluna": col, "dimensao": ref, "tipo": tipo, "inferido": False})
                    usadas.add(col)
                if ref not in dims and eh_dim(ref):
                    dims[ref] = {"nome": ref, "esquema": "", "chave": ", ".join(c.get("ref_colunas") or []) or A_CONFIRMAR,
                                 "conteudo": "não descrita no projeto", "tipo": "externa (fora do projeto)", "fonte": "—",
                                 "evidencia": f"FK em {k}", "pk": c.get("ref_colunas") or []}
        for col in t["colunas"]:
            if col in usadas:
                continue
            alvo = pk_dim.get((col,)) or (f"DIM_{col[3:]}" if col.startswith("SK_") and f"DIM_{col[3:]}" in dims else None)
            if alvo:
                f.dimensoes.append({"coluna": col, "dimensao": alvo, "tipo": "do projeto", "inferido": True})
                usadas.add(col)
        f.grao = ("1 linha por " + " + ".join(pk)) if pk else "a confirmar (sem chave primária declarada)"
        f.chaves_naturais = [c for c in pk if c not in usadas] + [c for c in t["colunas"] if c.startswith("NK_") and c not in pk]
        f.medidas = [c for c, d in t["colunas"].items() if c.startswith(PREF_MEDIDA) and c not in usadas]
        f.fonte = _lista(_fontes_da_tabela(cat, k), A_CONFIRMAR)
        f.colunas = [{"nome": c["nome"], "tipo": c["tipo"], "definicao": c.get("comentario") or "",
                      "papel": ("chave de dimensão" if c["nome"] in usadas else "chave natural" if c["nome"] in f.chaves_naturais
                                else "medida" if c["nome"] in f.medidas else "controle" if c["nome"].startswith(("DT_CARGA", "DT_ATUALIZACAO", "HASH_", "DH_"))
                                else "atributo")} for c in t["colunas"].values()]
        fatos.append(f)
    # objetos só citados em documentos
    if doc:
        for o in doc.get("objetos", []):
            if o["tipo"] != "TABELA" or chave(o["nome"]) in tabelas:
                continue
            fonte_doc = ", ".join(o.get("fontes", [])[:2])
            if eh_fato(o["nome"]):
                fatos.append(Fato(chave(o["nome"]), o.get("esquema", ""), evidencia=f"citada em {fonte_doc}", so_documento=True))
            elif eh_dim(o["nome"]) and chave(o["nome"]) not in dims:
                dims[chave(o["nome"])] = {"nome": chave(o["nome"]), "esquema": o.get("esquema", ""), "chave": A_CONFIRMAR,
                                          "conteudo": A_CONFIRMAR, "tipo": "citada na documentação", "fonte": A_CONFIRMAR,
                                          "evidencia": f"citada em {fonte_doc}", "pk": []}
    return fatos, list(dims.values())


# ---------------------------------------------------------------- construção
# Padrão de Nomenclatura · ODI e Oracle — proposta v0.1 (skills/qa_local-oracle-odi/SKILL.md)
PADRAO_NOMES_PROPOSTO = {
    "Fato": "FAT_<NOME> ou FAT_<ASSUNTO>_<NOME>",
    "Dimensão": "DIM_<NOME> ou DIM_<ASSUNTO>_<NOME>",
    "Staging/ODS": "ODS_<TABELA>; temporária <NOME>_TMP",
    "View": "<NOME>_VW; no DDA_SSBI SSBI_<DIM ou FAT>_<NOME>_VW",
    "Mapping ODI": "MAP_<DIM ou FAT>_<TABELA DE DESTINO>",
    "Programa PL/SQL": "<NOME>_PRC, <NOME>_FNC, BI_<ASSUNTO>_PCK",
    "Chave da dimensão": "ID",
    "Chave da dimensão na fato": "D<SIGLA>_ID; data DT_ID",
    "Colunas de controle": "DT_CARGA; histórico DT_INI_VIG, DT_FIM_VIG, FLAG_ATUAL",
    "Medidas": "VALOR_<NOME>, QTD_<NOME>",
}


def construir(ctx, aprovadas: list | None = None) -> DocumentoTecnico:
    from . import diagramas
    s = ctx.settings
    p, an = ctx.projeto, ctx.analise
    cat: Catalogo | None = ctx.compartilhado.get("catalogo")
    doc = ctx.compartilhado.get("documental") or {}
    qa = ctx.compartilhado.get("qa") or {}
    ia = ctx.compartilhado.get("ia") or {}
    arts = ctx.compartilhado.get("artefatos", [])
    achados = qa.get("achados", [])
    tem_tec = bool(qa.get("tem_tecnico"))
    tem_odi = bool(cat and cat.todos_odi())
    fatos, dims = analisar_fatos(cat, doc)
    imagens: dict[str, bytes] = {}
    pontos: list[tuple[str, str]] = []

    carga = bool(cat and (cat.operacoes or tem_odi)) or any(
        o["tipo"] in ("MAPPING_ODI", "PACKAGE", "PROCEDURE") for o in doc.get("objetos", [])) or bool(doc.get("fluxo"))
    tipo_doc = "Modelo de Carga do B.I." if carga or not fatos else "Modelo Dimensional do B.I."
    # análise identificada por quem executou (análise avulsa): o documento leva o nome da análise, não o do agrupamento técnico
    nome_produto = ctx.compartilhado.get("nome_da_analise") or p.nome
    titulo = f"{tipo_doc} – {nome_produto}"

    # esquemas (DDL; na falta, esquema citado na documentação com o mesmo papel)
    esq_doc = {papel: [o["nome"] for o in doc.get("objetos", []) if o["tipo"] == "ESQUEMA" and papel in o.get("papeis", [])]
               for papel in ("origem", "destino")}
    obj_doc = {chave(o["nome"]): o for o in doc.get("objetos", [])}

    def esquemas(nomes, papel=None):
        out = []
        for n in nomes:
            t = cat.tabelas.get(chave(n)) if cat else None
            e = (t or {}).get("esquema") or (n.split(".")[0] if "." in n else "") or obj_doc.get(chave(n), {}).get("esquema", "")
            if e:
                out.append(e)
        if not out and papel:
            out = esq_doc.get(papel, [])
        return list(OrderedDict.fromkeys(out))

    destinos = [f.nome for f in fatos] + [d["nome"] for d in dims]
    origens_tec = []
    if cat:
        escritas = {chave(op["tabela"]) for op in cat.operacoes}
        escritas |= {chave(m["detalhes"].get("alvo", "")) for m in cat.odi.get("ODI_MAPPING", {}).values()}
        lidas = [chave(e["origem"]) for e in ctx.compartilhado.get("linhagem", [])]
        origens_tec = [n for n in OrderedDict.fromkeys(lidas) if n not in escritas]
    sist_origem = [x["nome"] for x in doc.get("sistemas", []) if "origem" in x["papeis"]]
    sist_destino = [x["nome"] for x in doc.get("sistemas", []) if "destino" in x["papeis"]]
    origens_doc = [o["nome"] for o in doc.get("objetos", []) if "origem" in o.get("papeis", []) and o["tipo"] == "TABELA"]
    fontes_todas = list(OrderedDict.fromkeys(origens_tec + origens_doc))

    # ---------------- ficha
    docs_rel = [a.nome_original for a in arts if a.tipo_detectado in ("markdown", "texto", "pdf", "docx", "xlsx")]
    escopo_partes = []
    if fatos:
        escopo_partes.append(f"fatos {_lista([f.nome for f in fatos], limite=6)}")
    if dims:
        escopo_partes.append(f"dimensões {_lista([d['nome'] for d in dims], limite=6)}")
    if tem_odi:
        escopo_partes.append(f"carga ODI ({len(cat.odi.get('ODI_MAPPING', {}))} mapping(s), {len(cat.odi.get('ODI_PACKAGE', {}))} package(s))")
    elif cat and cat.programas:
        escopo_partes.append(f"carga PL/SQL ({len(cat.programas)} programa(s))")
    ficha = [
        ("Produto", nome_produto + (f" ({p.entidade})" if p.entidade else "")),
        ("Responsável", p.responsavel or "Engenharia de Dados (Local)"),
        ("Versão", f"0.1 – rascunho gerado pela plataforma (análise nº {an.id}, modo {an.modo}), {agora():%d/%m/%Y}"),
        ("Escopo", "; ".join(escopo_partes) or (p.descricao or A_CONFIRMAR)),
        ("Fontes", _lista(sist_origem + fontes_todas, A_CONFIRMAR)),
        ("Documentos relacionados", _lista(docs_rel, "nenhum documento de contexto enviado")),
    ]
    origem_txt = _lista(esquemas(fontes_todas, "origem") or sist_origem, "origem a confirmar", limite=4)
    destino_txt = _lista(esquemas(destinos, "destino") or sist_destino, "destino a confirmar", limite=4)
    subtitulo = f"Carga de {origem_txt} para {destino_txt}" if carga else (doc.get("objetivo", "")[:140] or p.descricao[:140] or titulo)

    secoes: list[Secao] = []

    # ---------------- 1. Contexto e objetivo
    s1 = Secao("Contexto e objetivo")
    objetivo = doc.get("objetivo") or p.descricao
    s1.blocos.append(P(objetivo or "O objetivo do produto não foi informado nos artefatos enviados."))
    if not objetivo:
        pontos.append(("Objetivo do produto de dados", "informar o objetivo e o público do produto"))
    reqs = doc.get("regras", []) + doc.get("requisitos", [])
    if reqs:
        s1.blocos.append(P(f"A documentação enviada registra {len(doc.get('regras', []))} regra(s) de negócio e "
                           f"{len(doc.get('requisitos', []))} requisito(s); as regras estão detalhadas na seção de regras de transformação."))
    if not tem_tec:
        s1.blocos.append(P("**Documento preliminar:** elaborado apenas a partir de documentos de contexto. Estruturas, chaves e "
                           "fluxos ainda não foram confirmados por SQL/DDL, XML ODI ou consulta Oracle."))
    secoes.append(s1)

    # ---------------- 2. Fluxo da carga
    s2 = Secao("Fluxo da carga")
    linhas_fluxo = []
    if fontes_todas or sist_origem:
        linhas_fluxo.append(["Origem", _lista(esquemas(fontes_todas, "origem"), A_CONFIRMAR), _lista(sist_origem + fontes_todas, limite=8),
                             "artefatos técnicos" if origens_tec else "documentação"])
    stg = [k for k in (cat.tabelas if cat else {}) if k.startswith(("STG_", "ODS_", "TMP_", "AUX_")) and k not in fontes_todas]
    if stg:
        linhas_fluxo.append(["Staging/ODS", _lista(esquemas(stg), A_CONFIRMAR), _lista(stg), "DDL"])
    meios = []
    if cat:
        meios += [f"mapping {m}" for m in (x["nome"] for x in cat.odi.get("ODI_MAPPING", {}).values())]
        meios += [f"package {x['nome']}" for x in cat.odi.get("ODI_PACKAGE", {}).values()]
        meios += [f"{x['tipo'].lower()} {x['nome']}" for x in cat.programas.values() if x["tipo"] != "ANONYMOUS BLOCK"]
    meios_doc = [o["nome"] for o in doc.get("objetos", []) if o["tipo"] in ("MAPPING_ODI", "PACKAGE", "PROCEDURE")
                 and not (cat and (chave(o["nome"]) in cat.programas or any(chave(o["nome"]) in g for g in cat.odi.values())))]
    if meios or meios_doc:
        linhas_fluxo.append(["Carga", "ODI" if (tem_odi or any(o.startswith("MAP_") for o in meios_doc)) else "PL/SQL",
                             _lista(meios + [f"{n} (citado)" for n in meios_doc], limite=8), "XML ODI / SQL" if meios else "documentação"])
    if destinos or sist_destino:
        linhas_fluxo.append(["Destino", _lista(esquemas(destinos, "destino"), A_CONFIRMAR), _lista(destinos or sist_destino, limite=10),
                             "DDL" if any(not f.so_documento for f in fatos) or (cat and any(d["tipo"] == "do projeto" for d in dims)) else "documentação"])
    views = list(cat.views) if cat else []
    views += [o["nome"] for o in doc.get("objetos", []) if o["tipo"] == "VIEW" and o["nome"] not in views]
    consumo = [x for x in sist_destino if x in ("Power BI", "Microsoft Fabric")]
    if views or consumo:
        linhas_fluxo.append(["Consumo", _lista(esquemas(views), "—"), _lista(views + consumo), "DDL/documentação"])
    if linhas_fluxo:
        png = diagramas.fluxo([(l[0], l[2]) for l in linhas_fluxo])
        if png:
            imagens["fluxo_carga.png"] = png
            s2.blocos.append(IMG("fluxo_carga.png", "Fluxo da carga: origem, carga, destino e consumo"))
        s2.blocos.append(T(["Etapa", "Banco e schema", "Conteúdo", "Evidência"], linhas_fluxo, [1, 1.3, 3.6, 1.3]))
    else:
        s2.blocos.append(P("Os artefatos não descrevem origem, carga nem destino."))
        pontos.append(("Fluxo da carga (origem, carga, destino, consumo)", "descrever o fluxo ou enviar SQL/XML ODI"))
    lin = ctx.compartilhado.get("linhagem", []) or [{"origem": a["origem"], "destino": a["destino"], "via": a["via"]} for a in doc.get("arestas", [])]
    if lin:
        s2.blocos.append(P("Dependências identificadas:"))
        s2.blocos.append(T(["Origem", "Destino", "Via"], [[e["origem"], e["destino"], e["via"]] for e in lin[:40]], [2, 2, 3]))
    secoes.append(s2)

    # ---------------- 3. Padrões
    s3 = Secao("Padrões")
    obs = []
    todos_tab = list(cat.tabelas) if cat else [o["nome"] for o in doc.get("objetos", []) if o["tipo"] == "TABELA"]
    for rot, nomes in (("Fato", [f.nome for f in fatos]), ("Dimensão", [d["nome"] for d in dims if d["tipo"] != "externa (fora do projeto)"]),
                       ("Staging/ODS", [n for n in todos_tab if n.startswith(("STG_", "ODS_"))]),
                       ("View", views), ("Mapping ODI", [m["nome"] for m in (cat.odi.get("ODI_MAPPING", {}).values() if cat else [])]),
                       ("Programa PL/SQL", [x["nome"] for x in (cat.programas.values() if cat else []) if x["tipo"] != "ANONYMOUS BLOCK"])):
        if nomes:
            cont = Counter(_prefixo(n) for n in nomes)
            pref, q = cont.most_common(1)[0]
            obs.append([rot, f"{pref}<NOME>", f"{q} de {len(nomes)}"])
    pks = [d["chave"] for d in dims if d["tipo"] == "do projeto" and d["chave"] != A_CONFIRMAR]
    if pks:
        pref = Counter(_prefixo(k) for k in pks).most_common(1)[0][0]
        obs.append(["Chave da dimensão", f"{pref}<NOME>", f"{sum(1 for k in pks if k.startswith(pref))} de {len(pks)}"])
    fks = [d["coluna"] for f in fatos for d in f.dimensoes]
    if fks:
        pref = Counter(_prefixo(k) for k in fks).most_common(1)[0][0]
        obs.append(["Chave da dimensão na fato", f"{pref}<NOME>", f"{sum(1 for k in fks if k.startswith(pref))} de {len(fks)}"])
    if cat and cat.tabelas:
        ctrl = Counter(c for t in cat.tabelas.values() for c in t["colunas"] if c.startswith(("DT_CARGA", "DT_ATUALIZACAO", "HASH_", "DH_CARGA", "ID_CARGA")))
        if ctrl:
            obs.append(["Colunas de controle", ", ".join(c for c, _ in ctrl.most_common(4)),
                        "; ".join(f"{c}: {q} de {len(cat.tabelas)}" for c, q in ctrl.most_common(4))])
        meds = Counter(_prefixo(m) for f in fatos for m in f.medidas)
        if meds:
            obs.append(["Medidas", ", ".join(f"{p_}<NOME>" for p_, _ in meds.most_common(3)), f"{sum(meds.values())} coluna(s)"])
    if obs:
        for linha in obs:
            linha.append(PADRAO_NOMES_PROPOSTO.get(linha[0], "—"))
        s3.blocos.append(T(["Item", "Padrão observado", "Ocorrência", "Padrão proposto v0.1 (só objetos novos)"], obs, [1.8, 2.4, 1.6, 2.6]))
        s3.blocos.append(P("Convenções **observadas** nos artefatos deste projeto, comparadas com o Padrão de Nomenclatura · "
                           "ODI e Oracle (proposta v0.1, 14/11/2026), que vale para objetos novos. Nenhum dos dois é padrão oficial. "
                           + ("Os padrões oficiais aprovados aplicáveis estão na tabela seguinte." if aprovadas else
                              "Ainda não há padrões oficiais aprovados no catálogo de Gestão de Padrões.")))
    if aprovadas:
        s3.blocos.append(T(["Código", "Padrão oficial aprovado", "Versão", "Aprovação"],
                           [[r.codigo, r.titulo, f"v{r.versao}", f"{r.responsavel_aprovacao} em {r.aprovado_em:%d/%m/%Y}" if r.aprovado_em else r.responsavel_aprovacao]
                            for r in aprovadas], [1.3, 4, 0.8, 2.2]))
    if s3.blocos:
        secoes.append(s3)

    # ---------------- 4. Matriz fato × dimensão
    fatos_com_dim = [f for f in fatos if f.dimensoes]
    if fatos_com_dim:
        s4 = Secao("Matriz fato × dimensão")
        nomes_dim = list(OrderedDict.fromkeys(d["dimensao"] for f in fatos_com_dim for d in f.dimensoes))
        cab = ["Fato \\ Dimensão"] + [n.split("_", 1)[1] if "_" in n else n for n in nomes_dim]
        linhas = [[f.nome] + [("x" if any(d["dimensao"] == n for d in f.dimensoes) else "") for n in nomes_dim] for f in fatos_com_dim]
        s4.blocos.append(T(cab, [[c if c else " " for c in l] for l in linhas], [3] + [1] * len(nomes_dim)))
        externas = [n for n in nomes_dim if any(d["dimensao"] == n and d["tipo"].startswith("externa") for f in fatos for d in f.dimensoes)]
        s4.blocos.append(P("x = a fato tem a chave da dimensão."
                           + (f" Dimensões referenciadas e não definidas neste projeto: {_lista(externas)}." if externas else "")))
        secoes.append(s4)

    # ---------------- 5. Fatos
    if fatos:
        s5 = Secao("Fatos")
        s5.blocos.append(T(["Fato", "Grão", "Fonte", "Chaves naturais", "Medidas principais"],
                           [[f.nome, f.grao, f.fonte, _lista(f.chaves_naturais, A_CONFIRMAR), _lista(f.medidas, A_CONFIRMAR, 8)] for f in fatos],
                           [2.6, 2, 2, 1.8, 2]))
        for f in fatos:
            sub = Secao(f.nome)
            if f.so_documento:
                sub.blocos.append(P(f"Fato {f.evidencia}. Estrutura, grão, chaves e medidas não foram confirmados: nenhum DDL foi enviado."))
                pontos.append((f"Estrutura da {f.nome} (grão, chaves e medidas)", "enviar o DDL ou confirmar via consulta Oracle"))
                s5.subsecoes.append(sub)
                continue
            if f.dimensoes:
                png = diagramas.estrela(f.nome, f"{f.fonte} · {f.grao}", f.dimensoes, f.chaves_naturais, f.medidas)
                if png:
                    nome_png = f"estrela_{f.nome.lower()}.png"
                    imagens[nome_png] = png
                    sub.blocos.append(IMG(nome_png, f"Estrela {f.nome}"))
                sub.blocos.append(T(["Chave na fato", "Dimensão", "Tipo"],
                                    [[d["coluna"], d["dimensao"], d["tipo"] + (" (ligação inferida pelo nome da coluna)" if d["inferido"] else "")] for d in f.dimensoes],
                                    [2, 3, 3]))
            else:
                sub.blocos.append(P("Nenhuma ligação com dimensão foi declarada (FK) ou inferida pelos nomes das colunas."))
                pontos.append((f"Dimensões da {f.nome}", "declarar as FKs ou documentar as chaves de dimensão"))
            if f.comentario:
                sub.blocos.append(P(f.comentario))
            sub.blocos.append(T(["Coluna", "Tipo", "Papel", "Definição"],
                                [[c["nome"], c["tipo"], c["papel"], c["definicao"] or A_CONFIRMAR] for c in f.colunas], [2.4, 1.6, 1.6, 3]))
            sem_def = [c["nome"] for c in f.colunas if not c["definicao"]]
            if sem_def:
                pontos.append((f"Definição das colunas da {f.nome} ({len(sem_def)} sem COMMENT ON)", "registrar a definição no dicionário (COMMENT ON COLUMN)"))
            if f.grao.startswith(A_CONFIRMAR):
                pontos.append((f"Grão da {f.nome}", "declarar a chave primária ou documentar o grão"))
            if f.fonte == A_CONFIRMAR:
                pontos.append((f"Fonte da {f.nome}", "enviar o SQL de carga ou o XML ODI do mapping"))
            sub.blocos.append(P(f"Fonte da definição: `{f.evidencia}`."))
            s5.subsecoes.append(sub)
        secoes.append(s5)

    # ---------------- 6. Dimensões
    if dims:
        s6 = Secao("Dimensões")
        s6.blocos.append(T(["Dimensão", "Chave", "Conteúdo", "Tipo", "Fonte"],
                           [[d["nome"], d["chave"], d["conteudo"], d["tipo"], d["fonte"]] for d in dims], [2.4, 1.4, 3, 1.6, 1.6]))
        for d in dims:
            if d["tipo"].startswith("externa"):
                pontos.append((f"{d['nome']} é referenciada e não está no projeto", "confirmar se é dimensão corporativa existente e a coluna de ligação"))
            elif d["tipo"] == "citada na documentação":
                pontos.append((f"Estrutura da {d['nome']}", "enviar o DDL ou confirmar via consulta Oracle"))
        secoes.append(s6)

    # ---------------- 7. Ordem da carga
    s7 = Secao("Ordem da carga")
    fluxos = ctx.compartilhado.get("fluxos_odi", [])
    if fluxos:
        for fl in fluxos:
            s7.blocos.append(P(f"Package `{fl['package']}`" + ("" if fl["trata_falha"] else " (sem caminho de falha/KO identificado)") + ":"))
            s7.blocos.append(L(fl["passos"] or ["passos não exportados"]))
    elif cat and cat.operacoes:
        passos = []
        dims_c = [d["nome"] for d in dims if _carregado_por(cat, d["nome"])]
        stg_c = [n for n in stg if _carregado_por(cat, n)]
        fat_c = [f.nome for f in fatos if _carregado_por(cat, f.nome)]
        if stg_c:
            passos.append(f"Staging/ODS: {_lista(stg_c)} ({_lista([v for n in stg_c for v in _carregado_por(cat, n)])}).")
        if dims_c:
            passos.append(f"Dimensões: {_lista(dims_c)} ({_lista([v for n in dims_c for v in _carregado_por(cat, n)])}).")
        if fat_c:
            passos.append(f"Fatos: {_lista(fat_c)} ({_lista([v for n in fat_c for v in _carregado_por(cat, n)])}), após as dimensões.")
        if passos:
            s7.blocos.append(L(passos))
            s7.blocos.append(P("Ordem deduzida das operações de carga (dimensões antes das fatos); confirmar com o agendamento real."))
            pontos.append(("Ordem e agendamento da carga", "confirmar a sequência deduzida e o agendamento/package responsável"))
    elif doc.get("fluxo"):
        s7.blocos.append(L([x["texto"] for x in doc["fluxo"]]))
        s7.blocos.append(P("Ordem conforme a documentação; não confirmada por XML ODI."))
    per = doc.get("carga", {}).get("periodicidade") if doc else None
    if per:
        s7.blocos.append(P(f"Periodicidade informada: {', '.join(per)}."))
    if s7.blocos:
        secoes.append(s7)
    else:
        pontos.append(("Ordem da carga e agendamento", "enviar o XML ODI do package ou descrever a sequência"))

    # ---------------- 8. Regras de transformação
    s8 = Secao("Regras de transformação")
    regras_lin = [[f"{r['id']}: {r['texto']}", r.get("fonte", "documentação")] for r in doc.get("regras", [])]
    regras_lin += [[t["texto"], t.get("fonte", "documentação")] for t in doc.get("transformacoes", [])]
    if cat:
        for m in cat.odi.get("ODI_MAPPING", {}).values():
            for c in m["detalhes"].get("componentes", []):
                if c.get("expressao"):
                    regras_lin.append([f"{c['tipo'].title()} {c['nome']}: {c['expressao']}", f"mapping {m['nome']}"])
        for op in cat.operacoes:
            if op["operacao"] == "MERGE":
                regras_lin.append([f"Carga incremental por MERGE em {chave(op['tabela'])}", op["origem"]])
            elif op["operacao"] == "DELETE" and not op.get("tem_where", True):
                regras_lin.append([f"Recarga total: DELETE de {chave(op['tabela'])} antes do INSERT", op["origem"]])
    if regras_lin:
        s8.blocos.append(T(["Regra", "Onde"], regras_lin[:60], [5, 2.4]))
        if doc.get("regras") and not tem_tec:
            s8.blocos.append(P("Regras extraídas da documentação; a implementação ainda não foi verificada em SQL ou XML ODI."))
        secoes.append(s8)
    else:
        pontos.append(("Regras de negócio e transformações", "documentar as regras aplicadas na carga"))

    # ---------------- 9. Regras de qualidade
    s9 = Secao("Regras de qualidade")
    linhas_q = []
    for v in qa.get("verificacoes", []):
        if v["situacao"] == "aplicada":
            sit = f"{v['ocorrencias']} ocorrência(s)" if v["ocorrencias"] else f"sem ocorrências ({v['itens_verificados']} item(ns))"
        else:
            sit = f"não verificada — requer {v.get('requer') or 'artefato técnico'}"
        linhas_q.append([v["titulo"], v["codigo"], sit])
    for r in qa.get("regras", []):
        if r.get("situacao") == "nao_verificavel":
            continue
        rot = "padrão oficial" if r["status"] == "aprovada" else f"regra {r['status'].replace('_', ' ')}, não oficial"
        linhas_q.append([r["titulo"], f"{r['codigo']} v{r['versao']} ({rot})",
                         f"{r['violacoes']} violação(ões) em {r['avaliados']}" if r["violacoes"] else f"conforme ({r['avaliados']} avaliado(s))"])
    if not tem_tec:
        aguardando: dict[str, list[str]] = {}
        for v in qa.get("verificacoes", []):
            if v["situacao"] != "aplicada":
                aguardando.setdefault(v.get("requer") or "artefato técnico", []).append(v["titulo"])
        s9.blocos.append(P("Nenhuma validação técnica foi executada: o projeto não tem SQL/DDL nem XML ODI. "
                           "Nenhuma carga foi reprovada e nenhuma conformidade técnica foi declarada."))
        if aguardando:
            s9.blocos.append(T(["Requer", "Validações aguardando"], [[k, _lista(v, limite=8)] for k, v in aguardando.items()], [2.4, 5.6]))
        secoes.append(s9)
        linhas_q = []
    if linhas_q:
        s9.blocos.append(P("Resultado do QA da análise que gerou este documento. Ocorrências detalhadas estão na tela de Quality Assurance."))
        s9.blocos.append(T(["Validação", "Regra", "Situação atual"], linhas_q, [3.4, 2.4, 2.4]))
        nota = an.nota_conformidade
        s9.blocos.append(P(f"Nota de conformidade institucional: {nota}%." if nota is not None else f"Sem nota de conformidade: {an.motivo_sem_nota}"))
        secoes.append(s9)

    # ---------------- 10. Limitações das fontes
    s10 = Secao("Limitações das fontes")
    lim = []
    sem_ddl = [a["objeto"] for a in achados if a["codigo"] == "DIAG-REF-001"]
    if sem_ddl:
        lim.append([f"Objetos sem DDL no pacote: {_lista(sem_ddl)}", "estrutura, tipos e chaves não validados",
                    "anexar o DDL ou habilitar a consulta somente leitura ao dicionário (MCP)"])
    deps = [v for v in qa.get("verificacoes_dependentes", []) if v["situacao"] == "pendente"]
    por_req: dict[str, list[str]] = {}
    for v in deps:
        por_req.setdefault(v["requer"][0], []).append(v["objeto"])
    for req, objs in por_req.items():
        lim.append([f"Sem {req} para objetos citados na documentação", f"{len(objs)} verificação(ões) pendente(s): {_lista(objs, limite=6)}",
                    f"enviar {req}"])
    if any(a["codigo"] == "DIAG-DADOS-900" for a in achados):
        lim.append(["Sem acesso aos dados do banco", "duplicidades, órfãos de FK e reconciliação origem × destino não verificados",
                    "consulta somente leitura (MCP) quando autorizada ou amostras CSV"])
    for a in arts:
        if a.status_extracao in ("erro", "nao_suportado", "parcial") and a.tipo_detectado != "zip":
            lim.append([f"Extração {a.status_extracao.replace('_', ' ')} de {a.nome_original}", a.mensagem, "revisar o arquivo ou reenviar em outro formato"])
    if doc and not ia.get("utilizada"):
        lim.append(["Interpretação documental por heurística (IA desabilitada)", "objetos e regras escritos de forma não padronizada podem não ser identificados",
                    "revisar as seções 1 e de regras; habilitar a IA quando autorizado"])
    if lim:
        s10.blocos.append(T(["Limitação", "Impacto", "Tratamento"], lim, [3, 3, 2.6]))
        secoes.append(s10)

    # ---------------- 11. Pontos a confirmar
    for a in achados:
        if a["classificacao"] in ("erro_comprovado", "nao_conforme"):
            pontos.append((f"{a['titulo']} ({a.get('objeto') or '—'})", a.get("recomendacao") or "corrigir"))
        elif a["codigo"] == "DIAG-DOC-001" and a["classificacao"] == "nao_verificado":
            pontos.append((f"{a['objeto']} citado na documentação e não encontrado nos scripts", "anexar a definição ou corrigir a documentação"))
        elif a["codigo"] == "DIAG-ODI-006":
            pontos.append((a["titulo"], "confirmar o datastore alvo no ODI Studio"))
        elif a["codigo"].startswith("DOC-CONS"):
            pontos.append((a["titulo"], "alinhar a documentação com os responsáveis"))
    for c in doc.get("completude", []):
        if not c["presente"] and c["id"] not in ("objetivo",):
            pontos.append((f"Documentação: {c['item']}", "complementar a documentação"))
    vistos, unicos = set(), []
    for pt in pontos:
        if pt[0] not in vistos:
            vistos.add(pt[0])
            unicos.append(pt)
    s11 = Secao("Pontos a confirmar")
    if unicos:
        s11.blocos.append(T(["#", "Ponto", "Proposta deste rascunho"], [[str(i), a, b] for i, (a, b) in enumerate(unicos, 1)], [0.5, 4.6, 3]))
    else:
        s11.blocos.append(P("Nenhum ponto pendente identificado pela análise."))
    secoes.append(s11)

    # ---------------- anexos
    anexos = []
    ax = Secao("Anexo A – Inventário de artefatos")
    ax.blocos.append(T(["Arquivo", "Tipo", "Extração", "SHA-256"],
                       [[a.caminho_no_zip or a.nome_original, a.tipo_detectado, a.status_extracao, a.sha256[:16]] for a in arts], [3.6, 1.2, 1, 2]))
    anexos.append(ax)
    if cat:
        outras = [t for k, t in cat.tabelas.items() if not eh_fato(k) and not eh_dim(k)]
        if outras or cat.programas or cat.views:
            bx = Secao("Anexo B – Demais objetos Oracle")
            if outras:
                bx.blocos.append(T(["Tabela", "Colunas", "Chave primária", "Fonte"],
                                   [[t["nome"], str(len(t["colunas"])), _lista(next((c["colunas"] for c in t["constraints"] if c["tipo"] == "PK"), []), "não declarada"), cat.local(t)] for t in outras],
                                   [2.6, 0.9, 2.2, 2.6]))
            if cat.views:
                bx.blocos.append(T(["View", "Lê de", "Fonte"], [[v["nome"], _lista(v["detalhes"].get("le_de", [])), cat.local(v)] for v in cat.views.values()], [2.4, 3.6, 2.4]))
            if cat.programas:
                bx.blocos.append(T(["Programa", "Tipo", "Escreve em", "Tratamento de exceção"],
                                   [[x["nome"], x["tipo"], _lista(sorted({f"{o['operacao']} {chave(o['tabela'])}" for o in x["detalhes"].get("operacoes", [])})),
                                     "WHEN OTHERS" + (" + RAISE" if x["detalhes"].get("raise") else " sem RAISE") if x["detalhes"].get("when_others") else ("sim" if x["detalhes"].get("tem_exception") else "não")]
                                    for x in cat.programas.values()], [2.4, 1.4, 3, 1.8]))
            anexos.append(bx)

    # numeração e introdução
    for i, sec in enumerate(secoes, 1):
        sec.titulo = f"{i}. {sec.titulo}"
        for j, sub in enumerate(sec.subsecoes, 1):
            sub.titulo = f"{i}.{j} {sub.titulo}"
    n_pontos = next(i for i, sx in enumerate(secoes, 1) if sx.titulo.endswith("Pontos a confirmar"))
    intro = (f"Este documento descreve {'o modelo e a carga' if carga else 'o modelo de dados'} do produto {nome_produto}"
             f" a partir dos artefatos enviados à plataforma. Os pontos ainda não confirmados estão na seção {n_pontos}.")
    return DocumentoTecnico(titulo=titulo, tipo_documento=tipo_doc, equipe=s.doc_equipe, subtitulo=subtitulo, ficha=ficha,
                            introducao=intro, secoes=secoes, anexos=anexos, preliminar=not tem_tec, imagens=imagens, pontos=len(unicos))


RX_IDENT = re.compile(r"\b(?:[A-Z][A-Z0-9$#]*\.)?[A-Z][A-Z0-9]*_[A-Z0-9_]*[A-Z0-9]\b")


def segmentos(texto: str) -> list[tuple[str, str]]:
    """Divide o texto em (trecho, estilo): estilo ∈ {normal, negrito, codigo}. Identificadores técnicos viram código."""
    out: list[tuple[str, str]] = []
    for parte in re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", texto or ""):
        if not parte:
            continue
        if parte.startswith("**") and parte.endswith("**"):
            out.append((parte[2:-2], "negrito"))
        elif parte.startswith("`") and parte.endswith("`"):
            out.append((parte[1:-1], "codigo"))
        else:
            pos = 0
            for m in RX_IDENT.finditer(parte):
                if m.start() > pos:
                    out.append((parte[pos:m.start()], "normal"))
                out.append((m.group(0), "codigo"))
                pos = m.end()
            if pos < len(parte):
                out.append((parte[pos:], "normal"))
    return out
