"""Renderização da Documentação Técnica em Word sobre o modelo timbrado da QA Local.

O modelo (.docx) fornece cabeçalho, rodapé, estilos, fontes e margens. O corpo é substituído
pelo conteúdo gerado, reproduzindo a formatação dos documentos de referência da Equipe
Engenharia de Dados: capa, sumário (campo TOC), ficha Item × Valor, títulos numerados,
tabelas com cabeçalho azul (B8CCE4 / 17365D, 9 pt), nomes técnicos em Consolas, figuras
centralizadas com legenda em itálico.

Qualquer documento da Equipe pode servir de modelo (DOCX_MODELO): as imagens e o conteúdo
do corpo original são descartados; cabeçalho e rodapé são mantidos.
"""
from __future__ import annotations

import io
import re
import struct
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

from .modelo import DocumentoTecnico, Secao, segmentos

LARGURA_UTIL = 8400          # DXA (A4 com margens de 1751)
LARGURA_IMG_EMU = 5580000    # mesma largura das figuras dos modelos
NOMES_ESTILO = {
    "h1": ("heading 1", "Ttulo1"), "h2": ("heading 2", "Ttulo2"), "h3": ("heading 3", "Ttulo3"),
    "toch": ("toc heading", "CabealhodoSumrio"), "toc1": ("toc 1", "Sumrio1"), "toc2": ("toc 2", "Sumrio2"),
    "toc3": ("toc 3", "Sumrio3"), "citacao": ("intense quote", "CitaoIntensa"), "tabela": ("table grid", "Tabelacomgrade"),
    "link": ("hyperlink", "Hyperlink"),
}
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"
REL_IMG = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"


def _estilos(styles_xml: str) -> dict[str, str]:
    mapa = {}
    for m in re.finditer(r'<w:style\b[^>]*w:styleId="([^"]+)"[^>]*>.*?<w:name w:val="([^"]+)"', styles_xml, re.S):
        mapa[m.group(2).lower()] = m.group(1)
    return {k: mapa.get(nome, padrao) for k, (nome, padrao) in NOMES_ESTILO.items()}


def _png_tamanho(dados: bytes) -> tuple[int, int]:
    return struct.unpack(">II", dados[16:24])


class _Corpo:
    def __init__(self, estilos: dict[str, str]):
        self.e = estilos
        self.xml: list[str] = []
        self.toc: list[tuple[int, str, str]] = []  # (nivel, texto, bookmark)
        self._bm = 500
        self._img = 0
        self.imagens: list[tuple[str, bytes]] = []  # (rid, png)

    # ---------- runs e parágrafos
    @staticmethod
    def run(texto: str, *, codigo=False, negrito=False, italico=False, sz: int | None = None, cor: str | None = None,
            fonte: str | None = None) -> str:
        rpr = []
        f = "Consolas" if codigo else fonte
        if f:
            rpr.append(f'<w:rFonts w:ascii="{f}" w:hAnsi="{f}" w:cs="{f}"/>')
        if negrito:
            rpr.append("<w:b/>")
        if italico:
            rpr.append("<w:i/>")
        if cor:
            rpr.append(f'<w:color w:val="{cor}"/>')
        if sz:
            rpr.append(f'<w:sz w:val="{sz}"/><w:szCs w:val="{sz}"/>')
        return f'<w:r>{"<w:rPr>" + "".join(rpr) + "</w:rPr>" if rpr else ""}<w:t xml:space="preserve">{escape(texto)}</w:t></w:r>'

    def runs(self, texto: str, sz: int | None = None, negrito_base=False, cor=None) -> str:
        return "".join(self.run(t, codigo=e == "codigo", negrito=negrito_base or e == "negrito", sz=sz, cor=cor) for t, e in segmentos(texto))

    def par(self, conteudo: str, ppr: str = "") -> None:
        self.xml.append(f'<w:p>{"<w:pPr>" + ppr + "</w:pPr>" if ppr else ""}{conteudo}</w:p>')

    def titulo(self, texto: str, nivel: int, capa: bool = False) -> None:
        self._bm += 1
        bm = f"_TocDG{self._bm}"
        estilo = self.e[{1: "h1", 2: "h2", 3: "h3"}[nivel]]
        rcapa = '<w:rFonts w:ascii="Open Sans" w:hAnsi="Open Sans" w:cs="Open Sans"/><w:color w:val="003366"/><w:sz w:val="48"/><w:szCs w:val="48"/>'
        if capa:
            ppr = f'<w:pStyle w:val="{estilo}"/><w:jc w:val="center"/><w:rPr>{rcapa}</w:rPr>'
            run = f'<w:r><w:rPr>{rcapa}</w:rPr><w:t xml:space="preserve">{escape(texto)}</w:t></w:r>'
        else:
            ppr = f'<w:pStyle w:val="{estilo}"/>'
            run = f'<w:r><w:t xml:space="preserve">{escape(texto)}</w:t></w:r>'
        self.xml.append(f'<w:p><w:pPr>{ppr}</w:pPr><w:bookmarkStart w:id="{self._bm}" w:name="{bm}"/>{run}<w:bookmarkEnd w:id="{self._bm}"/></w:p>')
        self.toc.append((nivel if not capa else 1, texto, bm))

    def quebra_pagina(self) -> None:
        self.par('<w:r><w:br w:type="page"/></w:r>', '<w:spacing w:after="0" w:line="259" w:lineRule="auto"/>')

    def tabela(self, cab: list[str], linhas: list[list[str]], pesos: list[float] | None = None) -> None:
        n = len(cab)
        if not pesos or len(pesos) != n:
            pesos = []
            for i in range(n):
                maior = max([len(cab[i])] + [min(len(str(l[i])), 70) for l in linhas if i < len(l)])
                pesos.append(max(4, maior))
        total = sum(pesos)
        larguras = [int(LARGURA_UTIL * p / total) for p in pesos]
        larguras[-1] += LARGURA_UTIL - sum(larguras)
        bordas = "".join(f'<w:{b} w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>' for b in ("top", "left", "bottom", "right", "insideH", "insideV"))
        x = [f'<w:tbl><w:tblPr><w:tblStyle w:val="{self.e["tabela"]}"/><w:tblW w:w="0" w:type="auto"/><w:tblBorders>{bordas}</w:tblBorders>'
             '<w:tblCellMar><w:top w:w="40" w:type="dxa"/><w:left w:w="85" w:type="dxa"/><w:bottom w:w="40" w:type="dxa"/><w:right w:w="85" w:type="dxa"/></w:tblCellMar>'
             '<w:tblLook w:val="04A0" w:firstRow="1" w:lastRow="0" w:firstColumn="1" w:lastColumn="0" w:noHBand="0" w:noVBand="1"/></w:tblPr><w:tblGrid>'
             + "".join(f'<w:gridCol w:w="{w}"/>' for w in larguras) + "</w:tblGrid>"]
        x.append('<w:tr><w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>' + "".join(
            f'<w:tc><w:tcPr><w:tcW w:w="{w}" w:type="dxa"/><w:shd w:val="clear" w:color="auto" w:fill="B8CCE4"/></w:tcPr>'
            f'<w:p><w:pPr><w:keepNext/></w:pPr>{self.run(c, negrito=True, cor="17365D", sz=18)}</w:p></w:tc>' for c, w in zip(cab, larguras)) + "</w:tr>")
        for linha in linhas:
            celulas = list(linha) + [""] * (n - len(linha))
            x.append('<w:tr><w:trPr><w:cantSplit/></w:trPr>' + "".join(
                f'<w:tc><w:tcPr><w:tcW w:w="{w}" w:type="dxa"/></w:tcPr><w:p>{self.runs(str(c), sz=18)}</w:p></w:tc>'
                for c, w in zip(celulas, larguras)) + "</w:tr>")
        x.append("</w:tbl>")
        self.xml.append("".join(x))
        self.par("")  # espaço após a tabela, como nos modelos

    def imagem(self, png: bytes, legenda: str) -> None:
        self._img += 1
        rid = f"rIdDocGen{self._img}"
        self.imagens.append((rid, png))
        w, h = _png_tamanho(png)
        cx, cy = LARGURA_IMG_EMU, int(LARGURA_IMG_EMU * h / w)
        n = 9000 + self._img
        self.par(f'<w:r><w:rPr><w:noProof/></w:rPr><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{cx}" cy="{cy}"/>'
                 f'<wp:effectExtent l="0" t="0" r="0" b="0"/><wp:docPr id="{n}" name="Figura {self._img}"/>'
                 f'<wp:cNvGraphicFramePr><a:graphicFrameLocks xmlns:a="{NS_A}" noChangeAspect="1"/></wp:cNvGraphicFramePr>'
                 f'<a:graphic xmlns:a="{NS_A}"><a:graphicData uri="{NS_PIC}"><pic:pic xmlns:pic="{NS_PIC}">'
                 f'<pic:nvPicPr><pic:cNvPr id="{n}" name="figura{self._img}.png"/><pic:cNvPicPr/></pic:nvPicPr>'
                 f'<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
                 f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
                 f'</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>', '<w:keepNext/><w:jc w:val="center"/>')
        self.par(self.run(legenda, italico=True, sz=17), '<w:jc w:val="center"/>')

    def secao(self, sec: Secao, nivel: int, imagens: dict[str, bytes]) -> None:
        self.titulo(sec.titulo, nivel)
        for b in sec.blocos:
            if b["tipo"] == "p":
                self.par(self.runs(b["texto"]))
            elif b["tipo"] == "formula":
                self.par(self.run(b["texto"], codigo=True), '<w:spacing w:after="60"/>')
            elif b["tipo"] == "lista":
                for i, t in enumerate(b["itens"], 1):
                    self.par(self.runs(f"{i}. {t}"), '<w:spacing w:after="60"/>')
            elif b["tipo"] == "tabela":
                self.tabela(b["cabecalho"], b["linhas"], b.get("pesos"))
            elif b["tipo"] == "imagem" and b["nome"] in imagens:
                self.imagem(imagens[b["nome"]], b["legenda"])
        for sub in sec.subsecoes:
            self.secao(sub, nivel + 1, imagens)


def _sumario(e: dict[str, str], entradas: list[tuple[int, str, str]]) -> str:
    estilo = {1: e["toc1"], 2: e["toc2"], 3: e["toc3"]}
    par = []
    for i, (nivel, texto, bm) in enumerate(entradas):
        ini = ('<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> TOC \\o "1-3" \\h \\z \\u </w:instrText></w:r>'
               '<w:r><w:fldChar w:fldCharType="separate"/></w:r>') if i == 0 else ""
        par.append(f'<w:p><w:pPr><w:pStyle w:val="{estilo[nivel]}"/><w:tabs><w:tab w:val="right" w:leader="dot" w:pos="8394"/></w:tabs>'
                   f'<w:rPr><w:noProof/></w:rPr></w:pPr>{ini}<w:hyperlink w:anchor="{bm}" w:history="1">'
                   f'<w:r><w:rPr><w:rStyle w:val="{e["link"]}"/><w:noProof/></w:rPr><w:t xml:space="preserve">{escape(texto)}</w:t></w:r>'
                   '<w:r><w:rPr><w:noProof/><w:webHidden/></w:rPr><w:tab/></w:r>'
                   '<w:r><w:rPr><w:noProof/><w:webHidden/></w:rPr><w:fldChar w:fldCharType="begin"/></w:r>'
                   f'<w:r><w:rPr><w:noProof/><w:webHidden/></w:rPr><w:instrText xml:space="preserve"> PAGEREF {bm} \\h </w:instrText></w:r>'
                   '<w:r><w:rPr><w:noProof/><w:webHidden/></w:rPr><w:fldChar w:fldCharType="separate"/></w:r>'
                   '<w:r><w:rPr><w:noProof/><w:webHidden/></w:rPr><w:fldChar w:fldCharType="end"/></w:r></w:hyperlink></w:p>')
    par.append('<w:p><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>')
    return ('<w:sdt><w:sdtPr><w:docPartObj><w:docPartGallery w:val="Table of Contents"/><w:docPartUnique/></w:docPartObj></w:sdtPr><w:sdtContent>'
            f'<w:p><w:pPr><w:pStyle w:val="{e["toch"]}"/></w:pPr><w:r><w:t>Sumário</w:t></w:r></w:p>' + "".join(par) + "</w:sdtContent></w:sdt>")


def preparar_modelo(dados: bytes) -> dict[str, bytes]:
    """Abre um .docx da Equipe e remove o conteúdo do corpo, figuras do corpo e metadados diretório externo."""
    with zipfile.ZipFile(io.BytesIO(dados)) as z:
        arq = {n: z.read(n) for n in z.namelist() if not n.endswith("/")}
    for n in [n for n in arq if n.startswith("customXml/") or n == "docProps/custom.xml"]:
        del arq[n]
    ct = arq["[Content_Types].xml"].decode("utf-8")
    ct = re.sub(r'<Override PartName="/(customXml/[^"]+|docProps/custom\.xml)"[^>]*/>', "", ct)
    if 'Extension="png"' not in ct:
        ct = ct.replace("<Default ", '<Default Extension="png" ContentType="image/png"/><Default ', 1)
    arq["[Content_Types].xml"] = ct.encode("utf-8")
    raiz_rels = arq.get("_rels/.rels", b"").decode("utf-8")
    arq["_rels/.rels"] = re.sub(r'<Relationship [^>]*Target="docProps/custom\.xml"[^>]*/>', "", raiz_rels).encode("utf-8")
    rels = arq["word/_rels/document.xml.rels"].decode("utf-8")
    rels = re.sub(r'<Relationship [^>]*Target="\.\./customXml/[^"]+"[^>]*/>', "", rels)
    corpo_imgs = re.findall(rf'<Relationship [^>]*Type="{re.escape(REL_IMG)}"[^>]*/>', rels)
    rels = re.sub(rf'<Relationship [^>]*Type="{re.escape(REL_IMG)}"[^>]*/>', "", rels)
    outros = "".join(v.decode("utf-8", "ignore") for k, v in arq.items() if k.endswith(".rels") and k != "word/_rels/document.xml.rels")
    for r in corpo_imgs:
        alvo = re.search(r'Target="([^"]+)"', r).group(1).split("/")[-1]
        if alvo not in outros:
            arq.pop(f"word/media/{alvo}", None)
    arq["word/_rels/document.xml.rels"] = rels.encode("utf-8")
    doc = arq["word/document.xml"].decode("utf-8")
    cab = doc[:doc.index("<w:body>") + len("<w:body>")]
    sect = re.findall(r"<w:sectPr\b.*?</w:sectPr>", doc, re.S)[-1]
    arq["word/document.xml"] = (cab + sect + "</w:body></w:document>").encode("utf-8")
    return arq


def gerar_docx(documento: DocumentoTecnico, modelo: Path) -> bytes:
    arq = preparar_modelo(Path(modelo).read_bytes())
    e = _estilos(arq["word/styles.xml"].decode("utf-8"))
    c = _Corpo(e)
    # capa (como nos modelos: três linhas em branco, título do documento, equipe, título do produto)
    rcapa = '<w:rFonts w:ascii="Open Sans" w:hAnsi="Open Sans" w:cs="Open Sans"/><w:color w:val="003366"/><w:sz w:val="48"/><w:szCs w:val="48"/>'
    for _ in range(3):
        c.par("", f'<w:pStyle w:val="{e["h1"]}"/><w:jc w:val="center"/><w:rPr>{rcapa}</w:rPr>')
    c.titulo("DOCUMENTAÇÃO TÉCNICA", 1, capa=True)
    c.par(f'<w:r><w:t xml:space="preserve">{escape(documento.equipe)}</w:t></w:r>', f'<w:pStyle w:val="{e["citacao"]}"/>')
    c.titulo(documento.titulo, 1, capa=True)
    if documento.preliminar:
        c.par(c.run("Documento preliminar — baseado apenas em documentos de contexto", italico=True, cor="9B2C2C", sz=20), '<w:jc w:val="center"/>')
    c.quebra_pagina()
    pos_sumario = len(c.xml)
    c.quebra_pagina()
    # ficha
    c.par(c.runs(documento.subtitulo), '<w:spacing w:after="0"/>')
    c.tabela(["Item", "Valor"], [[k, v] for k, v in documento.ficha], [1736, 6838])
    c.par(c.runs(documento.introducao))
    for sec in documento.secoes:
        c.secao(sec, 2, documento.imagens)
    for ax in documento.anexos:
        c.secao(ax, 2, documento.imagens)
    c.xml.insert(pos_sumario, _sumario(e, c.toc))

    doc = arq["word/document.xml"].decode("utf-8")
    i = doc.index("<w:body>") + len("<w:body>")
    arq["word/document.xml"] = (doc[:i] + "".join(c.xml) + doc[i:]).encode("utf-8")
    rels = arq["word/_rels/document.xml.rels"].decode("utf-8")
    novas = ""
    for k, (rid, png) in enumerate(c.imagens, 1):
        arq[f"word/media/docgen_{k}.png"] = png
        novas += f'<Relationship Id="{rid}" Type="{REL_IMG}" Target="media/docgen_{k}.png"/>'
    arq["word/_rels/document.xml.rels"] = rels.replace("</Relationships>", novas + "</Relationships>").encode("utf-8")
    st = arq.get("word/settings.xml", b"").decode("utf-8")
    if st and "w:updateFields" not in st:
        m = re.search(r"<w:(hdrShapeDefaults|footnotePr|endnotePr|compat|docVars|rsids|themeFontLang|clrSchemeMapping|shapeDefaults|decimalSymbol)\b", st)
        pos = m.start() if m else st.index("</w:settings>")
        st = st[:pos] + '<w:updateFields w:val="true"/>' + st[pos:]
        arq["word/settings.xml"] = st.encode("utf-8")
    core = arq.get("docProps/core.xml", b"").decode("utf-8")
    if core:
        agora = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        for tag, val in (("dc:title", documento.titulo), ("dc:creator", "Engenharia de Dados | QA Local"),
                         ("cp:lastModifiedBy", "Engenharia de Dados | QA Local"), ("dcterms:created", agora), ("dcterms:modified", agora)):
            core = re.sub(rf"(<{tag}\b[^>]*>).*?(</{tag}>)", lambda m, v=val: m.group(1) + escape(v) + m.group(2), core, flags=re.S)
        arq["docProps/core.xml"] = core.encode("utf-8")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        ordem = ["[Content_Types].xml"] + [n for n in arq if n != "[Content_Types].xml"]
        for n in ordem:
            z.writestr(n, arq[n])
    return buf.getvalue()
