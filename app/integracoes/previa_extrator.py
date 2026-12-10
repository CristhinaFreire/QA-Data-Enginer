"""Processo ISOLADO de extração de texto para a prévia (v0.8.0, decisão 6 de 18/11/2026).

Executado como ``python -I previa_extrator.py <formato> <max_caracteres> <max_paginas>`` com os bytes no stdin; escreve
JSON no stdout. Não importa a aplicação, não acessa rede nem disco além das bibliotecas, e roda com limites de
memória e CPU (quando o sistema operacional permite). Só lê texto: macros, scripts, campos e objetos incorporados
nunca são executados (python-docx e pypdf apenas interpretam a estrutura do arquivo).
"""
import io
import json
import sys


def _limitar_recursos(cpu_s: int, memoria_mb: int) -> None:
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s + 1))
        resource.setrlimit(resource.RLIMIT_AS, (memoria_mb * 1048576, memoria_mb * 1048576))
    except Exception:  # Windows: o tempo é limitado pelo processo pai (timeout + encerramento)
        pass


def _docx(dados: bytes, max_c: int) -> dict:
    import docx
    d = docx.Document(io.BytesIO(dados))
    partes, total = [], 0
    for p in d.paragraphs:
        if p.text.strip():
            partes.append(p.text)
            total += len(p.text)
            if total > max_c:
                break
    if total <= max_c:
        for t in d.tables:
            for row in t.rows:
                partes.append(" | ".join(c.text.strip() for c in row.cells))
    return {"texto": "\n".join(partes), "detalhe": f"{len(d.paragraphs)} parágrafo(s), {len(d.tables)} tabela(s)"}


def _pdf(dados: bytes, max_c: int, max_p: int) -> dict:
    from pypdf import PdfReader
    r = PdfReader(io.BytesIO(dados))
    n = len(r.pages)
    partes, total = [], 0
    for pg in r.pages[:max_p]:
        t = pg.extract_text() or ""
        partes.append(t)
        total += len(t)
        if total > max_c:
            break
    texto = "\n\n".join(partes)
    det = f"{n} página(s)" + (f"; lidas as primeiras {max_p}" if n > max_p else "")
    if not texto.strip():
        det += " — sem texto extraível (possível PDF digitalizado)"
    return {"texto": texto, "detalhe": det, "paginas": n}


def main() -> None:
    formato, max_c, max_p = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    _limitar_recursos(int(sys.argv[4]) if len(sys.argv) > 4 else 10, 768)
    dados = sys.stdin.buffer.read()
    try:
        r = _docx(dados, max_c) if formato == "docx" else _pdf(dados, max_c, max_p) if formato == "pdf" else None
        if r is None:
            raise ValueError("formato não suportado pelo extrator isolado")
        r["ok"] = True
    except Exception as e:
        r = {"ok": False, "erro": f"{type(e).__name__}: {str(e)[:200]}"}
    sys.stdout.write(json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main()
