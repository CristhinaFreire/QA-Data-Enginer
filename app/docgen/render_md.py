"""Renderização da Documentação Técnica (padrão QA Local) em Markdown — usada na tela e no download .md."""
from __future__ import annotations

from .modelo import DocumentoTecnico, Secao, segmentos


def _inline(texto: str, tabela: bool = False) -> str:
    out = []
    for t, estilo in segmentos(texto):
        if tabela:
            t = t.replace("|", "/")
        out.append(f"`{t}`" if estilo == "codigo" else f"**{t}**" if estilo == "negrito" else t)
    return "".join(out).replace("\n", " ")


def _blocos(sec: Secao, nivel: int, out: list[str]) -> None:
    out += [f"{'#' * nivel} {sec.titulo}", ""]
    for b in sec.blocos:
        if b["tipo"] == "p":
            out += [_inline(b["texto"]), ""]
        elif b["tipo"] == "formula":
            out += [f"`{b['texto']}`", ""]
        elif b["tipo"] == "lista":
            out += [f"{i}. {_inline(t)}" for i, t in enumerate(b["itens"], 1)] + [""]
        elif b["tipo"] == "imagem":
            out += [f"_Figura: {b['legenda']} (disponível no documento Word)._", ""]
        elif b["tipo"] == "tabela":
            out.append("| " + " | ".join(b["cabecalho"]) + " |")
            out.append("|" + "---|" * len(b["cabecalho"]))
            out += ["| " + " | ".join(_inline(c, True) for c in linha) + " |" for linha in b["linhas"]]
            out.append("")
    for sub in sec.subsecoes:
        _blocos(sub, nivel + 1, out)


def gerar_markdown(doc: DocumentoTecnico) -> str:
    out = ["# DOCUMENTAÇÃO TÉCNICA", "", f"> {doc.equipe}", "", f"# {doc.titulo}", ""]
    if doc.preliminar:
        out += ["> **Documento PRELIMINAR**: baseado apenas em documentos de contexto; estruturas e fluxos não foram "
                "confirmados por SQL/DDL, XML ODI ou consulta Oracle.", ""]
    out += [_inline(doc.subtitulo), "", "| Item | Valor |", "|---|---|"]
    out += [f"| {k} | {_inline(v, True)} |" for k, v in doc.ficha]
    out += ["", _inline(doc.introducao), ""]
    for sec in doc.secoes + doc.anexos:
        _blocos(sec, 2, out)
    return "\n".join(out).rstrip() + "\n"
