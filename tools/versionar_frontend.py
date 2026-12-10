"""Acrescenta ?v=<hash> aos links do frontend para o navegador não usar cópias antigas após uma atualização.

O hash é calculado sobre o conteúdo de web/ (ignorando os próprios parâmetros ?v=), então só muda quando algum
arquivo muda. Atualiza: web/index.html (CSS e app.js) e todos os imports relativos dos módulos em web/js.
Todos os módulos recebem o MESMO valor: cada URL distinta seria carregada como outro módulo.

Uso (na raiz do projeto):  python tools/versionar_frontend.py
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
RE_V = re.compile(r"\?v=[0-9a-f]+")
RE_IMPORT = re.compile(r"""((?:from|import)\s*['"])(\.{1,2}/[^'"?]+\.js)(?:\?v=[0-9a-f]+)?(['"])""")
RE_INDEX = re.compile(r"""((?:href|src)=")(/?static/(?:css/app\.css|js/app\.js))(?:\?v=[0-9a-f]+)?(")""")


def calcular_versao() -> str:
    h = hashlib.sha256()
    for f in sorted(WEB.rglob("*")):
        if f.is_file() and f.suffix in {".js", ".css", ".html", ".svg", ".png"}:
            dados = f.read_bytes()
            if f.suffix in {".js", ".html"}:
                dados = RE_V.sub("", dados.decode("utf-8")).encode("utf-8")
            h.update(f.relative_to(WEB).as_posix().encode() + b"\0" + dados)
    return h.hexdigest()[:10]


def aplicar(versao: str) -> int:
    alterados = 0
    for f in sorted((WEB / "js").rglob("*.js")):
        txt = f.read_text(encoding="utf-8")
        novo = RE_IMPORT.sub(lambda m: f"{m.group(1)}{m.group(2)}?v={versao}{m.group(3)}", txt)
        if novo != txt:
            f.write_text(novo, encoding="utf-8")
            alterados += 1
    idx = WEB / "index.html"
    txt = idx.read_text(encoding="utf-8")
    novo = RE_INDEX.sub(lambda m: f"{m.group(1)}{m.group(2)}?v={versao}{m.group(3)}", txt)
    if novo != txt:
        idx.write_text(novo, encoding="utf-8")
        alterados += 1
    return alterados


if __name__ == "__main__":
    v = calcular_versao()
    n = aplicar(v)
    print(f"Versão do frontend: {v} ({n} arquivo(s) atualizado(s))")
