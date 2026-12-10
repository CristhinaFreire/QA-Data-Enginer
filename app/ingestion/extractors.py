"""Extratores por formato. Cada um devolve ExtracaoResultado normalizado.

Bibliotecas opcionais (pypdf, python-docx, openpyxl) são importadas sob demanda:
se ausentes, o artefato é preservado e marcado como "nao_suportado" sem quebrar o fluxo.
"""
from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass, field

import yaml

from ..analysis import odi_parser, sql_parser
from .detectors import decodificar, subtipo_sql


@dataclass
class ExtracaoResultado:
    status: str = "ok"  # ok | parcial | erro | nao_suportado
    mensagem: str = ""
    texto: str = ""
    metadados: dict = field(default_factory=dict)
    objetos: list[dict] = field(default_factory=list)  # objetos técnicos normalizados


def _sql(conteudo: bytes) -> ExtracaoResultado:
    texto, enc = decodificar(conteudo)
    r = sql_parser.analisar_script(texto)
    meta = r.to_dict()
    meta["codificacao"] = enc
    meta["subtipo"] = subtipo_sql(meta)
    objetos = [{**o, "plataforma": "oracle"} for o in meta.pop("objetos")]
    meta["objetos"] = [{"tipo": o["tipo"], "nome": o["nome"]} for o in objetos]
    status = "parcial" if r.nao_reconhecidos or r.problemas_lexicos else "ok"
    n_ops = len(r.operacoes) + sum(len(o["detalhes"].get("operacoes", [])) for o in objetos)
    msg = f"{r.total_comandos} comando(s); {len(objetos)} objeto(s); {n_ops} operação(ões) DML"
    if r.nao_reconhecidos:
        msg += f"; {len(r.nao_reconhecidos)} comando(s) não reconhecido(s)"
    return ExtracaoResultado(status, msg, texto, meta, objetos)


def _odi(conteudo: bytes) -> ExtracaoResultado:
    texto, enc = decodificar(conteudo)
    try:
        r = odi_parser.analisar_export(texto)
    except odi_parser.OdiFormatoInvalido as e:
        return ExtracaoResultado("erro", str(e), texto[:2000], {"codificacao": enc})
    meta = r.to_dict()
    objetos = [{**o, "plataforma": "odi", "esquema": "", "linha": None} for o in meta.pop("objetos")]
    meta["objetos"] = [{"tipo": o["tipo"], "nome": o["nome"]} for o in objetos]
    meta["codificacao"] = enc
    status = "parcial" if r.classes_desconhecidas else "ok"
    msg = f"{r.total_objetos_xml} elemento(s) XML; {len(objetos)} objeto(s) ODI reconhecido(s)"
    return ExtracaoResultado(status, msg, "", meta, objetos)


def _texto(conteudo: bytes) -> ExtracaoResultado:
    texto, enc = decodificar(conteudo)
    return ExtracaoResultado("ok", f"{len(texto.splitlines())} linha(s)", texto, {"codificacao": enc})


def _pdf(conteudo: bytes) -> ExtracaoResultado:
    try:
        from pypdf import PdfReader
    except ImportError:
        return ExtracaoResultado("nao_suportado", "Biblioteca pypdf não instalada")
    leitor = PdfReader(io.BytesIO(conteudo))
    paginas = [(p.extract_text() or "") for p in leitor.pages]
    texto = "\n\n".join(paginas)
    st = "ok" if texto.strip() else "parcial"
    msg = f"{len(paginas)} página(s)" + ("" if texto.strip() else " — sem texto extraível (possível PDF digitalizado)")
    return ExtracaoResultado(st, msg, texto, {"paginas": len(paginas)})


def _docx(conteudo: bytes) -> ExtracaoResultado:
    try:
        import docx  # python-docx
    except ImportError:
        return ExtracaoResultado("nao_suportado", "Biblioteca python-docx não instalada")
    d = docx.Document(io.BytesIO(conteudo))
    partes = []
    for p in d.paragraphs:
        if p.text.strip():
            estilo = (p.style.name or "").lower() if p.style is not None else ""
            prefixo = "#" * int(estilo[-1]) + " " if estilo.startswith("heading") and estilo[-1:].isdigit() else ""
            partes.append(prefixo + p.text)
    for t in d.tables:
        for row in t.rows:
            partes.append(" | ".join(c.text.strip() for c in row.cells))
    return ExtracaoResultado("ok", f"{len(d.paragraphs)} parágrafo(s), {len(d.tables)} tabela(s)",
                             "\n".join(partes), {"paragrafos": len(d.paragraphs), "tabelas": len(d.tables)})


def _xlsx(conteudo: bytes, max_linhas: int = 2000) -> ExtracaoResultado:
    try:
        from openpyxl import load_workbook
    except ImportError:
        return ExtracaoResultado("nao_suportado", "Biblioteca openpyxl não instalada")
    wb = load_workbook(io.BytesIO(conteudo), read_only=True, data_only=True)
    partes, abas = [], []
    for ws in wb.worksheets:
        linhas = 0
        partes.append(f"## Aba: {ws.title}")
        cab = None
        for row in ws.iter_rows(values_only=True):
            if linhas >= max_linhas:
                partes.append("... (truncado)")
                break
            vals = ["" if v is None else str(v) for v in row]
            if not any(vals):
                continue
            if cab is None:
                cab = vals
            partes.append("\t".join(vals))
            linhas += 1
        abas.append({"nome": ws.title, "linhas_lidas": linhas, "cabecalho": [c for c in (cab or []) if c]})
    wb.close()
    return ExtracaoResultado("ok", f"{len(abas)} aba(s)", "\n".join(partes), {"abas": abas})


def _csv(conteudo: bytes) -> ExtracaoResultado:
    texto, enc = decodificar(conteudo)
    amostra = texto[:5000]
    try:
        dialeto = csv.Sniffer().sniff(amostra, delimiters=";,\t|")
        delim = dialeto.delimiter
    except csv.Error:
        delim = ";" if amostra.count(";") > amostra.count(",") else ","
    linhas = list(csv.reader(io.StringIO(texto), delimiter=delim))
    cab = linhas[0] if linhas else []
    dados = linhas[1:]
    dup = len(dados) - len({tuple(r) for r in dados})
    meta = {"codificacao": enc, "delimitador": delim, "cabecalho": cab, "linhas": len(dados),
            "linhas_duplicadas": dup, "colunas": len(cab)}
    return ExtracaoResultado("ok", f"{len(dados)} linha(s), {len(cab)} coluna(s)", texto, meta)


def _json(conteudo: bytes) -> ExtracaoResultado:
    texto, enc = decodificar(conteudo)
    try:
        dado = json.loads(texto)
    except json.JSONDecodeError as e:
        return ExtracaoResultado("erro", f"JSON inválido: {e}", texto, {"codificacao": enc})
    return ExtracaoResultado("ok", "JSON válido", texto, {"codificacao": enc, **_estrutura(dado)})


def _yaml(conteudo: bytes) -> ExtracaoResultado:
    texto, enc = decodificar(conteudo)
    try:
        dado = yaml.safe_load(texto)
    except yaml.YAMLError as e:
        return ExtracaoResultado("erro", f"YAML inválido: {e}", texto, {"codificacao": enc})
    return ExtracaoResultado("ok", "YAML válido", texto, {"codificacao": enc, **_estrutura(dado)})


def _estrutura(dado) -> dict:
    meta: dict = {"raiz": type(dado).__name__}
    if isinstance(dado, dict):
        meta["chaves"] = list(dado.keys())[:50]
        if isinstance(dado.get("regras"), list):
            meta["possivel_catalogo_regras"] = True
            meta["qtd_regras"] = len(dado["regras"])
    elif isinstance(dado, list):
        meta["itens"] = len(dado)
    return meta


def _xml(conteudo: bytes) -> ExtracaoResultado:
    texto, enc = decodificar(conteudo)
    return ExtracaoResultado("ok", "XML preservado (não identificado como export ODI)", texto, {"codificacao": enc})


EXTRATORES = {
    "sql": _sql, "odi_xml": _odi, "markdown": _texto, "texto": _texto, "pdf": _pdf, "docx": _docx,
    "xlsx": _xlsx, "csv": _csv, "json": _json, "yaml": _yaml, "xml": _xml,
}


def extrair(tipo: str, conteudo: bytes) -> ExtracaoResultado:
    fn = EXTRATORES.get(tipo)
    if fn is None:
        return ExtracaoResultado("nao_suportado", f"Sem extrator para o tipo '{tipo}'. Arquivo original preservado.")
    try:
        return fn(conteudo)
    except Exception as e:  # extrator nunca derruba a ingestão
        return ExtracaoResultado("erro", f"Falha na extração: {type(e).__name__}: {e}")
