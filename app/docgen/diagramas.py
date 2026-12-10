"""Diagramas PNG no estilo dos documentos de referência (estrela por fato e fluxo da carga).

Usa Pillow se disponível; sem Pillow, retorna None e o documento segue sem imagens.
Convenção visual dos modelos QA Local: dimensão do projeto em preto com seta sólida;
dimensão externa/corporativa em azul com seta tracejada.
"""
from __future__ import annotations

import io
import math

AZUL = (31, 111, 209)
AZUL_ESC = (11, 47, 87)
PRETO = (25, 25, 25)
CINZA = (90, 90, 90)
FUNDO_FLUXO = (231, 240, 252)


def _pil():
    try:
        from PIL import Image, ImageDraw, ImageFont
        return Image, ImageDraw, ImageFont
    except ImportError:
        return None


def _fonte(ImageFont, tamanho: int, negrito: bool = False):
    nomes = (["arialbd.ttf", "segoeuib.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf"] if negrito
             else ["arial.ttf", "segoeui.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf"])
    for n in nomes:
        try:
            return ImageFont.truetype(n, tamanho)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=tamanho)
    except TypeError:
        return ImageFont.load_default()


def _png(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _centro_texto(d, caixa, linhas, fontes, cores):
    x0, y0, x1, y1 = caixa
    alturas = [d.textbbox((0, 0), t or " ", font=f)[3] + 6 for t, f in zip(linhas, fontes)]
    y = (y0 + y1 - sum(alturas)) / 2
    for t, f, c, h in zip(linhas, fontes, cores, alturas):
        w = d.textlength(t, font=f)
        d.text(((x0 + x1 - w) / 2, y), t, fill=c, font=f)
        y += h


def _seta(d, p0, p1, cor, tracejada: bool, largura=3):
    x0, y0 = p0
    x1, y1 = p1
    comp = math.hypot(x1 - x0, y1 - y0) or 1
    ux, uy = (x1 - x0) / comp, (y1 - y0) / comp
    if tracejada:
        passo, t = 18, 0.0
        while t < comp - 14:
            a = (x0 + ux * t, y0 + uy * t)
            b = (x0 + ux * min(t + 10, comp - 14), y0 + uy * min(t + 10, comp - 14))
            d.line([a, b], fill=cor, width=largura)
            t += passo
    else:
        d.line([p0, (x1 - ux * 12, y1 - uy * 12)], fill=cor, width=largura)
    px, py = -uy, ux
    d.polygon([(x1, y1), (x1 - ux * 18 + px * 8, y1 - uy * 18 + py * 8), (x1 - ux * 18 - px * 8, y1 - uy * 18 - py * 8)], fill=cor)


def _borda(caixa, alvo):
    """Ponto na borda do retângulo `caixa` na direção de `alvo`."""
    x0, y0, x1, y1 = caixa
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    dx, dy = alvo[0] - cx, alvo[1] - cy
    if dx == dy == 0:
        return cx, cy
    tx = (x1 - cx) / abs(dx) if dx else float("inf")
    ty = (y1 - cy) / abs(dy) if dy else float("inf")
    t = min(tx, ty)
    return cx + dx * t, cy + dy * t


def estrela(fato: str, subtitulo: str, dimensoes: list[dict], chaves_naturais: list[str], medidas: list[str]) -> bytes | None:
    pil = _pil()
    if not pil or not dimensoes:
        return None
    Image, ImageDraw, ImageFont = pil
    W, H = 2000, 1150
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    f_tit, f_sub = _fonte(ImageFont, 44, True), _fonte(ImageFont, 28)
    f_b, f_n = _fonte(ImageFont, 30, True), _fonte(ImageFont, 28)
    d.text((40, 30), fato, fill=PRETO, font=f_tit)
    d.text((40, 92), subtitulo[:150], fill=CINZA, font=f_sub)
    cx, cy = W / 2, H / 2 + 50
    chaves = [x["coluna"] for x in dimensoes]
    linhas = [fato, ""] + ([", ".join(chaves_naturais)[:40]] if chaves_naturais else []) + chaves[:10] + ([""] + ["medidas"] if medidas else [])
    hc = min(max(340, 40 * len(linhas) + 60), 620)
    caixa_f = (cx - 250, cy - hc / 2, cx + 250, cy + hc / 2)
    d.rounded_rectangle(caixa_f, radius=22, outline=PRETO, width=4, fill="white")
    _centro_texto(d, caixa_f, linhas, [f_b] + [f_n] * (len(linhas) - 1), [PRETO] * len(linhas))
    n = len(dimensoes)
    rx, ry = 700, 400
    for i, dim in enumerate(dimensoes):
        ang = -math.pi / 2 + 2 * math.pi * i / n
        x, y = cx + rx * math.cos(ang), cy + ry * math.sin(ang)
        caixa = (x - 250, y - 62, x + 250, y + 62)
        externa = dim["tipo"].startswith("externa")
        cor = AZUL if externa else PRETO
        d.rounded_rectangle(caixa, radius=18, outline=cor, width=4, fill="white")
        _centro_texto(d, caixa, [dim["dimensao"][:30], dim["coluna"][:30]], [f_b, f_n], [cor, cor])
        _seta(d, _borda(caixa_f, (x, y)), _borda(caixa, (cx, cy)), cor, tracejada=externa)
    if any(x["tipo"].startswith("externa") for x in dimensoes):
        d.text((W - 640, H - 46), "azul tracejado = dimensão fora do projeto", fill=AZUL, font=_fonte(ImageFont, 24))
    return _png(img)


def fluxo(etapas: list[tuple[str, str]]) -> bytes | None:
    pil = _pil()
    if not pil or not etapas:
        return None
    Image, ImageDraw, ImageFont = pil
    n = len(etapas)
    W, H = 2400, 560
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    f_b, f_n = _fonte(ImageFont, 32, True), _fonte(ImageFont, 22)
    margem, gap = 40, 70
    larg = (W - 2 * margem - gap * (n - 1)) / n
    for i, (etapa, conteudo) in enumerate(etapas):
        x0 = margem + i * (larg + gap)
        caixa = (x0, 90, x0 + larg, H - 60)
        d.rounded_rectangle(caixa, radius=20, outline=AZUL_ESC, width=4, fill=FUNDO_FLUXO)
        d.text((x0 + 24, 110), etapa, fill=AZUL_ESC, font=f_b)
        palavras = [p.strip() for p in conteudo.replace(";", ",").split(",") if p.strip()]
        y = 170
        for p_ in palavras[:9]:
            texto = p_
            while d.textlength(texto, font=f_n) > larg - 40 and len(texto) > 4:
                texto = texto[:-2]
            if texto != p_:
                texto = texto[:-1] + "…"
            d.text((x0 + 24, y), texto, fill=PRETO, font=f_n)
            y += 34
        if len(palavras) > 9:
            d.text((x0 + 24, y), f"+ {len(palavras) - 9}", fill=CINZA, font=f_n)
        if i < n - 1:
            _seta(d, (x0 + larg + 8, H / 2 + 15), (x0 + larg + gap - 8, H / 2 + 15), AZUL_ESC, False, 5)
    d.text((margem, 30), "Fluxo da carga", fill=PRETO, font=_fonte(ImageFont, 36, True))
    return _png(img)
