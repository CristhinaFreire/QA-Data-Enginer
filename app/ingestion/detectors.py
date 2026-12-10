"""Identificação do tipo de artefato por extensão + inspeção de conteúdo."""
from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass

from ..analysis.odi_parser import parece_odi

EXT_SQL = {".sql", ".ddl", ".pls", ".pks", ".pkb", ".prc", ".fnc", ".trg", ".vw", ".tab", ".plsql"}
EXT_MAP = {
    ".xml": "xml", ".md": "markdown", ".markdown": "markdown", ".txt": "texto", ".log": "texto",
    ".pdf": "pdf", ".docx": "docx", ".xlsx": "xlsx", ".xlsm": "xlsx", ".csv": "csv",
    ".json": "json", ".yaml": "yaml", ".yml": "yaml", ".zip": "zip",
}
TIPOS = ["odi_xml", "sql", "xml", "markdown", "texto", "pdf", "docx", "xlsx", "csv", "json", "yaml", "zip", "desconhecido"]
FAMILIA = {
    "odi_xml": "odi", "sql": "oracle", "xml": "documento", "markdown": "documento", "texto": "documento",
    "pdf": "documento", "docx": "documento", "xlsx": "documento", "csv": "dados", "json": "documento",
    "yaml": "documento", "zip": "pacote", "desconhecido": "desconhecido",
}
_SQL_SINAIS = re.compile(
    r"\b(CREATE\s+(OR\s+REPLACE\s+)?(TABLE|VIEW|INDEX|PROCEDURE|PACKAGE|FUNCTION|TRIGGER|SEQUENCE)|"
    r"INSERT\s+INTO|MERGE\s+INTO|SELECT\s+.+?\s+FROM|ALTER\s+TABLE)\b",
    re.IGNORECASE | re.DOTALL)


@dataclass
class Deteccao:
    tipo: str
    confianca: str  # alta | media | baixa
    motivo: str


def decodificar(conteudo: bytes) -> tuple[str, str]:
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return conteudo.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return conteudo.decode("utf-8", errors="replace"), "utf-8 (com substituições)"


def detectar(nome: str, conteudo: bytes) -> Deteccao:
    ext = ("." + nome.rsplit(".", 1)[-1].lower()) if "." in nome else ""
    cabeca = conteudo[:8]
    if cabeca.startswith(b"%PDF"):
        return Deteccao("pdf", "alta", "assinatura %PDF")
    if cabeca.startswith(b"PK\x03\x04"):
        if ext in (".docx", ".xlsx", ".xlsm"):
            return Deteccao(EXT_MAP[ext], "alta", f"pacote OOXML ({ext})")
        try:
            with zipfile.ZipFile(io.BytesIO(conteudo)) as z:
                nomes = z.namelist()
            if "[Content_Types].xml" in nomes and any(n.startswith("word/") for n in nomes):
                return Deteccao("docx", "media", "pacote OOXML com pasta word/")
            if "[Content_Types].xml" in nomes and any(n.startswith("xl/") for n in nomes):
                return Deteccao("xlsx", "media", "pacote OOXML com pasta xl/")
        except zipfile.BadZipFile:
            return Deteccao("desconhecido", "baixa", "assinatura ZIP inválida")
        return Deteccao("zip", "alta", "assinatura ZIP")
    if ext in (".pdf", ".docx", ".xlsx", ".xlsm", ".zip"):
        return Deteccao("desconhecido", "baixa", f"extensão {ext} sem assinatura binária correspondente")
    texto, _ = decodificar(conteudo[:200_000])
    inicio = texto.lstrip()[:200]
    if ext == ".xml" or inicio.startswith("<?xml") or inicio.startswith("<SunopsisExport"):
        if parece_odi(texto):
            return Deteccao("odi_xml", "alta", "marcadores SunopsisExport/com.sunopsis")
        return Deteccao("xml", "media" if ext == ".xml" else "baixa", "XML genérico")
    if ext in EXT_SQL:
        return Deteccao("sql", "alta", f"extensão {ext}")
    if ext in (".json", ".yaml", ".yml", ".csv", ".md", ".markdown"):
        return Deteccao(EXT_MAP[ext], "alta", f"extensão {ext}")
    if ext in (".txt", ".log", "") and _SQL_SINAIS.search(texto[:50_000]):
        return Deteccao("sql", "media", "texto com comandos SQL reconhecíveis")
    if ext in EXT_MAP:
        return Deteccao(EXT_MAP[ext], "alta", f"extensão {ext}")
    if inicio.startswith("{") or inicio.startswith("["):
        return Deteccao("json", "baixa", "conteúdo inicia como JSON")
    if _SQL_SINAIS.search(texto[:50_000]):
        return Deteccao("sql", "baixa", "conteúdo com comandos SQL")
    if all(ch.isprintable() or ch in "\r\n\t" for ch in texto[:2000]):
        return Deteccao("texto", "baixa", "conteúdo textual")
    return Deteccao("desconhecido", "baixa", "formato não identificado")


def subtipo_sql(meta: dict) -> str:
    objs = meta.get("objetos", [])
    tipos = {o["tipo"] for o in objs}
    tem_ddl = bool(tipos & {"TABLE", "VIEW", "INDEX", "SEQUENCE", "MATERIALIZED VIEW", "SYNONYM"}) or meta.get("constraints_alter")
    tem_plsql = bool(tipos & {"PROCEDURE", "FUNCTION", "PACKAGE", "PACKAGE BODY", "TRIGGER", "ANONYMOUS BLOCK"})
    tem_dml = bool(meta.get("operacoes"))
    tem_sel = bool(meta.get("consultas"))
    partes = [n for n, v in (("ddl", tem_ddl), ("plsql", tem_plsql), ("dml", tem_dml), ("consulta", tem_sel)) if v]
    return "misto" if len(partes) > 1 else (partes[0] if partes else "indefinido")
