"""Matriz de Conformidade em Excel (openpyxl). Lê SOMENTE o snapshot da avaliação e os metadados de revisão e emissão —
o mesmo snapshot do Parecer em PDF. Uma linha por unidade de avaliação, com filtros e cabeçalho fixo. Sem macros.
Abas: Resumo · Matriz de Conformidade · Verif. complementares · Limitações · Política · Rastreabilidade.
"""
from __future__ import annotations

import io
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from ..rules.engine import METODOS
from . import ROTULO_ESTADO, ROTULO_RESULTADO, ROTULO_SEVERIDADE, ROTULO_VEREDITO

AZUL, SUAVE = "2053A0", "EAF2FC"
COR_ESTADO = {"conforme": "E6F4EE", "nao_conforme": "FDECEA", "nao_aplicavel": "EEF2F7", "nao_avaliado": "FFF5E1",
              "parcialmente_avaliado": "FFF5E1", "erro_execucao": "F8EAF6"}
BORDA = Border(*(Side(style="thin", color="DCE4EE"),) * 4)


def _seguro(v):
    """Texto que o Excel não interpreta como fórmula."""
    if isinstance(v, str):
        v = "".join(c for c in v if c >= " " or c in "\n\t")
        return "'" + v if v[:1] in ("=", "+", "-", "@") else v
    return v


def _data(iso) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%d/%m/%Y %H:%M") if iso else ""
    except ValueError:
        return str(iso)


def _aba(wb: Workbook, titulo: str, cab: list[str], linhas: list[list], larguras: list[int], cor_por_linha=None):
    ws = wb.create_sheet(titulo)
    ws.append(cab)
    for c in ws[1]:
        c.font, c.fill, c.border = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor=AZUL), BORDA
        c.alignment = Alignment(vertical="center", wrap_text=True)
    for n, l in enumerate(linhas, start=2):
        ws.append([_seguro(x) for x in l])
        cor = cor_por_linha(l) if cor_por_linha else None
        for c in ws[n]:
            c.alignment, c.border = Alignment(vertical="top", wrap_text=True), BORDA
            if cor:
                c.fill = PatternFill("solid", fgColor=cor)
    for i, w in enumerate(larguras, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(cab))}{max(len(linhas) + 1, 2)}"
    ws.row_dimensions[1].height = 30
    return ws


def gerar(s: dict, meta: dict) -> bytes:
    em, av = meta.get("emissao"), meta["avaliacao"]
    g, ind, pol = s["gate"], s["indicadores"], s.get("politica")
    revs = meta.get("revisoes") or []
    rev_por = {}
    for r in revs:
        rev_por.setdefault((r["alvo_tipo"], r["alvo_chave"]), []).append(f"{r['posicao_texto']} — {r['revisado_por']} ({_data(r['criado_em'])}): {r['justificativa']}")
    wb = Workbook()

    # ------------------------------------------------------------------ Resumo
    ws = wb.active
    ws.title = "Resumo"
    pe = ind.get("por_estado") or {}
    ncc = meta.get("nao_conformidades") or g.get("nao_conformidades_comprovadas") or {}
    linhas = [
        ("Matriz de Conformidade — Engenharia de Dados | QA Local", ""),
        ("Documento", em["numero"] if em else f"PRÉVIA da avaliação nº {av['sequencia']} (sem emissão formal)"),
        ("Situação do documento", meta.get("situacao_documento") or ("emitido formalmente" if em else "não emitido formalmente")),
        ("Projeto", f"{s['projeto']['nome']} · {s['projeto'].get('entidade') or ''}"),
        ("Demandas e fontes vinculadas", "; ".join(f"{x['tipo_texto']}: {x['rotulo']}" for x in s.get("fontes") or []) or "nenhuma"),
        ("Execução", f"Análise nº {s['analise']['id']} ({s['analise']['modo']}), concluída em {_data(s['analise'].get('finalizado_em'))}, por {s['analise'].get('solicitado_por') or 'não informado'}"),
        ("Avaliação de qualidade", f"nº {av['sequencia']}, gerada em {_data(av['criado_em'])}; motor {s['motor_versao']}"),
        ("SHA-256 do conteúdo avaliado", av["snapshot_sha256"]),
        ("", ""),
        ("Resultado do Quality Gate", ROTULO_RESULTADO.get(g["resultado"], g["resultado"])),
        ("Justificativa", " ".join(g.get("justificativas") or [])),
        ("Aviso", s.get("aviso", "")),
        ("", ""),
        ("ICT — Índice de Conformidade Técnica (%)", ind.get("ict") if ind.get("ict") is not None else "não calculável"),
        ("ICV — Índice de Cobertura das Verificações (%)", ind.get("icv") if ind.get("icv") is not None else "não calculável"),
        ("Valores provisórios (sem política aprovada)?", "sim" if ind.get("provisorio") else "não"),
        ("Nota de conformidade já existente no QA (indicador anterior, não é o ICT)", s["analise"].get("nota_conformidade") if s["analise"].get("nota_conformidade") is not None else "sem nota"),
        ("", ""),
        ("Unidades de avaliação", ind.get("total_unidades", 0)),
    ] + [(f"   {ROTULO_ESTADO[e]}", pe.get(e, 0)) for e in ROTULO_ESTADO] + [
        ("", ""),
        ("Não conformidades comprovadas", ncc.get("total", 0)),
        ("   de regras aprovadas", ncc.get("regras", 0)),
        ("   de verificações complementares", ncc.get("verificacoes_complementares", 0)),
        ("   erros técnicos do diagnóstico", ncc.get("erros_tecnicos", 0)),
        ("   bloqueantes", len(g.get("bloqueantes") or [])),
        ("", ""),
        ("Revisões humanas registradas", len(revs)),
        ("Emissão formal", f"{em['numero']} por {em['emitido_por']} em {_data(em['emitido_em'])} — {em['conclusao_texto']}" if em else "não emitido"),
        ("Considerações de quem emitiu", (em or {}).get("consideracoes") or ""),
        ("Avaliação desatualizada?", "; ".join(meta.get("desatualizada") or []) or "não"),
    ]
    for k, v in linhas:
        ws.append([_seguro(k), _seguro(v)])
    ws["A1"].font = Font(bold=True, size=14, color=AZUL)
    for r in range(2, ws.max_row + 1):
        ws.cell(r, 1).font = Font(bold=True)
        ws.cell(r, 2).alignment = Alignment(wrap_text=True, vertical="top")
        if ws.cell(r, 1).value:
            ws.cell(r, 1).fill = PatternFill("solid", fgColor=SUAVE)
    for r in (14, 15):
        if isinstance(ws.cell(r, 2).value, float):
            ws.cell(r, 2).number_format = "0.0"
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 58, 110

    # ------------------------------------------------------------------ Matriz de Conformidade
    comp_por_alvo: dict[tuple, list[str]] = {}
    for c in s.get("complementares") or []:
        comp_por_alvo.setdefault((c["alvo"].get("artefato_nome"), str(c["alvo"].get("objeto") or "").upper()), []).append(f"{c['gatilho']}: {ROTULO_VEREDITO[c['veredito']]}")
    cab = ["Composição", "Regra", "Título da regra", "Versão da regra", "Hash do conteúdo aprovado", "Categoria", "Criticidade", "Bloqueante",
           "Método", "Artefato", "Versão do artefato", "SHA-256 do artefato", "Objeto técnico", "Linha", "Estado", "Fração verificada",
           "Ocorrências", "Evidência", "Recomendação", "Motivo / o que é necessário", "Verificação complementar no mesmo alvo", "Revisão humana", "Chave da unidade"]
    linhas = []
    for grupo, lista in (("Indicadores", s.get("unidades") or []), ("Informativa (fora dos índices)", s.get("informativas") or [])):
        for u in lista:
            linhas.append([grupo, u["regra_codigo"], u["regra_titulo"], u["regra_versao"], u["regra_hash"], u.get("categoria") or "",
                           ROTULO_SEVERIDADE.get(u["severidade"], u["severidade"]), "sim" if u.get("bloqueante") else "não", METODOS.get(u.get("metodo"), u.get("metodo") or ""),
                           u["artefato_nome"], u.get("artefato_versao") or "", u["artefato_sha256"], u["objeto"], u.get("linha") or "",
                           ROTULO_ESTADO.get(u["estado"], u["estado"]), u["fracao"] if u.get("fracao") is not None else "", u.get("ocorrencias") or "",
                           u["evidencia"], u.get("recomendacao") or "", u["motivo"], "; ".join(comp_por_alvo.get((u["artefato_nome"], str(u["objeto"]).upper()), [])),
                           " | ".join(rev_por.get(("unidade", u["chave"]), [])), u["chave"]])
    inv = {v: k for k, v in ROTULO_ESTADO.items()}
    _aba(wb, "Matriz de Conformidade", cab, linhas, [16, 14, 40, 9, 22, 14, 12, 11, 16, 32, 9, 22, 30, 7, 18, 10, 11, 60, 44, 50, 30, 50, 18],
         cor_por_linha=lambda l: COR_ESTADO.get(inv.get(l[14], ""), None))

    # ------------------------------------------------------------------ Verificações complementares
    linhas = []
    for c in s.get("complementares") or []:
        for e in c["evidencias"]:
            numeros = "; ".join(f"{k.replace('_', ' ')}: {v}" for k, v in (e.get("numeros") or {}).items())
            linhas.append([c["gatilho"], c["gatilho_versao"], c["titulo"], ROTULO_SEVERIDADE.get(c["severidade"], c["severidade"]), "sim" if c.get("bloqueante") else "não",
                           c["alvo"].get("artefato_nome") or "", c["alvo"].get("linha") or "", c["alvo"].get("objeto") or "", c["alvo"].get("detalhe") or "",
                           c["hipotese"], (c.get("origem") or {}).get("descricao") or "", e["tipo"], e["descricao"],
                           e["resultado"] + (f" — {e['explicacao']}" if e.get("explicacao") else "") + (f" — {e['declaracao']}" if e.get("declaracao") else ""),
                           numeros, "sim" if e.get("sintetico") else "", (e.get("fonte") or {}).get("artefato_nome") or "", (e.get("fonte") or {}).get("artefato_sha256") or "",
                           ROTULO_VEREDITO[c["veredito"]], c["justificativa"], c.get("requer") or "",
                           "sim" if c.get("coberta_por_unidade") else "não", " | ".join(rev_por.get(("complementar", c["id"]), [])), c["id"]])
    _aba(wb, "Verif. complementares",
         ["Gatilho", "Versão", "Título", "Criticidade", "Bloqueante", "Artefato", "Linha", "Objeto", "Detalhe", "Hipótese", "Origem", "Método", "Verificação",
          "Resultado", "Números", "Dados sintéticos", "Fonte da evidência", "SHA-256 da fonte", "Veredito", "Conclusão", "O que é necessário",
          "Já contada em regra", "Revisão humana", "Identificador"],
         linhas, [14, 8, 30, 12, 11, 30, 7, 26, 30, 50, 34, 12, 40, 60, 40, 10, 30, 22, 14, 60, 44, 12, 50, 18])

    # ------------------------------------------------------------------ Limitações
    linhas = [[x["tipo"].replace("_", " "), x["descricao"], "sim" if x.get("relevante") else "não", x.get("requer") or ""] for x in s.get("limitacoes") or []]
    linhas += [["unidades não avaliadas", f"{x['unidades']} unidade(s): {x['motivo']}", "pesa no ICV", ""] for x in s.get("nao_avaliadas_por_motivo") or []]
    linhas += [["erro técnico comprovado", f"{e['codigo']} em {e.get('objeto') or '—'} ({e.get('artefato_nome') or '—'}): {e['evidencia']}",
                "bloqueante" if e.get("bloqueante") else ("contado na verificação complementar" if e.get("coberto_por") else "não conformidade"), e.get("recomendacao") or ""]
               for e in s.get("erros_comprovados") or []]
    linhas += [["regra fora da composição", f"{x.get('codigo')} — {x.get('titulo')}", "não entra nos índices", x.get("motivo") or ""] for x in s.get("fora_da_composicao") or []]
    _aba(wb, "Limitações", ["Tipo", "Descrição", "Efeito na classificação", "O que é necessário / motivo"], linhas, [28, 100, 30, 70])

    # ------------------------------------------------------------------ Política
    linhas = []
    if pol:
        p = pol["parametros"]
        linhas = [["Versão", pol["versao"]], ["Hash dos parâmetros", pol["hash"]], ["Aprovada por", pol["aprovada_por"]], ["Aprovada em", _data(pol["aprovada_em"])],
                  ["ICT mínimo (%)", p["ict"]["minimo"]], ["ICT desejável (%)", p["ict"]["desejavel"]], ["ICV mínimo (%)", p["icv"]["minimo"]], ["ICV desejável (%)", p["icv"]["desejavel"]]]
        linhas += [[f"Peso — criticidade {ROTULO_SEVERIDADE[k].lower()}", p["pesos"][k]] for k in ROTULO_SEVERIDADE]
        linhas += [["Bloqueio — regras", ", ".join(p["bloqueio"]["regras"]) or "nenhuma"], ["Bloqueio — criticidades", ", ".join(p["bloqueio"]["severidades"]) or "nenhuma"],
                   ["Bloqueio — gatilhos", ", ".join(p["bloqueio"]["gatilhos"]) or "nenhum"], ["Bloqueio — diagnósticos", ", ".join(p["bloqueio"]["diagnosticos"]) or "nenhum"],
                   ["Limitações relevantes", ", ".join(x.replace("_", " ") for x in p["limitacoes_relevantes"]) or "nenhuma"]]
    else:
        linhas = [["Política", "nenhuma política aprovada: índices provisórios, sem classificação"]]
    linhas += [["", ""], ["Ordem da classificação", "1 não apto (não conformidade bloqueante comprovada) · 2 inconclusivo (ICT não calculável, ICV abaixo do mínimo ou "
                "verificação bloqueante sem conclusão) · 3 não apto (ICT abaixo do mínimo) · 4 apto com ressalvas · 5 apto. Valores sem arredondamento."],
               ["Caráter", s.get("aviso", "")]]
    _aba(wb, "Política", ["Parâmetro", "Valor"], linhas, [44, 120])

    # ------------------------------------------------------------------ Rastreabilidade
    linhas = [["Artefato", a["nome"], a["tipo"], a.get("versao") or "", a.get("fonte") or "", a["sha256"], _data(a.get("enviado_em"))] for a in s["escopo"]["artefatos"]]
    linhas += [["Regra aplicada", f"{r['codigo']} — {r['titulo']}", ROTULO_SEVERIDADE.get(r["severidade"], r["severidade"]), f"v{r['versao']}",
                f"aprovada por {r.get('aprovada_por') or '—'}", r["hash_conteudo"], _data(r.get("aprovada_em"))] for r in s.get("regras") or []]
    linhas += [["Amostra de dados", x["artefato_nome"], "sintética" if x["sintetico"] else "amostra", "", f"{x['linhas']} linha(s)", x["artefato_sha256"], ""]
               for x in s.get("amostras") or []]
    linhas += [["Agente da execução", x.get("agente") or "", x.get("status") or "", "", "", "", ""] for x in s["analise"].get("agentes") or []]
    linhas += [["Revisão humana", f"{r['revisado_por']} — {r['posicao_texto']}", r.get("perfil") or "", "", f"{r['alvo_tipo']} {r.get('alvo_chave') or ''}".strip(),
                r["justificativa"], _data(r["criado_em"])] for r in revs]
    _aba(wb, "Rastreabilidade", ["Item", "Nome", "Tipo / criticidade / situação", "Versão", "Origem / detalhe", "SHA-256 / hash / justificativa", "Data"],
         linhas, [20, 60, 26, 9, 34, 70, 18])

    wb.properties.title = "Matriz de Conformidade"
    wb.properties.creator = "Engenharia de Dados | QA Local"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
