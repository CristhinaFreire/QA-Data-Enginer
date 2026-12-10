"""Motor de avaliação técnica: transforma o que a execução produziu em UNIDADES DE AVALIAÇÃO com um de seis estados.

Unidade = regra aprovada e tecnicamente habilitada × versão da regra × artefato × objeto técnico × escopo da execução.
Só entram regras em conformidade (``governanca.elegibilidade``: versão aprovada + validação técnica vigente). Regras
informativas (severidade ``info``) ficam à parte; regras não aprovadas, simulações e critérios contextuais ficam em
"fora da composição". Funções puras: recebem dados já lidos e não gravam nada.

Estados:
  conforme ................ a regra foi verificada no objeto, sem violação;
  nao_conforme ............ violação com evidência;
  nao_aplicavel ........... não há alvo para a regra no escopo, ou o objeto está fora da aplicabilidade;
  nao_avaliado ............ a regra se aplica (ou pode se aplicar), mas faltou insumo para concluir;
  parcialmente_avaliado ... parte verificada e parte não, com fração objetivamente mensurável;
  erro_execucao ........... o validador falhou, ou o agente de que ele depende terminou com erro ou foi ignorado.
"""
from __future__ import annotations

import hashlib
import re

from ..rules import engine

MAX_EVIDENCIA = 600


def _h(*partes) -> str:
    return hashlib.sha1("|".join(str(p if p is not None else "-") for p in partes).encode("utf-8")).hexdigest()[:16]


def _corta(texto: str, n: int = MAX_EVIDENCIA) -> str:
    t = " ".join(str(texto or "").split())
    return t if len(t) <= n else t[:n - 1] + "…"


def _casar(coletados: list[dict], verificacao: dict, usados: set[int]) -> dict | None:
    """O resultado coletado para um critério: a primeira chamada ainda não usada com o MESMO critério."""
    for i, c in enumerate(coletados):
        if i not in usados and c.get("verificacao") == verificacao:
            usados.add(i)
            return c
    return None


def _codigos_da_verificacao(codigo: str) -> set[str]:
    """Códigos cobertos por uma verificação diagnóstica: "DIAG-SQL-002/003" e "DIAG-MOD-002..006" são grupos."""
    c = str(codigo or "").upper()
    m = re.match(r"^(.*-)(\d+)\.\.(\d+)$", c)
    if m:
        return {f"{m.group(1)}{n:0{len(m.group(2))}d}" for n in range(int(m.group(2)), int(m.group(3)) + 1)}
    m = re.match(r"^(.*-)(\d+(?:/\d+)+)$", c)
    if m:
        return {m.group(1) + n for n in m.group(2).split("/")}
    return {c}


def _verificacao_diagnostica(cod: str, verificacoes: list[dict]) -> dict | None:
    """A linha do resumo das verificações diagnósticas que corresponde ao código da regra ``builtin``."""
    cod = str(cod or "").upper()
    for x in verificacoes or []:
        cods = _codigos_da_verificacao(x.get("codigo"))
        if cod in cods or any(cod.startswith(c) or c.startswith(cod) for c in cods):
            return x
    return None


def _sem_objetos(verif: dict, tecnicos: dict, verificacoes: list[dict]) -> tuple[str, str]:
    """(estado, motivo) quando o motor não encontrou objeto para a regra: não aplicável × não avaliado."""
    requer = engine.requisito(verif)
    if verif.get("tipo") == "builtin":
        cod = str(verif.get("verificacao", "")).upper()
        v = _verificacao_diagnostica(cod, verificacoes)
        if v and v.get("situacao") == "aplicada":
            return "nao_aplicavel", f"A verificação {cod} foi executada e não encontrou ocorrência que diga respeito a esta regra."
        return "nao_avaliado", f"A verificação {cod} não foi executada neste escopo. Requer: {(v or {}).get('requer') or requer}."
    precisa_odi, precisa_sql = "ODI" in requer, "SQL" in requer or "DDL" in requer
    tem = (precisa_odi and tecnicos.get("odi")) or (precisa_sql and tecnicos.get("sql")) or (not precisa_odi and not precisa_sql)
    if tem:
        return "nao_aplicavel", "Há artefatos do tipo exigido no escopo, mas nenhum objeto no alvo desta regra."
    return "nao_avaliado", f"Faltou insumo para verificar. Requer: {requer}."


def _fracao_builtin(verif: dict, achados: list[dict], verificacoes: list[dict]) -> tuple[float | None, str, bool]:
    """(fração verificada, motivo, houve falha interna) de uma regra ligada a uma verificação diagnóstica. A fração só
    existe quando é objetivamente mensurável: itens verificados ÷ (verificados + itens sem informação suficiente)."""
    cod = str(verif.get("verificacao", "")).upper()
    rel = [a for a in achados if str(a.get("codigo", "")).upper().startswith(cod)]
    if any(str(a.get("titulo", "")).startswith("Falha interna na verificação") for a in rel):
        return None, "A verificação diagnóstica ligada a esta regra terminou com falha interna.", True
    n_nv = sum(1 for a in rel if a.get("classificacao") == "nao_verificado")
    if not n_nv:
        return 1.0, "", False
    verificados = sum(int(x.get("itens_verificados") or 0) for x in verificacoes or []                 # todas as verificações que o código cobre
                      if any(cod in cs or any(cod.startswith(c) or c.startswith(cod) for c in cs) for cs in [_codigos_da_verificacao(x.get("codigo"))]))
    if verificados <= 0:
        return 0.0, f"{n_nv} item(ns) sem informação suficiente; nenhum item verificado.", False
    return verificados / (verificados + n_nv), f"{verificados} item(ns) verificado(s) e {n_nv} sem informação suficiente.", False


def montar(*, regras_oficiais: list[dict], uso: list[dict], coletados: list[dict], achados: list[dict], verificacoes: list[dict],
           tecnicos: dict, artefatos: dict[int, dict], escopo_hash: str, qa_falhou: str = "") -> dict:
    """``regras_oficiais``: [{id, codigo, titulo, versao, hash_conteudo, severidade, verificacao, categoria}] — as regras em
    conformidade no momento da execução. ``uso``: ``analises.regras_utilizadas``. ``coletados``: resultados do motor de
    regras. ``achados``: achados gravados da análise. ``artefatos``: id → {nome, sha256, versao, fonte}.
    ``qa_falhou``: motivo, quando o agente QA (ou um agente de que ele depende) não concluiu."""
    unidades, informativas, usados = [], [], set()

    def nova(regra: dict, estado: str, *, objeto: str = "(regra)", artefato_id=None, linha=None, evidencia: str = "", motivo: str = "",
             fracao: float | None = None, ocorrencias: int = 0) -> None:
        art = artefatos.get(artefato_id) or {}
        u = {"chave": _h(regra["codigo"], regra["versao"], art.get("sha256") or artefato_id, objeto, escopo_hash),
             "chave_estavel": _h(regra["codigo"], art.get("nome"), objeto),
             "regra_id": regra.get("id"), "regra_codigo": regra["codigo"], "regra_titulo": regra.get("titulo", ""),
             "regra_versao": regra["versao"], "regra_hash": regra.get("hash_conteudo", ""), "categoria": regra.get("categoria", ""),
             "severidade": regra.get("severidade") or "media", "metodo": engine.metodo_verificacao(regra.get("verificacao")),
             "tipo_criterio": (regra.get("verificacao") or {}).get("tipo", ""),
             "artefato_id": artefato_id, "artefato_nome": art.get("nome", ""), "artefato_sha256": art.get("sha256", ""),
             "artefato_versao": art.get("versao"), "objeto": objeto or "(regra)", "linha": linha, "estado": estado,
             "evidencia": _corta(evidencia), "motivo": _corta(motivo, 400), "fracao": fracao, "ocorrencias": ocorrencias,
             "recomendacao": _corta(regra.get("recomendacao", ""), 400) if estado == "nao_conforme" else "",
             "bloqueante": False, "informativa": (regra.get("severidade") or "") == "info"}
        (informativas if u["informativa"] else unidades).append(u)

    for regra in regras_oficiais:
        verif = regra.get("verificacao") or {}
        col = _casar(coletados, verif, usados)
        if col is None:
            if qa_falhou:
                nova(regra, "erro_execucao", motivo=f"A regra não chegou a ser avaliada: {qa_falhou}")
            else:
                nova(regra, "nao_avaliado", motivo="O motor não registrou resultado para esta regra nesta execução.")
            continue
        if col.get("erro"):
            nova(regra, "erro_execucao", motivo=f"O validador falhou: {col['erro']}")
            continue
        res = col["resultado"]
        tipo = verif.get("tipo")
        if tipo == "nomenclatura_padrao" and res.itens:
            mapa = {"conforme": "conforme", "divergente": "nao_conforme", "inaplicavel": "nao_aplicavel", "indeterminado": "nao_avaliado"}
            for it in res.itens:
                motivo = it.motivo or ""
                if it.requer:
                    motivo = (motivo + f" Requer: {it.requer}.").strip()
                nova(regra, mapa.get(it.estado, "nao_avaliado"), objeto=it.item.rotulo, artefato_id=it.item.artefato_id,
                     linha=it.item.linha, evidencia=it.evidencia, motivo=motivo, ocorrencias=1 if it.estado == "divergente" else 0)
            continue
        if res.objetos:
            viol: dict[tuple, list[dict]] = {}
            for v in res.violacoes:
                viol.setdefault((v.get("objeto") or "", v.get("artefato_id")), []).append(v)
            vistos: set[tuple] = set()
            for o in res.objetos:
                k = (o.get("objeto") or "", o.get("artefato_id"))
                if k in vistos:
                    continue
                vistos.add(k)
                vs = viol.get(k) or []
                if vs:
                    ev = "; ".join(str(v.get("evidencia") or "") for v in vs[:3]) + (f" (+{len(vs) - 3} ocorrência(s))" if len(vs) > 3 else "")
                    nova(regra, "nao_conforme", objeto=k[0], artefato_id=k[1], linha=vs[0].get("linha") or o.get("linha"), evidencia=ev,
                         ocorrencias=len(vs))
                elif tipo == "builtin":
                    fr, motivo, falha = _fracao_builtin(verif, achados, verificacoes)
                    if falha:
                        nova(regra, "erro_execucao", objeto=k[0], artefato_id=k[1], motivo=motivo)
                    elif fr is not None and fr < 1.0:
                        nova(regra, "parcialmente_avaliado" if fr > 0 else "nao_avaliado", objeto=k[0], artefato_id=k[1], motivo=motivo,
                             fracao=fr if fr > 0 else None, evidencia="Parte verificada sem ocorrências." if fr > 0 else "")
                    else:
                        nova(regra, "conforme", objeto=k[0], artefato_id=k[1], evidencia="Verificação executada sem ocorrências.")
                else:
                    nova(regra, "conforme", objeto=k[0], artefato_id=k[1], linha=o.get("linha"), evidencia="Objeto verificado sem violação.")
            for k, vs in viol.items():                     # violação de objeto que não constava entre os avaliados (defesa)
                if k not in vistos:
                    nova(regra, "nao_conforme", objeto=k[0], artefato_id=k[1], linha=vs[0].get("linha"),
                         evidencia="; ".join(str(v.get("evidencia") or "") for v in vs[:3]), ocorrencias=len(vs))
            continue
        estado, motivo = _sem_objetos(verif, tecnicos, verificacoes)
        nova(regra, estado, motivo=motivo)

    oficiais = {r["codigo"] for r in regras_oficiais}
    fora = []
    for u in uso or []:
        if u.get("codigo") in oficiais and u.get("origem") == "conformidade":
            continue
        if u.get("simulacao"):
            motivo = f"simulação de {u['simulacao']}: não é regra oficial"
        elif u.get("origem") == "conformidade":
            motivo = "regra em conformidade não reconhecida nesta avaliação"
        else:
            motivo = f"regra {str(u.get('status') or 'não aprovada').replace('_', ' ')}: não é aprovada e tecnicamente habilitada"
        fora.append({"codigo": u.get("codigo"), "titulo": u.get("titulo"), "versao": u.get("versao"), "status": u.get("status"),
                     "situacao": u.get("situacao"), "avaliados": u.get("avaliados", 0), "violacoes": u.get("violacoes", 0), "motivo": motivo})
    return {"unidades": unidades, "informativas": informativas, "fora_da_composicao": fora}
