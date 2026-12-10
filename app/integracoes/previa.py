"""Prévia de documentos ANTES da importação (v0.8.0, decisão 6 de 18/11/2026).

* Extração de texto em MEMÓRIA: nada é gravado em disco, no armazenamento ou no banco antes da confirmação.
* Word (.docx) e PDF são lidos num processo separado (``previa_extrator.py``, ``python -I``) com tempo máximo,
  limite de memória/CPU e encerramento forçado; texto puro (md, sql, csv, xml…) é decodificado aqui.
* Limites: tamanho do arquivo (``PREVIA_MAX_MB``), tamanho descompactado do .docx (``PREVIA_MAX_DESCOMPACTADO_MB``),
  páginas de PDF (``PREVIA_MAX_PAGINAS``), caracteres devolvidos (``PREVIA_MAX_CARACTERES``) e tempo (``PREVIA_TIMEOUT_S``).
* Conteúdo ativo nunca é executado: formatos com macro (.docm, .xlsm…) são recusados; .docx com ``vbaProject.bin``,
  controles ActiveX ou objetos OLE é recusado; PDF com JavaScript/ações automáticas é lido só como texto e sinalizado.
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from .contratos import IntegracaoErro, extensao

TEXTO = {".md", ".txt", ".sql", ".csv", ".json", ".yaml", ".yml", ".xml", ".pls", ".pks", ".pkb", ".prc", ".fnc", ".trg",
         ".vw", ".ddl"}
DOCUMENTOS = {".docx", ".pdf"}
MACRO = {".docm", ".dotm", ".xlsm", ".xltm", ".xlam", ".xlsb", ".pptm", ".potm", ".ppsm", ".ppam", ".sldm"}
ATIVOS_DOCX = ("vbaproject.bin", "vbadata.xml", "/activex/", "/embeddings/oleobject")
ATIVOS_PDF = (b"/JavaScript", b"/JS", b"/Launch", b"/OpenAction", b"/AA", b"/EmbeddedFile", b"/RichMedia")
EXTRATOR = Path(__file__).with_name("previa_extrator.py")


def _int(nome: str, padrao: int, minimo: int, maximo: int) -> int:
    try:
        return max(minimo, min(int(os.getenv(nome, str(padrao))), maximo))
    except ValueError:
        return padrao


def limites() -> dict:
    return {"max_bytes": _int("PREVIA_MAX_MB", 10, 1, 50) * 1048576,
            "max_descompactado": _int("PREVIA_MAX_DESCOMPACTADO_MB", 50, 1, 200) * 1048576,
            "max_caracteres": _int("PREVIA_MAX_CARACTERES", 20000, 1000, 200000),
            "max_paginas": _int("PREVIA_MAX_PAGINAS", 30, 1, 500),
            "timeout_s": _int("PREVIA_TIMEOUT_S", 10, 1, 60)}


def _tam(n: int) -> str:
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{n / 1024:.1f} KB" if n >= 1024 else f"{n} B"


def verificar_formato(nome: str, tamanho: int | None, lim: dict | None = None) -> str:
    """Valida ANTES do download. Devolve a classe ('texto' | 'docx' | 'pdf') ou levanta ``IntegracaoErro``."""
    lim = lim or limites()
    ext = extensao(nome)
    if ext in MACRO:
        raise IntegracaoErro(f"“{nome}”: formato com macros ({ext}). A prévia é bloqueada e nenhum conteúdo ativo é "
                             "executado.", "bloqueado")
    if ext not in TEXTO | DOCUMENTOS:
        raise IntegracaoErro(f"Prévia indisponível para {ext or 'arquivo sem extensão'}: apenas Word (.docx), PDF e formatos "
                             "de texto (md, sql, csv, xml…).", "entrada", 415)
    if tamanho is not None and tamanho > lim["max_bytes"]:
        raise IntegracaoErro(f"“{nome}” ({_tam(tamanho)}) excede o limite da prévia ({_tam(lim['max_bytes'])}).", "acima_do_limite")
    return "texto" if ext in TEXTO else ext[1:]


def _inspecionar_docx(dados: bytes, lim: dict) -> None:
    try:
        z = zipfile.ZipFile(io.BytesIO(dados))
    except zipfile.BadZipFile as e:
        raise IntegracaoErro("O arquivo .docx está corrompido ou não é um documento Word.", "entrada") from e
    with z:
        infos = z.infolist()
        if len(infos) > 5000 or sum(i.file_size for i in infos) > lim["max_descompactado"]:
            raise IntegracaoErro("O .docx excede o limite de conteúdo descompactado da prévia.", "acima_do_limite")
        nomes = [i.filename.lower() for i in infos]
        if any(a in n for n in nomes for a in ATIVOS_DOCX):
            raise IntegracaoErro("O documento contém conteúdo ativo (macro VBA, ActiveX ou objeto incorporado). A prévia é "
                                 "bloqueada e nada é executado.", "bloqueado")
        if "word/document.xml" not in nomes:
            raise IntegracaoErro("O arquivo não é um documento Word (.docx) válido.", "entrada")


def _extrair_isolado(formato: str, dados: bytes, lim: dict) -> dict:
    # -X utf8: a saída do extrator é lida como UTF-8 logo abaixo; no Windows, sem isso, ela sairia na página de código local
    cmd = [sys.executable, "-I", "-X", "utf8", str(EXTRATOR), formato, str(lim["max_caracteres"]), str(lim["max_paginas"]), str(lim["timeout_s"])]
    extra = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}
    with tempfile.TemporaryDirectory(prefix="previa_") as vazio:        # diretório de trabalho vazio, descartado em seguida
        try:
            r = subprocess.run(cmd, input=dados, capture_output=True, timeout=lim["timeout_s"], cwd=vazio, check=False, **extra)
        except subprocess.TimeoutExpired as e:
            raise IntegracaoErro(f"A extração excedeu {lim['timeout_s']} s e foi interrompida.", "limite", 408) from e
    try:
        out = json.loads(r.stdout.decode("utf-8") or "{}")
    except ValueError:
        out = {}
    if not out.get("ok"):
        raise IntegracaoErro("Não foi possível extrair o texto do documento"
                             + (f" ({out['erro']})" if out.get("erro") else f" (código {r.returncode})") + ".", "entrada")
    return out


def gerar(nome: str, dados: bytes, lim: dict | None = None) -> dict:
    """Texto da prévia (truncado), sem gravar nada. ``dados`` fica só em memória durante a chamada."""
    lim = lim or limites()
    formato = verificar_formato(nome, len(dados), lim)
    t0 = time.perf_counter()
    avisos: list[str] = []
    if formato == "texto":
        from ..ingestion.detectors import decodificar
        texto, enc = decodificar(dados)
        det = {"detalhe": f"{len(texto.splitlines())} linha(s); codificação {enc}"}
    elif formato == "docx":
        _inspecionar_docx(dados, lim)
        det = _extrair_isolado("docx", dados, lim)
        texto = det.get("texto", "")
    else:
        if not dados.startswith(b"%PDF"):
            raise IntegracaoErro("O arquivo não é um PDF válido.", "entrada")
        if any(a in dados for a in ATIVOS_PDF):
            avisos.append("O PDF declara JavaScript, ações automáticas ou arquivos incorporados: nada disso é executado; a "
                          "prévia mostra só o texto.")
        det = _extrair_isolado("pdf", dados, lim)
        texto = det.get("texto", "")
    truncado = len(texto) > lim["max_caracteres"]
    return {"nome": nome, "formato": formato, "texto": texto[: lim["max_caracteres"]], "truncado": truncado,
            "caracteres": min(len(texto), lim["max_caracteres"]), "detalhe": det.get("detalhe", ""), "paginas": det.get("paginas"),
            "avisos": avisos + (["Texto truncado no limite da prévia."] if truncado else []),
            "tempo_ms": int((time.perf_counter() - t0) * 1000), "bytes": len(dados), "persistido": False,
            "limites": {"arquivo_mb": lim["max_bytes"] // 1048576, "caracteres": lim["max_caracteres"],
                        "paginas_pdf": lim["max_paginas"], "tempo_s": lim["timeout_s"]}}
