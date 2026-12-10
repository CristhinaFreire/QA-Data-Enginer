"""Catálogo consolidado do projeto: une objetos e metadados de todos os artefatos.

É a base comum para QA, documentação e descoberta. As chaves usam o nome do objeto
sem esquema (em maiúsculas), pois esquemas variam entre ambientes.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from ..models import Artefato, ObjetoTecnico

TIPOS_PROGRAMA = {"PROCEDURE", "FUNCTION", "PACKAGE", "PACKAGE BODY", "TRIGGER", "ANONYMOUS BLOCK", "TYPE", "TYPE BODY"}


def chave(nome: str) -> str:
    return (nome or "").split(".")[-1].upper()


@dataclass
class Catalogo:
    tabelas: dict[str, dict] = field(default_factory=dict)
    views: dict[str, dict] = field(default_factory=dict)
    indices: dict[str, dict] = field(default_factory=dict)
    sequencias: dict[str, dict] = field(default_factory=dict)
    sinonimos: dict[str, dict] = field(default_factory=dict)
    programas: dict[str, dict] = field(default_factory=dict)
    odi: dict[str, dict[str, dict]] = field(default_factory=lambda: defaultdict(dict))
    operacoes: list[dict] = field(default_factory=list)
    referencias: list[dict] = field(default_factory=list)
    consultas: list[dict] = field(default_factory=list)
    duplicados: list[dict] = field(default_factory=list)
    artefatos: dict[int, Artefato] = field(default_factory=dict)

    def existe(self, nome: str) -> bool:
        k = chave(nome)
        return k in self.tabelas or k in self.views or k in self.sinonimos or k in self.sequencias

    def existe_em_odi(self, nome: str) -> bool:
        return chave(nome) in self.odi.get("ODI_DATASTORE", {})

    def colunas(self, nome: str) -> dict[str, dict] | None:
        t = self.tabelas.get(chave(nome))
        return t["colunas"] if t else None

    def local(self, item: dict) -> str:
        art = self.artefatos.get(item.get("artefato_id"))
        nome = art.nome_original if art else "?"
        return f"{nome}:{item['linha']}" if item.get("linha") else nome

    def todos_oracle(self) -> list[dict]:
        out = []
        for col in (self.tabelas, self.views, self.indices, self.sequencias, self.sinonimos, self.programas):
            out.extend(col.values())
        return out

    def todos_odi(self) -> list[dict]:
        return [o for grupo in self.odi.values() for o in grupo.values()]


def _registrar(destino: dict, item: dict, cat: Catalogo) -> None:
    k = chave(item["nome"])
    if k in destino:
        anterior = destino[k]
        if anterior.get("assinatura") != item.get("assinatura"):
            cat.duplicados.append({"nome": item["nome"], "tipo": item["tipo"],
                                   "locais": [cat.local(anterior), cat.local(item)], "divergente": True})
        else:
            cat.duplicados.append({"nome": item["nome"], "tipo": item["tipo"],
                                   "locais": [cat.local(anterior), cat.local(item)], "divergente": False})
        return
    destino[k] = item


def construir(artefatos: list[Artefato], objetos: list[ObjetoTecnico]) -> Catalogo:
    cat = Catalogo(artefatos={a.id: a for a in artefatos})
    for o in objetos:
        base = {"id": o.id, "tipo": o.tipo, "nome": o.nome, "esquema": o.esquema, "artefato_id": o.artefato_id,
                "linha": o.linha, "detalhes": o.detalhes or {}, "plataforma": o.plataforma}
        det = base["detalhes"]
        if o.plataforma == "odi":
            cat.odi[o.tipo].setdefault(chave(o.nome), base)
            continue
        if o.tipo == "TABLE":
            cols = {c["nome"]: dict(c) for c in det.get("colunas", [])}
            item = {**base, "colunas": cols, "constraints": [dict(c) for c in det.get("constraints", [])],
                    "comentario": None, "assinatura": tuple(sorted((c["nome"], c["tipo"]) for c in cols.values()))}
            _registrar(cat.tabelas, item, cat)
        elif o.tipo in ("VIEW", "MATERIALIZED VIEW"):
            _registrar(cat.views, {**base, "assinatura": tuple(det.get("le_de", []))}, cat)
        elif o.tipo == "INDEX":
            _registrar(cat.indices, {**base, "assinatura": (det.get("tabela"), tuple(det.get("colunas", [])))}, cat)
        elif o.tipo == "SEQUENCE":
            _registrar(cat.sequencias, {**base, "assinatura": None}, cat)
        elif o.tipo == "SYNONYM":
            _registrar(cat.sinonimos, {**base, "assinatura": det.get("alvo")}, cat)
        elif o.tipo in TIPOS_PROGRAMA:
            nome_k = o.nome + (" (BODY)" if o.tipo == "PACKAGE BODY" else "")
            item = {**base, "assinatura": det.get("linhas")}
            k = chave(nome_k)
            if k in cat.programas:
                cat.duplicados.append({"nome": o.nome, "tipo": o.tipo, "locais": [cat.local(cat.programas[k]), cat.local(item)],
                                       "divergente": cat.programas[k].get("assinatura") != item["assinatura"]})
            else:
                cat.programas[k] = item
            for op in det.get("operacoes", []):
                cat.operacoes.append({**op, "artefato_id": o.artefato_id, "origem": o.nome, "origem_tipo": o.tipo,
                                      "le_de": det.get("le_de", [])})
    # metadados de scripts: constraints via ALTER, comentários, DML solto, consultas
    for a in artefatos:
        meta = a.metadados or {}
        if a.tipo_detectado != "sql":
            continue
        for c in meta.get("constraints_alter", []):
            t = cat.tabelas.get(chave(c.get("tabela", "")))
            if t is not None:
                t["constraints"].append({**c, "artefato_id": a.id})
        for cm in meta.get("comentarios", []):
            t = cat.tabelas.get(chave(cm.get("tabela", ""))) or cat.views.get(chave(cm.get("tabela", "")))
            if t is None:
                continue
            if cm["nivel"] == "COLUMN" and "colunas" in t and cm.get("coluna") in t["colunas"]:
                t["colunas"][cm["coluna"]]["comentario"] = cm["texto"]
            elif cm["nivel"] != "COLUMN":
                t["comentario"] = cm["texto"]
        for op in meta.get("operacoes", []):
            cat.operacoes.append({**op, "artefato_id": a.id, "origem": f"script {a.nome_original}", "origem_tipo": "SCRIPT"})
        for ref in meta.get("referencias", []):
            cat.referencias.append({**ref, "artefato_id": a.id})
        for q in meta.get("consultas", []):
            cat.consultas.append({**q, "artefato_id": a.id})
    return cat


def linhagem(cat: Catalogo) -> list[dict]:
    """Arestas origem → destino derivadas de views, DML e mappings ODI."""
    arestas = []
    for v in cat.views.values():
        for t in v["detalhes"].get("le_de", []):
            arestas.append({"origem": chave(t), "destino": chave(v["nome"]), "via": f"VIEW {v['nome']}"})
    for op in cat.operacoes:
        if op["operacao"] in ("INSERT", "MERGE", "UPDATE"):
            for t in op.get("le_de", []):
                if chave(t) != chave(op["tabela"]):
                    arestas.append({"origem": chave(t), "destino": chave(op["tabela"]), "via": f"{op['operacao']} em {op['origem']}"})
    for m in cat.odi.get("ODI_MAPPING", {}).values():
        alvo = m["detalhes"].get("alvo")
        for f in m["detalhes"].get("fontes", []):
            if alvo:
                arestas.append({"origem": chave(f), "destino": chave(alvo), "via": f"Mapping ODI {m['nome']}"})
    vistos, unicas = set(), []
    for a in arestas:
        k = (a["origem"], a["destino"], a["via"])
        if k not in vistos:
            vistos.add(k)
            unicas.append(a)
    return unicas
