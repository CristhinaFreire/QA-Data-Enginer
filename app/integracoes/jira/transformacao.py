"""Conversão de issues JIRA (ADF) para Markdown estruturado.

Preserva chave, título, descrição, critérios de aceite EXISTENTES, status, relacionamentos, datas, URL de origem
e data da extração. Nada é inventado: campos ausentes aparecem como "Não informado na issue".
Nós ADF desconhecidos viram texto puro (com o tipo entre colchetes), nunca são descartados em silêncio.
"""
from __future__ import annotations

import re

NAO_INFORMADO = "_Não informado na issue._"
CRITERIOS = re.compile(r"crit[ée]rios?\s+de\s+aceit", re.I)


def _marcas(texto: str, marks: list[dict] | None) -> str:
    for m in marks or []:
        t = m.get("type")
        if t == "strong":
            texto = f"**{texto}**"
        elif t == "em":
            texto = f"*{texto}*"
        elif t == "code":
            texto = f"`{texto}`"
        elif t == "strike":
            texto = f"~~{texto}~~"
        elif t == "link":
            href = (m.get("attrs") or {}).get("href", "")
            texto = f"[{texto}]({href})" if href else texto
    return texto


def _inline(nos: list[dict] | None) -> str:
    partes = []
    for n in nos or []:
        t = n.get("type")
        a = n.get("attrs") or {}
        if t == "text":
            partes.append(_marcas(n.get("text", ""), n.get("marks")))
        elif t == "hardBreak":
            partes.append("  \n")
        elif t == "mention":
            partes.append(a.get("text") or "@menção")
        elif t == "emoji":
            partes.append(a.get("text") or a.get("shortName", ""))
        elif t == "inlineCard":
            partes.append(f"<{a.get('url', '')}>")
        elif t == "status":
            partes.append(f"[{a.get('text', '')}]")
        elif t == "date":
            partes.append(str(a.get("timestamp", "")))
        else:
            partes.append(_inline(n.get("content")) or f"[{t}]")
    return "".join(partes)


def _celula(n: dict) -> str:
    return " ".join(_bloco(c, 0).strip() for c in n.get("content") or []).replace("|", "\\|").replace("\n", " ")


def _bloco(n: dict, nivel: int) -> str:
    t = n.get("type")
    a = n.get("attrs") or {}
    c = n.get("content") or []
    if t == "doc":
        return "\n\n".join(x for x in (_bloco(b, nivel) for b in c) if x.strip())
    if t == "paragraph":
        return _inline(c)
    if t == "heading":
        return "#" * min(6, int(a.get("level", 2)) + 2) + " " + _inline(c)    # abaixo do título do documento
    if t in ("bulletList", "orderedList"):
        linhas = []
        for i, item in enumerate(c, start=1):
            marca = f"{i}." if t == "orderedList" else "-"
            sub = [_bloco(x, nivel + 1) for x in item.get("content") or []]
            primeira, resto = (sub[0] if sub else ""), sub[1:]
            linhas.append("  " * nivel + f"{marca} {primeira}")
            linhas += [r for r in resto if r.strip()]
        return "\n".join(linhas)
    if t == "codeBlock":
        return f"```{a.get('language', '')}\n{''.join(x.get('text', '') for x in c)}\n```"
    if t == "blockquote":
        return "\n".join("> " + linha for linha in "\n\n".join(_bloco(x, nivel) for x in c).splitlines())
    if t == "rule":
        return "---"
    if t == "panel":
        return "> **" + str(a.get("panelType", "nota")).capitalize() + ":** " + " ".join(_bloco(x, nivel) for x in c)
    if t == "table":
        linhas = [[_celula(cel) for cel in (row.get("content") or [])] for row in c]
        if not linhas:
            return ""
        larg = max(len(x) for x in linhas)
        linhas = [x + [""] * (larg - len(x)) for x in linhas]
        out = ["| " + " | ".join(linhas[0]) + " |", "|" + "---|" * larg]
        out += ["| " + " | ".join(x) + " |" for x in linhas[1:]]
        return "\n".join(out)
    if t in ("mediaSingle", "mediaGroup", "media"):
        return "_[mídia incorporada na issue — ver anexos]_"
    if t in ("expand", "nestedExpand"):
        return f"**{a.get('title', 'Detalhes')}**\n\n" + "\n\n".join(_bloco(x, nivel) for x in c)
    return _inline(c) or f"[{t}]"


def adf_para_markdown(adf) -> str:
    """Aceita ADF (dict), texto puro (API v2/campos legados) ou None."""
    if not adf:
        return ""
    if isinstance(adf, str):
        return adf.strip()
    if isinstance(adf, dict):
        return _bloco(adf, 0).strip()
    return str(adf)


def separar_criterios(adf) -> tuple[dict | None, dict | None]:
    """Se a descrição tiver uma seção 'Critérios de aceite', separa-a (descrição, critérios). Não inventa nada."""
    if not isinstance(adf, dict) or adf.get("type") != "doc":
        return adf, None
    blocos = adf.get("content") or []
    for i, b in enumerate(blocos):
        if b.get("type") == "heading" and CRITERIOS.search(_inline(b.get("content"))):
            fim = next((j for j in range(i + 1, len(blocos)) if blocos[j].get("type") == "heading"
                        and (blocos[j].get("attrs") or {}).get("level", 2) <= (b.get("attrs") or {}).get("level", 2)), len(blocos))
            return ({"type": "doc", "content": blocos[:i] + blocos[fim:]}, {"type": "doc", "content": blocos[i + 1:fim]})
    return adf, None


def issue_para_markdown(issue: dict, *, url_web: str, extraido_em: str, campo_criterios: str = "",
                        simulado: bool = False) -> str:
    f = issue.get("fields") or {}
    chave = issue.get("key", "")
    descricao, criterios_desc = separar_criterios(f.get("description"))
    criterios_campo = f.get(campo_criterios) if campo_criterios else None
    if criterios_campo:
        criterios, origem_criterios = adf_para_markdown(criterios_campo), f"campo {campo_criterios}"
    elif criterios_desc:
        criterios, origem_criterios = adf_para_markdown(criterios_desc), "seção da descrição"
    else:
        criterios, origem_criterios = "", ""

    def nome(x):
        return (x or {}).get("name") or (x or {}).get("displayName") or ""

    rel = []
    if f.get("parent"):
        p = f["parent"]
        rel.append(f"- Pai: {p.get('key')} — {(p.get('fields') or {}).get('summary', '')}")
    for s in f.get("subtasks") or []:
        rel.append(f"- Subtarefa: {s.get('key')} — {(s.get('fields') or {}).get('summary', '')}")
    for lk in f.get("issuelinks") or []:
        tipo = lk.get("type") or {}
        if lk.get("outwardIssue"):
            o, verbo = lk["outwardIssue"], tipo.get("outward", "relaciona-se a")
        else:
            o, verbo = lk.get("inwardIssue") or {}, tipo.get("inward", "relaciona-se a")
        rel.append(f"- {verbo.capitalize()}: {o.get('key')} — {(o.get('fields') or {}).get('summary', '')}")
    anexos = [f"- {a.get('filename')} ({a.get('size', 0)} bytes, {a.get('created', '')[:10]})" for a in f.get("attachment") or []]

    linhas = [
        f"# {chave} — {f.get('summary', '')}",
        "",
        "> Documento gerado a partir do JIRA pela importação assistida. Conteúdo transcrito da issue, sem acréscimos."
        + (" **Fonte SIMULADA (dados sintéticos).**" if simulado else ""),
        "",
        "| Campo | Valor |", "|---|---|",
        f"| Chave | {chave} |",
        f"| Tipo | {nome(f.get('issuetype')) or 'Não informado'} |",
        f"| Projeto JIRA | {(f.get('project') or {}).get('key', '')} — {nome(f.get('project'))} |",
        f"| Status | {nome(f.get('status')) or 'Não informado'} |",
        f"| Prioridade | {nome(f.get('priority')) or 'Não informada'} |",
        f"| Responsável | {nome(f.get('assignee')) or 'Não atribuído'} |",
        f"| Criada em | {f.get('created') or 'Não informado'} |",
        f"| Atualizada em | {f.get('updated') or 'Não informado'} |",
        f"| Prazo | {f.get('duedate') or 'Não informado'} |",
        f"| Rótulos | {', '.join(f.get('labels') or []) or 'Nenhum'} |",
        f"| URL de origem | {url_web} |",
        f"| Extraído em | {extraido_em} |",
        "",
        "## Descrição", "", adf_para_markdown(descricao) or NAO_INFORMADO, "",
        "## Critérios de aceite", "",
        (criterios + f"\n\n_Origem: {origem_criterios}._") if criterios else NAO_INFORMADO, "",
        "## Relacionamentos", "", "\n".join(rel) or "_Nenhum relacionamento informado._", "",
        "## Anexos (metadados)", "", "\n".join(anexos) or "_Sem anexos._", "",
    ]
    return "\n".join(linhas)
