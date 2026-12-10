"""Confronto entre os objetos documentados no projeto e as estruturas reais do Oracle (metadados).

Classificações (nenhuma é não conformidade do QA; todas pedem validação humana quando não "verificado"):
  * ``verificado``      — o objeto existe e o que foi documentado confere;
  * ``divergencia``     — FATO obtido do dicionário contradiz o documentado (objeto/coluna inexistente,
                          tipo divergente, dependência não documentada, view com referências diferentes);
  * ``hipotese``        — possível divergência de nomenclatura (nome semelhante encontrado); não validada;
  * ``nao_verificado``  — não foi possível verificar (esquema fora do permitido, ambíguo, ambiente indisponível);
  * ``informativo``     — dado real relevante não documentado (ex.: coluna extra, objeto inválido).
Cada resultado traz ambiente, esquema, objeto, evidência (consulta e valores) e o momento da consulta.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import get_close_matches

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...models import Artefato, ObjetoTecnico
from ..contratos import IntegracaoErro
from .metadados import FonteOracle, agora_iso
from .seguranca import IDENTIFICADOR

TIPO_DOC = re.compile(r"^\s*([A-Z0-9 _]+?)\s*(?:\(\s*(\d+)\s*(?:,\s*(-?\d+))?\s*(?:BYTE|CHAR)?\s*\))?\s*$", re.I)


@dataclass
class Referencia:
    nome: str
    dono: str = ""
    tipo: str = "REFERENCIA"          # TABELA | VIEW | PROCEDURE | SEQUENCE | REFERENCIA
    colunas: list[dict] = field(default_factory=list)
    le_de: set[str] = field(default_factory=set)
    origens: list[dict] = field(default_factory=list)

    @property
    def rotulo(self) -> str:
        return f"{self.dono}.{self.nome}" if self.dono else self.nome


def _separar(qualificado: str) -> tuple[str, str]:
    partes = qualificado.strip().strip('"').upper().split(".")
    return (partes[-2], partes[-1]) if len(partes) >= 2 else ("", partes[-1])


def referencias(db: Session, projeto_id: int, documental: dict | None = None) -> list[Referencia]:
    """Objetos Oracle citados nos artefatos do projeto (DDL, procedures, ODI, documentos)."""
    refs: dict[tuple[str, str], Referencia] = {}
    nomes_art = dict(db.execute(select(Artefato.id, Artefato.nome_original).where(Artefato.projeto_id == projeto_id)).all())

    def add(qual: str, tipo: str, origem: dict, colunas=None, le_de=None):
        dono, nome = _separar(qual)
        if not nome or not IDENTIFICADOR.match(nome) or (dono and not IDENTIFICADOR.match(dono)):
            return
        r = refs.setdefault((dono, nome), Referencia(nome=nome, dono=dono))
        prioridade = {"TABELA": 3, "VIEW": 3, "PROCEDURE": 2, "SEQUENCE": 2, "REFERENCIA": 1}
        if prioridade[tipo] > prioridade[r.tipo]:
            r.tipo = tipo
        if colunas and not r.colunas:
            r.colunas = colunas
        r.le_de |= {".".join(x for x in _separar(t) if x) for t in le_de or []}
        if origem not in r.origens:
            r.origens.append(origem)

    for o in db.scalars(select(ObjetoTecnico).where(ObjetoTecnico.projeto_id == projeto_id)):
        det = o.detalhes or {}
        orig = {"artefato_id": o.artefato_id, "artefato": nomes_art.get(o.artefato_id, ""), "linha": o.linha,
                "declarado_como": o.tipo}
        qual = f"{o.esquema}.{o.nome}" if o.esquema else o.nome
        if o.plataforma == "oracle" and o.tipo == "TABLE":
            add(qual, "TABELA", orig, [{"nome": c.get("nome", "").upper(), "tipo": c.get("tipo", "")} for c in det.get("colunas") or []])
        elif o.plataforma == "oracle" and o.tipo in ("VIEW", "MATERIALIZED VIEW"):
            add(qual, "VIEW", orig, le_de=det.get("le_de") or [])
        elif o.plataforma == "oracle" and o.tipo in ("PROCEDURE", "FUNCTION", "PACKAGE"):
            lidas = list(det.get("le_de") or []) + [op.get("tabela", "") for op in det.get("operacoes") or []]
            add(qual, "PROCEDURE", orig, le_de=lidas)
            for t in lidas:
                add(t, "REFERENCIA", {**orig, "declarado_como": f"referência em {o.nome}"})
        elif o.plataforma == "oracle" and o.tipo == "SEQUENCE":
            add(qual, "SEQUENCE", orig)
        elif o.plataforma == "odi" and o.tipo == "ODI_DATASTORE":
            add(det.get("recurso") or o.nome, "TABELA", {**orig, "declarado_como": "datastore ODI"},
                [{"nome": c.get("nome", "").upper(), "tipo": c.get("tipo", "")} for c in det.get("colunas") or []])
        elif o.plataforma == "odi" and o.tipo == "ODI_MAPPING":
            for comp in det.get("componentes") or []:
                if comp.get("tabela"):
                    add(comp["tabela"], "REFERENCIA", {**orig, "declarado_como": f"componente do mapping {o.nome}"})
    for ob in (documental or {}).get("objetos") or []:
        if str(ob.get("tipo", "")).upper() in ("TABELA", "VIEW", "TABLE"):
            for f in ob.get("fontes") or ["documento"]:
                nome_doc = (f.get("artefato") or f.get("nome")) if isinstance(f, dict) else str(f)
                add(ob.get("nome", ""), "VIEW" if str(ob.get("tipo")).upper() == "VIEW" else "REFERENCIA",
                    {"artefato": nome_doc or "documento", "declarado_como": "citado em documento"})
    # nome de esquema citado como se fosse objeto (extração documental) não é objeto
    donos = {d for (d, _n) in refs if d}
    for (d, n) in list(refs):
        if not d and n in donos and refs[(d, n)].tipo == "REFERENCIA":
            del refs[(d, n)]
    # referências sem esquema que coincidem com uma qualificada são a mesma
    qualificados = {n: d for (d, n) in refs if d}
    for (d, n), r in list(refs.items()):
        if not d and n in qualificados and (qualificados[n], n) in refs:
            alvo = refs[(qualificados[n], n)]
            alvo.origens += [o for o in r.origens if o not in alvo.origens]
            alvo.le_de |= r.le_de
            if not alvo.colunas:
                alvo.colunas = r.colunas
            del refs[(d, n)]
    return sorted(refs.values(), key=lambda r: ({"TABELA": 0, "VIEW": 1, "PROCEDURE": 2, "SEQUENCE": 3}.get(r.tipo, 4), r.rotulo))


def _tipo_oracle(c: dict) -> tuple[str, str]:
    t = (c.get("DATA_TYPE") or "").upper()
    if t in ("VARCHAR2", "NVARCHAR2", "CHAR", "NCHAR", "RAW"):
        return t, f"{t}({c.get('CHAR_LENGTH') or 0})"
    if t == "NUMBER":
        p, s = c.get("DATA_PRECISION"), c.get("DATA_SCALE")
        if p is None:
            return t, "NUMBER"
        return t, f"NUMBER({p},{s})" if s else f"NUMBER({p})"
    return t, t


def _comparar_tipo(doc: str, col: dict) -> str | None:
    """Mensagem de divergência ou None. Sem tamanho no documento, compara só o tipo base."""
    m = TIPO_DOC.match(doc or "")
    if not m:
        return None
    base_doc = m.group(1).strip().upper()
    base_ora, completo = _tipo_oracle(col)
    if base_doc in ("INTEGER", "INT", "SMALLINT") and base_ora == "NUMBER":
        return None
    if base_doc != base_ora:
        return f"documento: {doc.strip().upper()}; Oracle: {completo}"
    if m.group(2) is None:
        return None
    tam, esc = int(m.group(2)), int(m.group(3) or 0)
    if base_ora == "NUMBER":
        if (col.get("DATA_PRECISION"), col.get("DATA_SCALE") or 0) != (tam, esc):
            return f"documento: {doc.strip().upper()}; Oracle: {completo}"
    elif (col.get("CHAR_LENGTH") or 0) != tam:
        return f"documento: {doc.strip().upper()}; Oracle: {completo}"
    return None


def validar(fonte: FonteOracle, ambiente: str, refs: list[Referencia], *, limite: int = 200) -> dict:
    resultados: list[dict] = []
    esquemas = fonte.esquemas(ambiente)
    n = 0

    def res(ref: Referencia, classificacao: str, verificacao: str, evidencia: str, esquema: str = "", **extra):
        nonlocal n
        n += 1
        resultados.append({"id": f"O{n}", "ambiente": ambiente, "esquema": esquema or ref.dono, "objeto": ref.nome,
                           "tipo_documentado": ref.tipo, "verificacao": verificacao, "classificacao": classificacao,
                           "evidencia": evidencia, "consultado_em": agora_iso(), "origens": ref.origens[:5],
                           "requer_validacao_humana": classificacao in ("divergencia", "hipotese", "nao_verificado"), **extra})

    for ref in refs[:limite]:
        if not ref.dono and ref.tipo == "REFERENCIA" and ref.nome in esquemas:
            continue                     # nome de esquema citado em documento, não é objeto
        if ref.dono and ref.dono not in esquemas:
            res(ref, "nao_verificado", "existencia", f"Esquema {ref.dono} fora dos esquemas permitidos em {ambiente} "
                                                     f"({', '.join(esquemas) or 'nenhum'}). Requer: autorização do esquema.")
            continue
        try:
            achados = fonte.localizar(ambiente, ref.nome, ref.dono or None)
        except IntegracaoErro as e:
            res(ref, "nao_verificado", "existencia", f"Consulta não realizada: {e}")
            continue
        if not achados:
            alvo = f"no esquema {ref.dono}" if ref.dono else f"em nenhum dos esquemas permitidos ({', '.join(esquemas)})"
            evid = f"ALL_OBJECTS sem registro para {ref.nome} {alvo} em {ambiente}."
            res(ref, "divergencia", "existencia", f"Objeto documentado não existe: {evid}", divergencia="objeto_inexistente")
            for dono in [ref.dono] if ref.dono else list(esquemas):
                parecidos = get_close_matches(ref.nome, fonte.nomes(ambiente, dono), n=3, cutoff=0.85)
                if parecidos:
                    res(ref, "hipotese", "nomenclatura", f"Possível divergência de nomenclatura: {ref.nome} não existe, mas "
                        f"{', '.join(f'{dono}.{p}' for p in parecidos)} existe(m) em {ambiente}. Não validado.", esquema=dono,
                        semelhantes=parecidos)
            continue
        if len(achados) > 1 and not ref.dono:
            res(ref, "nao_verificado", "existencia", "Nome ambíguo: existe em " + ", ".join(f"{a['OWNER']}.{a['OBJECT_NAME']}"
                for a in achados) + ". Requer: qualificar o objeto com o esquema na documentação.")
            continue
        a = achados[0]
        dono, tipo = a["OWNER"], a["OBJECT_TYPE"]
        info = f"{dono}.{ref.nome} existe em {ambiente} como {tipo}"
        if a.get("STATUS") and a["STATUS"] != "VALID":
            res(ref, "informativo", "status", f"{info}, porém com STATUS = {a['STATUS']} (objeto inválido no banco).", esquema=dono)
        esperado = {"TABELA": ("TABLE",), "VIEW": ("VIEW", "MATERIALIZED VIEW"), "PROCEDURE": ("PROCEDURE", "FUNCTION", "PACKAGE"),
                    "SEQUENCE": ("SEQUENCE",)}.get(ref.tipo)
        if esperado and tipo not in esperado:
            res(ref, "divergencia", "tipo_objeto", f"Documentado como {ref.tipo}, mas {info}.", esquema=dono, divergencia="tipo_objeto")
            continue
        try:
            desc = fonte.descrever(ambiente, dono, ref.nome, tipo)
        except IntegracaoErro as e:
            res(ref, "nao_verificado", "estrutura", f"{info}; estrutura não consultada: {e}", esquema=dono)
            continue
        problemas = 0
        if ref.colunas and desc.get("colunas") is not None:
            reais = {c["COLUMN_NAME"]: c for c in desc["colunas"]}
            for c in ref.colunas:
                col = reais.get(c["nome"])
                if not col:
                    problemas += 1
                    res(ref, "divergencia", "coluna", f"Coluna {c['nome']} documentada não existe em {dono}.{ref.nome} "
                        f"({ambiente}; ALL_TAB_COLUMNS).", esquema=dono, divergencia="coluna_inexistente", coluna=c["nome"])
                    continue
                dif = _comparar_tipo(c.get("tipo", ""), col)
                if dif:
                    problemas += 1
                    res(ref, "divergencia", "tipo_coluna", f"Tipo divergente em {dono}.{ref.nome}.{c['nome']} — {dif}.",
                        esquema=dono, divergencia="tipo_divergente", coluna=c["nome"])
            extras = [n_ for n_ in reais if n_ not in {c["nome"] for c in ref.colunas}]
            if extras:
                res(ref, "informativo", "coluna", f"Colunas existentes em {dono}.{ref.nome} e não documentadas: {', '.join(extras)}.",
                    esquema=dono, colunas=extras)
        if ref.le_de and desc.get("dependencias") is not None:
            reais = {f"{d['REFERENCED_OWNER']}.{d['REFERENCED_NAME']}" for d in desc["dependencias"]}
            documentadas = {x if "." in x else f"{dono}.{x}" for x in ref.le_de}
            for falta in sorted(reais - documentadas):
                problemas += 1
                res(ref, "divergencia", "dependencia", f"{dono}.{ref.nome} depende de {falta} (ALL_DEPENDENCIES em {ambiente}), "
                    "dependência não identificada na documentação.", esquema=dono, divergencia="dependencia_nao_documentada")
            if ref.tipo == "VIEW":
                for sobra in sorted(documentadas - reais):
                    problemas += 1
                    res(ref, "divergencia", "dependencia", f"Documentação indica que {dono}.{ref.nome} lê {sobra}, mas o "
                        f"dicionário não registra essa dependência em {ambiente}.", esquema=dono, divergencia="referencia_divergente")
        if not problemas:
            detalhe = f"; {len(ref.colunas)} coluna(s) conferida(s)" if ref.colunas else ""
            res(ref, "verificado", "existencia", f"{info}{detalhe}.", esquema=dono)
    if len(refs) > limite:
        resultados.append({"id": "O+", "ambiente": ambiente, "classificacao": "nao_verificado", "verificacao": "limite",
                           "objeto": "", "esquema": "", "evidencia": f"{len(refs) - limite} objeto(s) não verificados (limite {limite}).",
                           "consultado_em": agora_iso(), "requer_validacao_humana": True, "origens": []})
    cont: dict[str, int] = {}
    for r in resultados:
        cont[r["classificacao"]] = cont.get(r["classificacao"], 0) + 1
    return {"ambiente": ambiente, "esquemas": list(esquemas), "objetos_documentados": len(refs), "resultados": resultados,
            "contagem": cont, "consultas": len(fonte.consultas)}
