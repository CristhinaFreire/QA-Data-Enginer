"""Parecer de Conformidade Técnica em PDF (ReportLab). Lê SOMENTE o snapshot da avaliação e os metadados de revisão e
emissão — o mesmo snapshot da Matriz em Excel. Não consulta banco, rede nem IA.

Sem emissão formal, o documento sai marcado como PRÉVIA. Identidade visual: a paleta e o nome da plataforma (o logotipo
oficial não é recriado com texto ou símbolos). Fontes padrão do PDF (Helvetica), para não depender de arquivos do sistema.
"""
from __future__ import annotations

import io
from datetime import datetime

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.platypus import KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from ..rules.engine import METODOS
from . import ROTULO_ESTADO, ROTULO_RESULTADO, ROTULO_SEVERIDADE, ROTULO_VEREDITO

PLATAFORMA = "Engenharia de Dados | QA Local"
AZUL, AZUL_SUAVE, TEXTO, MUDO, LINHA = colors.HexColor("#2053A0"), colors.HexColor("#EAF2FC"), colors.HexColor("#172B4D"), colors.HexColor("#64748B"), colors.HexColor("#DCE4EE")
COR_RESULTADO = {"apto": colors.HexColor("#127050"), "apto_com_ressalvas": colors.HexColor("#9A5B00"), "nao_apto": colors.HexColor("#B42318"),
                 "inconclusivo": colors.HexColor("#4B5B70"), "sem_gate": colors.HexColor("#4B5B70")}
FUNDO_RESULTADO = {"apto": colors.HexColor("#E6F4EE"), "apto_com_ressalvas": colors.HexColor("#FFF5E1"), "nao_apto": colors.HexColor("#FDECEA"),
                   "inconclusivo": colors.HexColor("#EEF2F7"), "sem_gate": colors.HexColor("#EEF2F7")}
LARGURA = A4[0] - 36 * mm
MAX_LINHAS = 60          # por tabela no PDF; a Matriz em Excel traz todas as linhas

E = {
    "h1": ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=17, leading=21, textColor=AZUL, spaceAfter=2),
    "sub": ParagraphStyle("sub", fontName="Helvetica", fontSize=9.5, leading=13, textColor=MUDO, spaceAfter=8),
    "h2": ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=12, leading=15, textColor=AZUL, spaceBefore=12, spaceAfter=5),
    "p": ParagraphStyle("p", fontName="Helvetica", fontSize=9.2, leading=12.6, textColor=TEXTO, spaceAfter=4),
    "peq": ParagraphStyle("peq", fontName="Helvetica", fontSize=8, leading=10.4, textColor=MUDO, spaceAfter=3),
    "cel": ParagraphStyle("cel", fontName="Helvetica", fontSize=7.8, leading=9.8, textColor=TEXTO),
    "celb": ParagraphStyle("celb", fontName="Helvetica-Bold", fontSize=7.8, leading=9.8, textColor=TEXTO),
    "cab": ParagraphStyle("cab", fontName="Helvetica-Bold", fontSize=7.8, leading=9.8, textColor=colors.white),
    "res": ParagraphStyle("res", fontName="Helvetica-Bold", fontSize=16, leading=20, alignment=TA_CENTER),
    "aviso": ParagraphStyle("aviso", fontName="Helvetica-Oblique", fontSize=8.5, leading=11.5, textColor=TEXTO),
}


def _t(v) -> str:
    """Texto seguro para o PDF: escapa marcação e troca o que a fonte padrão não tem."""
    s = "" if v is None else str(v)
    s = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    for a, b in (("≥", ">="), ("≤", "<="), ("→", "->"), ("›", ">"), ("✓", "sim"), (" ", " ")):
        s = s.replace(a, b)
    return s.encode("cp1252", "replace").decode("cp1252")


def _P(v, estilo="cel") -> Paragraph:
    return Paragraph(_t(v), E[estilo])


def _num(v, casas=1) -> str:
    return "não calculável" if v is None else f"{v:.{casas}f}".replace(".", ",") + "%"


def _data(iso: str | None) -> str:
    if not iso:
        return "—"
    try:
        return datetime.fromisoformat(iso).strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return str(iso)


def _tabela(cab: list[str], linhas: list[list], larguras: list[float], zebra: bool = True) -> Table:
    dados = [[_P(c, "cab") for c in cab]] + [[c if isinstance(c, Paragraph) else _P(c) for c in l] for l in linhas]
    t = Table(dados, colWidths=[LARGURA * w for w in larguras], repeatRows=1)
    estilo = [("BACKGROUND", (0, 0), (-1, 0), AZUL), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("GRID", (0, 0), (-1, -1), 0.4, LINHA),
              ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4), ("TOPPADDING", (0, 0), (-1, -1), 3),
              ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    if zebra:
        estilo += [("BACKGROUND", (0, i), (-1, i), colors.HexColor("#F8FAFD")) for i in range(2, len(dados), 2)]
    t.setStyle(TableStyle(estilo))
    return t


def _ficha(pares: list[tuple[str, object]]) -> Table:
    t = Table([[_P(k, "celb"), _P(v)] for k, v in pares], colWidths=[LARGURA * 0.27, LARGURA * 0.73])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.3, LINHA), ("BACKGROUND", (0, 0), (0, -1), AZUL_SUAVE),
                           ("LEFTPADDING", (0, 0), (-1, -1), 5), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    return t


def _limitada(linhas: list, rotulo: str) -> list:
    return [_P(f"Exibidas as {MAX_LINHAS} primeiras de {len(linhas)} {rotulo}. A lista completa está na Matriz de Conformidade (Excel).", "peq")] \
        if len(linhas) > MAX_LINHAS else []


class _Paginas(canvas.Canvas):
    """Cabeçalho, rodapé e "Página X de Y" em todas as páginas."""
    def __init__(self, *a, dados=None, **k):
        super().__init__(*a, **k)
        self._salvas, self._dados = [], dados or {}

    def showPage(self):
        self._salvas.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._salvas)
        for estado in self._salvas:
            self.__dict__.update(estado)
            self._moldura(total)
            super().showPage()
        super().save()

    def _moldura(self, total: int) -> None:
        w, h = A4
        d = self._dados
        self.setFillColor(AZUL)
        self.rect(0, h - 15 * mm, w, 15 * mm, stroke=0, fill=1)
        self.setFillColor(colors.white)
        self.setFont("Helvetica-Bold", 10)
        self.drawString(18 * mm, h - 9.5 * mm, _t(PLATAFORMA))
        self.setFont("Helvetica", 8.5)
        self.drawRightString(w - 18 * mm, h - 9.5 * mm, _t(d.get("titulo", "")))
        self.setStrokeColor(LINHA)
        self.line(18 * mm, 13 * mm, w - 18 * mm, 13 * mm)
        self.setFillColor(MUDO)
        self.setFont("Helvetica", 7.5)
        self.drawString(18 * mm, 9 * mm, _t(d.get("rodape", "")))
        self.drawRightString(w - 18 * mm, 9 * mm, f"Página {self._pageNumber} de {total}")
        if d.get("previa"):
            self.saveState()
            self.setFillColor(colors.HexColor("#B42318"))
            self.setFillAlpha(0.10)
            self.setFont("Helvetica-Bold", 44)
            self.translate(w / 2, h / 2)
            self.rotate(40)
            self.drawCentredString(0, 0, _t(d.get("marca") or "PRÉVIA — NÃO EMITIDO"))
            self.restoreState()


def gerar(s: dict, meta: dict) -> bytes:
    """PDF do parecer a partir do snapshot ``s`` e de ``meta`` (avaliação, revisões, emissão ou ``None``)."""
    em, av = meta.get("emissao"), meta["avaliacao"]
    g, ind, pol = s["gate"], s["indicadores"], s.get("politica")
    res = g["resultado"]
    numero = em["numero"] if em else f"PRÉVIA da avaliação nº {av['sequencia']}"
    f = []
    f += [Paragraph(_t("Parecer de Conformidade Técnica"), E["h1"]),
          Paragraph(_t(f"{numero} · Projeto {s['projeto']['nome']} · Análise nº {s['analise']['id']}"
                       + (f" — {s['analise']['nome']}" if s['analise'].get('nome') else "")), E["sub"])]

    # --- resultado em destaque
    caixa = Table([[Paragraph(_t(ROTULO_RESULTADO.get(res, res).upper()), ParagraphStyle("r", parent=E["res"], textColor=COR_RESULTADO.get(res, TEXTO)))],
                   [Paragraph(_t(s.get("aviso", "")), ParagraphStyle("a", parent=E["aviso"], alignment=TA_CENTER))]], colWidths=[LARGURA])
    caixa.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), FUNDO_RESULTADO.get(res, AZUL_SUAVE)), ("BOX", (0, 0), (-1, -1), 0.8, COR_RESULTADO.get(res, AZUL)),
                               ("TOPPADDING", (0, 0), (-1, 0), 9), ("BOTTOMPADDING", (0, -1), (-1, -1), 8), ("LEFTPADDING", (0, 0), (-1, -1), 10),
                               ("RIGHTPADDING", (0, 0), (-1, -1), 10)]))
    f += [caixa, Spacer(1, 6)]
    if not em:
        f.append(_P((meta.get("situacao_documento") or "Avaliação automatizada NÃO EMITIDA FORMALMENTE")
                    + ". Este documento é uma exportação da avaliação automatizada, para consulta: não tem número de parecer nem conclusão de revisor.", "celb"))
        f.append(Spacer(1, 4))

    # --- 1. identificação
    f.append(Paragraph("1. Identificação", E["h2"]))
    demandas = "; ".join(f"{x['tipo_texto']}: {x['rotulo']}" + (" (simulado)" if x.get("simulado") else "") for x in s.get("fontes") or []) or "Nenhuma fonte vinculada ao projeto."
    f.append(_ficha([("Projeto", f"{s['projeto']['nome']} · {s['projeto'].get('entidade') or ''} · responsável: {s['projeto'].get('responsavel') or 'não informado'}"),
                     ("Demandas e fontes vinculadas", demandas),
                     ("Execução", f"Análise nº {s['analise']['id']}, modo {s['analise']['modo']}, situação {s['analise']['status']}, "
                                  f"de {_data(s['analise'].get('iniciado_em'))} a {_data(s['analise'].get('finalizado_em'))}"),
                     ("Responsável pela execução", s["analise"].get("solicitado_por") or "não informado"),
                     ("Avaliação de qualidade", f"nº {av['sequencia']} do projeto, gerada em {_data(av['criado_em'])} "
                                                f"({'automaticamente após a análise' if av.get('origem') == 'automatica' else 'reaplicando a política vigente'}); motor {s['motor_versao']}"),
                     ("Política aplicada", f"versão {pol['versao']}, aprovada por {pol['aprovada_por']} em {_data(pol['aprovada_em'])}" if pol else "nenhuma política aprovada"),
                     ("Integridade", f"SHA-256 do conteúdo avaliado: {av['snapshot_sha256']}")]))

    # --- 2. resumo executivo
    f.append(Paragraph("2. Resumo executivo", E["h2"]))
    pe = ind.get("por_estado") or {}
    ncc = meta.get("nao_conformidades") or g.get("nao_conformidades_comprovadas") or {}
    f.append(_P(f"O Quality Gate classificou esta execução como {ROTULO_RESULTADO.get(res, res).upper()}. "
                f"Índice de Conformidade Técnica (ICT): {_num(ind.get('ict'))}. Índice de Cobertura das Verificações (ICV): {_num(ind.get('icv'))}. "
                f"Foram consideradas {ind.get('total_unidades', 0)} unidade(s) de avaliação de {len(s.get('regras') or [])} regra(s) aprovada(s) e habilitada(s); "
                f"{ncc.get('total', 0)} não conformidade(s) comprovada(s), das quais {len(g.get('bloqueantes') or [])} bloqueante(s).", "p"))
    f.append(_P("Justificativa da classificação:", "celb"))
    for j in g.get("justificativas") or []:
        f.append(_P("• " + j, "p"))
    if meta.get("desatualizada"):
        f.append(_P("Atenção — esta avaliação pode estar desatualizada: " + "; ".join(meta["desatualizada"]) + ".", "aviso"))

    # --- 3. escopo
    f.append(Paragraph("3. Escopo da avaliação", E["h2"]))
    arts = s["escopo"]["artefatos"]
    f.append(_P(f"{'Projeto inteiro' if s['escopo']['tipo'] == 'projeto_inteiro' else 'Seleção de arquivos'}: {len(arts)} arquivo(s). "
                "A lista com versões e hashes está na seção de rastreabilidade.", "p"))

    # --- 4. indicadores e metodologia
    f.append(Paragraph("4. Indicadores e metodologia de cálculo", E["h2"]))
    lim_i, lim_c = (pol or {}).get("parametros", {}).get("ict", {}), (pol or {}).get("parametros", {}).get("icv", {})
    ib, cb = ind.get("ict_base") or {}, ind.get("icv_base") or {}
    f.append(_tabela(["Indicador", "Valor", "Mínimo", "Desejável", "Base do cálculo"], [
        ["ICT — Índice de Conformidade Técnica", _num(ind.get("ict")), _num(lim_i.get("minimo"), 0) if lim_i else "—", _num(lim_i.get("desejavel"), 0) if lim_i else "—",
         f"peso conforme {ib.get('peso_conforme', 0):g} ÷ peso verificado {ib.get('peso_verificado', 0):g} ({ib.get('unidades_verificadas', 0)} unidade(s) verificada(s))"],
        ["ICV — Índice de Cobertura das Verificações", _num(ind.get("icv")), _num(lim_c.get("minimo"), 0) if lim_c else "—", _num(lim_c.get("desejavel"), 0) if lim_c else "—",
         f"{cb.get('verificadas', 0):g} verificada(s) ÷ {cb.get('aplicaveis', 0)} aplicável(is)"]], [0.30, 0.13, 0.10, 0.11, 0.36], zebra=False))
    f.append(Spacer(1, 4))
    pesos = ind.get("pesos") or {}
    f.append(_P("ICT = soma dos pesos das unidades conformes ÷ soma dos pesos das unidades conformes e não conformes. Pesos por criticidade: "
                + ", ".join(f"{ROTULO_SEVERIDADE[k].lower()} {pesos.get(k, 0):g}" for k in ROTULO_SEVERIDADE) + ". "
                "ICV = unidades efetivamente verificadas ÷ unidades aplicáveis, sem ponderação; unidade parcialmente avaliada conta pela fração "
                "objetivamente mensurada. Unidades não aplicáveis ficam fora dos dois denominadores e regras informativas não entram nos índices. "
                "A classificação usa os valores sem arredondamento." + (" Valores PROVISÓRIOS: calculados com os pesos iniciais, sem política aprovada." if ind.get("provisorio") else ""), "peq"))
    f.append(_tabela(["Estado das verificações"] + [ROTULO_ESTADO[e] for e in ROTULO_ESTADO],
                     [["Unidades"] + [str(pe.get(e, 0)) for e in ROTULO_ESTADO]]
                     + [[ROTULO_SEVERIDADE.get(sev, sev)] + [str(v.get(e, 0)) for e in ROTULO_ESTADO] for sev, v in (ind.get("por_severidade") or {}).items()],
                     [0.22] + [0.13] * 6))
    if s.get("analise", {}).get("nota_conformidade") is not None:
        f.append(_P(f"Nota de conformidade já existente no QA (indicador anterior, calculado por objeto e sem ponderação; não é o ICT): "
                    f"{_num(s['analise']['nota_conformidade'])}.", "peq"))

    # --- 5. quality gate
    f.append(Paragraph("5. Resultado do Quality Gate", E["h2"]))
    etapas = {1: "há não conformidade bloqueante comprovada", 2: "ICT não calculável, cobertura abaixo do mínimo ou verificação bloqueante sem conclusão",
              3: "ICT abaixo do mínimo, com cobertura suficiente", 4: "abaixo do desejável, não conformidade não bloqueante ou limitação relevante",
              5: "limites desejáveis atendidos, sem não conformidade nem limitação relevante", 0: "sem política aprovada"}
    f.append(_P(f"Classificação: {ROTULO_RESULTADO.get(res, res)} — decidida na etapa {g.get('etapa')} da ordem de avaliação ({etapas.get(g.get('etapa'), '')}).", "p"))
    if g.get("bloqueantes"):
        f.append(_tabela(["Tipo", "Código", "Objeto", "Artefato"],
                         [[{"regra": "regra aprovada", "verificacao_complementar": "verificação complementar", "erro_comprovado": "erro técnico comprovado"}.get(b["tipo"], b["tipo"]),
                           b["codigo"], b.get("objeto") or "—", b.get("artefato") or "—"] for b in g["bloqueantes"][:MAX_LINHAS]],
                         [0.24, 0.16, 0.30, 0.30]))
    for x in g.get("pendencias_bloqueantes") or []:
        f.append(_P("• Pendência bloqueante: " + x, "p"))

    # --- 6. não conformidades
    f.append(Paragraph("6. Não conformidades e criticidade", E["h2"]))
    nc = sorted([u for u in s["unidades"] if u["estado"] == "nao_conforme"], key=lambda u: (not u["bloqueante"], list(ROTULO_SEVERIDADE).index(u["severidade"]) if u["severidade"] in ROTULO_SEVERIDADE else 9, u["regra_codigo"]))
    if nc:
        f.append(_tabela(["Regra (versão)", "Criticidade", "Objeto", "Artefato : linha", "Evidência"],
                         [[f"{u['regra_codigo']} (v{u['regra_versao']}) — {u['regra_titulo']}", ROTULO_SEVERIDADE.get(u["severidade"], u["severidade"]) + (" · BLOQUEANTE" if u["bloqueante"] else ""),
                           u["objeto"], f"{u['artefato_nome'] or '—'}" + (f" : {u['linha']}" if u.get("linha") else ""),
                           u["evidencia"] + (f" Recomendação: {u['recomendacao']}" if u.get("recomendacao") else "")] for u in nc[:MAX_LINHAS]],
                         [0.22, 0.15, 0.15, 0.16, 0.32]))
        f += _limitada(nc, "não conformidades")
    else:
        f.append(_P("Nenhuma não conformidade de regra aprovada nesta avaliação.", "p"))
    erros = [e for e in s.get("erros_comprovados") or [] if not e.get("coberto_por")]
    if erros:
        f.append(_P("Erros técnicos comprovados pelo diagnóstico (não decorrem de regra aprovada; não entram no ICT):", "celb"))
        f.append(_tabela(["Código", "Criticidade", "Objeto", "Artefato : linha", "Evidência e recomendação"],
                         [[e["codigo"], ROTULO_SEVERIDADE.get(e["severidade"], e["severidade"]) + (" · BLOQUEANTE" if e.get("bloqueante") else ""), e.get("objeto") or "—",
                           f"{e.get('artefato_nome') or '—'}" + (f" : {e['linha']}" if e.get("linha") else ""),
                           e["evidencia"] + (f" Recomendação: {e['recomendacao']}" if e.get("recomendacao") else "")] for e in erros[:MAX_LINHAS]],
                         [0.14, 0.12, 0.17, 0.19, 0.38]))
        f += _limitada(erros, "erros técnicos")

    # --- 7. verificações complementares
    f.append(Paragraph("7. Verificações complementares", E["h2"]))
    comps = s.get("complementares") or []
    if comps:
        f.append(_P("Hipóteses levantadas na execução e conferidas por métodos distintos (estrutural, declarado e dados). Evidência de dados vem "
                    "de amostra anexada ao projeto: demonstra o comportamento do desenvolvimento e não afirma nada sobre os dados corporativos.", "peq"))
        for c in comps[:MAX_LINHAS]:
            linhas = [[e["tipo"].capitalize() + (" (dados sintéticos)" if e.get("sintetico") else ""), e["descricao"],
                       e["resultado"] + (f" — {e['explicacao']}" if e.get("explicacao") else "") + (f" — {e['declaracao']}" if e.get("declaracao") else "")]
                      for e in c["evidencias"]]
            bloco = [_P(f"{c['gatilho']} · {c['titulo']} · {ROTULO_VEREDITO[c['veredito']].upper()}" + (" · BLOQUEANTE" if c.get("bloqueante") else "")
                        + (" · já contada na regra correspondente" if c.get("coberta_por_unidade") else ""), "celb"),
                     _P(f"Alvo: {c['alvo'].get('objeto') or '—'} em {c['alvo'].get('artefato_nome') or '—'}" + (f", linha {c['alvo']['linha']}" if c['alvo'].get('linha') else "")
                        + (f" · {c['alvo']['detalhe']}" if c['alvo'].get('detalhe') else ""), "cel"),
                     _P("Hipótese: " + c["hipotese"], "cel"),
                     _tabela(["Método", "Verificação", "Resultado"], linhas, [0.18, 0.34, 0.48], zebra=False),
                     _P("Conclusão: " + c["justificativa"] + (f" Requer: {c['requer']}." if c.get("requer") else ""), "cel"), Spacer(1, 6)]
            f.append(KeepTogether(bloco))
        f += _limitada(comps, "verificações complementares")
    else:
        f.append(_P("Nenhuma hipótese acionou verificação complementar nesta execução.", "p"))

    # --- 8. limitações
    f.append(Paragraph("8. Limitações", E["h2"]))
    lims = s.get("limitacoes") or []
    if lims:
        f.append(_tabela(["Limitação", "Relevante para a classificação", "O que é necessário"],
                         [[x["descricao"], "sim" if x.get("relevante") else "não", x.get("requer") or "—"] for x in lims[:MAX_LINHAS]], [0.52, 0.16, 0.32]))
    na = s.get("nao_avaliadas_por_motivo") or []
    if na:
        f.append(_P("Unidades não avaliadas, por motivo (pesam no ICV):", "celb"))
        f.append(_tabela(["Motivo", "Unidades"], [[x["motivo"], str(x["unidades"])] for x in na[:30]], [0.86, 0.14]))
    if not lims and not na:
        f.append(_P("Nenhuma limitação registrada.", "p"))

    # --- 9. rastreabilidade
    f.append(PageBreak())
    f.append(Paragraph("9. Rastreabilidade dos artefatos, versões e hashes", E["h2"]))
    f.append(_tabela(["Arquivo", "Tipo", "Versão", "Origem", "SHA-256"],
                     [[a["nome"], a["tipo"], str(a["versao"]) if a.get("versao") else "—", a.get("fonte") or "—", a["sha256"]] for a in arts[:200]],
                     [0.30, 0.09, 0.07, 0.11, 0.43]))
    if s.get("amostras"):
        f.append(_P("Amostras de dados usadas nas verificações complementares: "
                    + "; ".join(f"{x['artefato_nome']} ({x['linhas']} linha(s){', dados sintéticos' if x['sintetico'] else ''})" for x in s["amostras"]) + ".", "peq"))

    # --- 10. regras e política
    f.append(Paragraph("10. Regras e política aplicadas", E["h2"]))
    regras = s.get("regras") or []
    if regras:
        f.append(_tabela(["Regra", "Versão", "Criticidade", "Bloqueia", "Método", "Aprovação"],
                         [[f"{r['codigo']} — {r['titulo']}", f"v{r['versao']}", ROTULO_SEVERIDADE.get(r["severidade"], r["severidade"]) + (" (informativa)" if r.get("informativa") else ""),
                           "sim" if r.get("bloqueante") else "não", METODOS.get(r.get("metodo"), r.get("metodo") or "—"),
                           f"{r.get('aprovada_por') or '—'}, {_data(r.get('aprovada_em'))}"] for r in regras[:MAX_LINHAS]],
                         [0.36, 0.07, 0.13, 0.09, 0.14, 0.21]))
        f += _limitada(regras, "regras")
    else:
        f.append(_P("Não havia regra aprovada e tecnicamente habilitada no momento da execução.", "p"))
    fora = s.get("fora_da_composicao") or []
    if fora:
        f.append(_P(f"{len(fora)} regra(s) executada(s) fora da composição dos índices (não aprovadas, simulações ou sem validação técnica); a lista está na Matriz.", "peq"))
    if pol:
        b = pol["parametros"]["bloqueio"]
        f.append(_P(f"Política do Quality Gate, versão {pol['versao']} (hash {pol['hash'][:16]}…): ICT mínimo {_num(pol['parametros']['ict']['minimo'], 0)} e desejável "
                    f"{_num(pol['parametros']['ict']['desejavel'], 0)}; ICV mínimo {_num(pol['parametros']['icv']['minimo'], 0)} e desejável {_num(pol['parametros']['icv']['desejavel'], 0)}. "
                    f"Condições de bloqueio — regras: {', '.join(b['regras']) or 'nenhuma'}; criticidades: {', '.join(b['severidades']) or 'nenhuma'}; "
                    f"gatilhos: {', '.join(b['gatilhos']) or 'nenhum'}; diagnósticos: {', '.join(b['diagnosticos']) or 'nenhum'}.", "p"))

    # --- 11. revisão humana e emissão
    f.append(Paragraph("11. Revisão humana", E["h2"]))
    revs = meta.get("revisoes") or []
    if revs:
        alvo = {"avaliacao": "Avaliação", "unidade": "Unidade", "complementar": "Verificação complementar"}
        f.append(_tabela(["Quem", "Quando", "Sobre", "Posição", "Justificativa"],
                         [[f"{r['revisado_por']}" + (f" ({r['perfil']})" if r.get("perfil") else ""), _data(r["criado_em"]),
                           alvo.get(r["alvo_tipo"], r["alvo_tipo"]) + (f" {r['alvo_chave']}" if r.get("alvo_chave") else ""), r["posicao_texto"], r["justificativa"]] for r in revs[:MAX_LINHAS]],
                         [0.20, 0.13, 0.17, 0.14, 0.36]))
        f.append(_P("A revisão humana registra a posição de quem revisou; ela não recalcula os indicadores nem altera a classificação automatizada.", "peq"))
    else:
        f.append(_P("Nenhuma revisão humana registrada até a geração deste documento.", "p"))
    fim = [Paragraph("12. Emissão", E["h2"])]
    if em:
        fim.append(_ficha([("Número do parecer", em["numero"]), ("Emitido por", em["emitido_por"] + (f" ({em['perfil']})" if em.get("perfil") else "")),
                           ("Data da emissão", _data(em["emitido_em"])), ("Conclusão de quem emite", em["conclusao_texto"]),
                           ("Considerações", em.get("consideracoes") or "—")]))
    else:
        fim.append(_P((meta.get("situacao_documento") or "Avaliação automatizada NÃO EMITIDA FORMALMENTE")
                      + ". Documento de PRÉVIA, gerado para consulta. Não houve emissão formal: não tem número de parecer nem conclusão de revisor.", "p"))
    fim += [Spacer(1, 6), _P(s.get("aviso", ""), "aviso")]
    f.append(KeepTogether(fim))

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=22 * mm, bottomMargin=18 * mm,
                            title=f"Parecer de Conformidade Técnica — {numero}", author=PLATAFORMA, subject=f"Projeto {s['projeto']['nome']}",
                            invariant=1)
    dados = {"titulo": f"Parecer de Conformidade Técnica · {numero}", "previa": not em,
             "marca": "NÃO REVISADA · NÃO EMITIDA" if not meta.get("revisoes") else "NÃO EMITIDA FORMALMENTE",
             "rodape": f"Projeto {s['projeto']['nome']} · avaliação nº {av['sequencia']} · conteúdo {av['snapshot_sha256'][:16]}…"
                       + (f" · emitido em {_data(em['emitido_em'])}" if em else " · prévia, sem valor de emissão")}
    doc.build(f, canvasmaker=lambda *a, **k: _Paginas(*a, dados=dados, **k))
    return buf.getvalue()
