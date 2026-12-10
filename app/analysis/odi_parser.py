"""Leitura tolerante de exports XML do Oracle Data Integrator (ODI 11g/12c).

O formato de export (`<SunopsisExport>` com elementos `<Object class="...">` e
`<Field name="...">`) não é documentado oficialmente. Este parser é heurístico:
reconhece as classes mais comuns e preserva campos desconhecidos para análise
posterior. Vínculos pai/filho são inferidos pela ordem no documento quando não há
identificador explícito; isso é sinalizado no resultado (`inferido`).
Validar com exports reais antes de usar em decisões de QA formais.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

CLASSES = {
    "SnpProject": "ODI_PROJECT",
    "SnpFolder": "ODI_FOLDER",
    "SnpMapping": "ODI_MAPPING",
    "SnpMapComp": "_COMPONENTE",
    "SnpPop": "ODI_INTERFACE",
    "SnpPackage": "ODI_PACKAGE",
    "SnpStep": "_STEP",
    "SnpTrt": "_TRT",
    "SnpLineTrt": "_LINHA_TRT",
    "SnpVar": "ODI_VARIABLE",
    "SnpScen": "ODI_SCENARIO",
    "SnpTable": "ODI_DATASTORE",
    "SnpCol": "_COLUNA",
    "SnpModel": "ODI_MODEL",
    "SnpLoadPlan": "ODI_LOADPLAN",
    "SnpTxtHeader": "_TEXTO",
    "SnpTxt": "_TEXTO",
}
CAMPOS_NOME = ["Name", "PopName", "PackName", "TrtName", "VarName", "ScenName", "TableName", "ModName",
               "FolderName", "ProjectName", "StepName", "ColName", "LschemaName"]
CAMPOS_TEXTO = ["Txt", "DefTxt", "TxtTech", "SqlText", "Expression", "RefreshQuery", "Text"]
TIPOS_TRT = {"U": "ODI_PROCEDURE", "KI": "ODI_KM", "KL": "ODI_KM", "KC": "ODI_KM", "KJ": "ODI_KM",
             "KR": "ODI_KM", "KS": "ODI_KM", "KX": "ODI_KM", "KG": "ODI_KM"}


class OdiFormatoInvalido(ValueError):
    pass


@dataclass
class ResultadoODI:
    versao_repositorio: str = ""
    objetos: list[dict] = field(default_factory=list)
    classes_desconhecidas: dict[str, int] = field(default_factory=dict)
    total_objetos_xml: int = 0
    avisos: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


def _campos(obj: ET.Element) -> dict[str, str]:
    out = {}
    for f in obj.findall("Field"):
        nome = f.get("name")
        if nome:
            out[nome] = (f.text or "").strip()
    return out


def _nome(campos: dict[str, str]) -> str:
    for c in CAMPOS_NOME:
        if campos.get(c):
            return campos[c]
    return ""


def _verdadeiro(v: str | None) -> bool:
    return (v or "").strip().lower() in {"1", "true", "y", "s", "sim"}


def parece_odi(texto: str) -> bool:
    cab = texto[:4000]
    return "SunopsisExport" in cab or "com.sunopsis" in cab or "oracle.odi" in cab


def analisar_export(texto: str) -> ResultadoODI:
    if re.search(r"<!ENTITY", texto[:5000], re.IGNORECASE):
        raise OdiFormatoInvalido("XML com declaração de ENTITY não é aceito por segurança")
    try:
        raiz = ET.fromstring(texto.encode("utf-8") if isinstance(texto, str) else texto)
    except ET.ParseError as e:
        raise OdiFormatoInvalido(f"XML malformado: {e}") from e
    r = ResultadoODI()
    admin = raiz.find("Admin")
    if admin is not None:
        r.versao_repositorio = admin.get("RepositoryVersion", "")
    atual: dict[str, dict | None] = {"mapping": None, "package": None, "trt": None, "table": None, "var": None}
    for obj in raiz.iter("Object"):
        r.total_objetos_xml += 1
        classe = (obj.get("class") or "").split(".")[-1]
        tipo = CLASSES.get(classe)
        c = _campos(obj)
        if tipo is None:
            r.classes_desconhecidas[classe] = r.classes_desconhecidas.get(classe, 0) + 1
            continue
        nome = _nome(c)
        n_antes = len(r.objetos)
        _classificar_objeto(r, atual, tipo, nome, c)
        if len(r.objetos) > n_antes and c.get("FirstDate"):
            # data de criação registrada pelo repositório ODI (evidência de objeto novo, quando houver data de corte declarada)
            r.objetos[-1]["detalhes"].setdefault("criado_em", c["FirstDate"])
    _pos_processar(r)
    if r.classes_desconhecidas:
        r.avisos.append("Classes ODI não interpretadas foram preservadas apenas como contagem.")
    return r


def _classificar_objeto(r: "ResultadoODI", atual: dict, tipo: str, nome: str, c: dict) -> None:
    if tipo in ("ODI_MAPPING", "ODI_INTERFACE"):
        item = {"tipo": tipo, "nome": nome, "detalhes": {
            "pasta": c.get("FolderName", ""), "descricao": c.get("Description", ""),
            "componentes": [], "fontes": [], "alvo": c.get("TableName", "") if tipo == "ODI_INTERFACE" else "",
            "alvo_inferido": False, "km": c.get("KmName", ""), "campos": _resumo(c)}}
        r.objetos.append(item)
        atual["mapping"] = item
    elif tipo == "_COMPONENTE" and atual["mapping"]:
        det = atual["mapping"]["detalhes"]
        comp = {"nome": nome, "tipo": (c.get("TypeName") or c.get("CompType") or "").upper(),
                "tabela": c.get("BoundObjectName") or c.get("QualifiedName") or "",
                "alvo": _verdadeiro(c.get("IsTarget")), "expressao": c.get("Expression", "")}
        det["componentes"].append(comp)
    elif tipo == "ODI_PACKAGE":
        item = {"tipo": tipo, "nome": nome, "detalhes": {"descricao": c.get("Description", ""), "passos": [],
                                                          "campos": _resumo(c)}}
        r.objetos.append(item)
        atual["package"] = item
    elif tipo == "_STEP" and atual["package"]:
        ko = next((v for k, v in c.items() if "ko" in k.lower() and v), "")
        ok = next((v for k, v in c.items() if k.lower().endswith("ok") and "step" in k.lower() and v), "")
        atual["package"]["detalhes"]["passos"].append({
            "nome": nome, "tipo": c.get("StepType", ""), "ordem": c.get("NnoOrder") or c.get("StepOrder", ""),
            "objeto": c.get("ObjectName") or c.get("ScenName", ""), "proximo_ok": ok, "proximo_ko": ko,
            "inicio": _verdadeiro(c.get("IndStart") or c.get("FirstStep"))})
    elif tipo == "_TRT":
        tt = (c.get("TrtType") or "U").upper()
        item = {"tipo": TIPOS_TRT.get(tt, "ODI_PROCEDURE"), "nome": nome,
                "detalhes": {"tipo_trt": tt, "descricao": c.get("Description", ""), "comandos": []}}
        r.objetos.append(item)
        atual["trt"] = item
    elif tipo == "_LINHA_TRT" and atual["trt"]:
        atual["trt"]["detalhes"]["comandos"].append({
            "nome": nome or c.get("SqlName", ""), "ordem": c.get("OrdTrt", ""),
            "tecnologia": c.get("TechName") or c.get("Technology", ""),
            "ignora_erros": _verdadeiro(c.get("IndErrors") or c.get("IgnoreErrors")),
            "texto": next((c[k] for k in CAMPOS_TEXTO if c.get(k)), "")})
    elif tipo == "_TEXTO":
        txt = next((c[k] for k in CAMPOS_TEXTO if c.get(k)), "")
        alvo = atual["var"] if atual["var"] and c.get("TxtType", "").lower().startswith("var") else atual["trt"]
        if txt and alvo is not None:
            if alvo["tipo"] == "ODI_VARIABLE":
                alvo["detalhes"]["consulta_refresh"] = txt
            elif alvo["detalhes"]["comandos"] and not alvo["detalhes"]["comandos"][-1]["texto"]:
                alvo["detalhes"]["comandos"][-1]["texto"] = txt
    elif tipo == "ODI_VARIABLE":
        item = {"tipo": tipo, "nome": nome, "detalhes": {
            "tipo_dado": c.get("VarDatatype", ""), "valor_padrao": c.get("DefV", ""),
            "historico": c.get("IndStore", ""), "descricao": c.get("Description", ""),
            "consulta_refresh": next((c[k] for k in CAMPOS_TEXTO if c.get(k)), "")}}
        r.objetos.append(item)
        atual["var"] = item
    elif tipo == "ODI_DATASTORE":
        item = {"tipo": tipo, "nome": nome, "detalhes": {
            "recurso": c.get("ResName", nome), "modelo": c.get("ModName", ""), "colunas": [],
            "descricao": c.get("Description", "")}}
        r.objetos.append(item)
        atual["table"] = item
    elif tipo == "_COLUNA" and atual["table"]:
        atual["table"]["detalhes"]["colunas"].append({
            "nome": nome, "tipo": c.get("SourceDt") or c.get("DataType", ""), "tamanho": c.get("Longc", ""),
            "obrigatoria": _verdadeiro(c.get("ColMandatory"))})
    else:
        r.objetos.append({"tipo": tipo, "nome": nome, "detalhes": {"campos": _resumo(c)}})


def _pos_processar(r: "ResultadoODI") -> None:
    # alvo inferido dos mappings 12c
    for o in r.objetos:
        if o["tipo"] == "ODI_MAPPING":
            det = o["detalhes"]
            ds = [cp for cp in det["componentes"] if cp["tipo"] in ("DATASTORE", "TARGET", "SOURCE") or cp["tabela"]]
            alvos = [cp for cp in ds if cp["alvo"]]
            if alvos:
                det["alvo"] = alvos[0]["tabela"] or alvos[0]["nome"]
            elif ds:
                det["alvo"] = ds[-1]["tabela"] or ds[-1]["nome"]
                det["alvo_inferido"] = True
            det["fontes"] = [cp["tabela"] or cp["nome"] for cp in ds if (cp["tabela"] or cp["nome"]) != det["alvo"]]


def _resumo(c: dict[str, str]) -> dict[str, str]:
    return {k: (v[:200] if len(v) > 200 else v) for k, v in c.items() if v and k not in CAMPOS_TEXTO}
