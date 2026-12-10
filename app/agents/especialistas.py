"""Agentes especializados: Contexto, artefatos DW, ETL, QA, Documentador e Revisor."""
from __future__ import annotations

from collections import Counter

from sqlalchemy import select

from ..analysis import catalogo as cat_mod
from ..analysis import diagnosticos, documental
from ..governanca import elegibilidade
from ..integrations import interpretacao_ia
from ..models import Achado, ObjetoTecnico, Regra
from ..rules import nomenclatura, service
from ..rules.engine import avaliar, requisito
from .base import ContextoExecucao, ResultadoAgente
from ..docgen import modelo as docgen_modelo
from ..docgen.render_docx import gerar_docx
from ..docgen.render_md import gerar_markdown
from ..storage import get_storage

TIPOS_DOCUMENTO = {"markdown", "texto", "pdf", "docx", "xlsx", "json", "yaml", "xml"}
TIPOS_PROSA = {"markdown", "texto", "pdf", "docx", "xlsx"}  # recebem análise documental completa
TIPOS_TECNICOS_DOC = {"TABELA", "VIEW", "MAPPING_ODI", "PACKAGE", "PROCEDURE", "FUNCTION", "VARIAVEL_ODI", "SEQUENCE",
                      "INDEX", "TRIGGER", "CENARIO_ODI"}


class AgenteContexto:
    nome = "contexto"
    descricao = "Análise documental: objetivo, origem/destino, objetos, regras, transformações, completude e consistência."

    def executar(self, ctx: ContextoExecucao) -> ResultadoAgente:
        res = ResultadoAgente(self.nome)
        docs, analises, textos = [], [], []
        for a in ctx.compartilhado.get("artefatos", []):
            if a.tipo_detectado not in TIPOS_DOCUMENTO or not (a.texto_extraido or "").strip():
                continue
            if a.tipo_detectado in TIPOS_PROSA:
                an = documental.analisar_documento(a.texto_extraido, a.nome_original)
                analises.append(an)
                textos.append((a.nome_original, a.texto_extraido))
                tec = [o for o in an["objetos"] if o["tipo"] in TIPOS_TECNICOS_DOC and o["linhas"]]
                mencoes = {o["nome"]: o["linhas"][0] for o in tec}
                mencoes_tipo = {o["nome"]: o["tipo"] for o in tec}
            else:
                mencoes, mencoes_tipo = {}, {}
            titulo = next((l.strip("# ").strip() for l in a.texto_extraido.splitlines() if l.strip()), a.nome_original)
            docs.append({"artefato_id": a.id, "nome": a.nome_original, "tipo": a.tipo_detectado,
                         "titulo": titulo[:200], "mencoes": mencoes, "mencoes_tipo": mencoes_tipo})
        doc = documental.consolidar(analises)
        uso_ia = interpretacao_ia.situacao(ctx.settings)
        if analises:
            doc, uso_ia = interpretacao_ia.complementar(doc, textos, s=ctx.settings)
        ctx.compartilhado["documentos"] = docs
        ctx.compartilhado["documental"] = doc
        ctx.compartilhado["ia"] = uso_ia
        ctx.compartilhado["requisitos"] = [{**r, "origem": r.get("fonte", "").split(":")[0]} for r in doc.get("regras", []) + doc.get("requisitos", [])]
        if not analises:
            res.status = "ignorado" if not docs else "aviso"
            res.mensagens.append("Nenhum documento textual (MD, TXT, PDF, DOCX, XLSX): análise documental não executada.")
            res.dados = {"documentos": len(docs)}
            return res
        c = doc["completude_resumo"]
        res.mensagens.append(f"{len(analises)} documento(s) interpretado(s): {len(doc['objetos'])} objeto(s) citados, "
                             f"{len(doc['regras'])} regra(s) de negócio, {len(doc['transformacoes'])} transformação(ões), "
                             f"{len(doc['requisitos'])} requisito(s).")
        res.mensagens.append(f"Completude documental: {c['presentes']} de {c['total']} itens; {len(doc['inconsistencias'])} inconsistência(s).")
        skill = uso_ia["skill"]
        if uso_ia.get("utilizada"):
            res.mensagens.append(f"Interpretação complementada por IA ({uso_ia['provedor']}); skill {skill['nome']}: "
                                 f"{'aplicada' if skill['encontrada'] else 'não encontrada'}.")
        else:
            res.status = "aviso"
            res.mensagens.append("Interpretação apenas determinística (heurísticas). IA não utilizada: "
                                 + (uso_ia.get("erro") or uso_ia["motivo"]))
            res.mensagens.append(f"Skill {skill['nome']}: {'encontrada — será usada quando a IA for autorizada' if skill['encontrada'] else 'não encontrada em ' + skill['caminho']}.")
        res.dados = {"documentos": len(analises), "objetos": len(doc["objetos"]), "regras": len(doc["regras"])}
        return res


class AgenteOracle:
    nome = "dw"
    descricao = "Analisa SQL, DDL, tabelas, views, constraints, índices e dependências."

    def executar(self, ctx: ContextoExecucao) -> ResultadoAgente:
        res = ResultadoAgente(self.nome)
        arts = ctx.compartilhado.get("artefatos", [])
        q = select(ObjetoTecnico).where(ObjetoTecnico.projeto_id == ctx.projeto.id)
        if ctx.escopo is not None:  # só os objetos dos artefatos selecionados para esta execução
            q = q.where(ObjetoTecnico.artefato_id.in_(ctx.escopo))
        objs = list(ctx.db.scalars(q.order_by(ObjetoTecnico.id)))
        cat = cat_mod.construir(arts, objs)
        ctx.compartilhado["catalogo"] = cat
        ctx.compartilhado["linhagem"] = cat_mod.linhagem(cat)
        cont = Counter(o["tipo"] for o in cat.todos_oracle())
        res.mensagens.append("Objetos Oracle: " + (", ".join(f"{k}={v}" for k, v in sorted(cont.items())) or "nenhum"))
        res.mensagens.append(f"{len(cat.operacoes)} operação(ões) DML e {len(ctx.compartilhado['linhagem'])} relação(ões) de linhagem.")
        if not cont:
            res.status = "ignorado"
            res.mensagens.append("Nenhum SQL/DDL/PL-SQL no projeto: verificações Oracle aguardam scripts ou consulta Oracle "
                                 "(MCP " + ("habilitado" if ctx.settings.mcp_oracle_habilitado else "desabilitado") + ").")
        res.dados = {"por_tipo": dict(cont)}
        return res


class AgenteODI:
    nome = "etl"
    descricao = "Interpreta artefatos de ETL: mappings, packages, procedures, variáveis e fluxos."

    def executar(self, ctx: ContextoExecucao) -> ResultadoAgente:
        res = ResultadoAgente(self.nome)
        cat: cat_mod.Catalogo = ctx.compartilhado["catalogo"]
        cont = {k: len(v) for k, v in cat.odi.items() if v}
        if not cont:
            res.status = "ignorado"
            res.mensagens.append("Nenhum export XML ODI no projeto: verificações de mappings, packages e variáveis aguardam o XML.")
            return res
        fluxos = []
        for p in cat.odi.get("ODI_PACKAGE", {}).values():
            passos = sorted(p["detalhes"].get("passos", []), key=lambda s: (str(s.get("ordem") or "").zfill(4)))
            fluxos.append({"package": p["nome"], "passos": [s["nome"] for s in passos],
                           "trata_falha": any(s.get("proximo_ko") for s in passos)})
        ctx.compartilhado["fluxos_odi"] = fluxos
        res.mensagens.append("Objetos ODI: " + ", ".join(f"{k}={v}" for k, v in sorted(cont.items())))
        kms = sorted({m["detalhes"].get("km") for m in cat.odi.get("ODI_MAPPING", {}).values() if m["detalhes"].get("km")})
        if kms:
            res.mensagens.append("KMs referenciados: " + ", ".join(kms))
        res.dados = {"por_tipo": cont, "fluxos": len(fluxos)}
        return res


class AgenteQA:
    nome = "qa"
    descricao = "Executa verificações técnicas e confronta os objetos com as regras disponíveis."

    def executar(self, ctx: ContextoExecucao) -> ResultadoAgente:
        res = ResultadoAgente(self.nome)
        cat = ctx.compartilhado["catalogo"]
        dados = diagnosticos.DadosAnalise(
            catalogo=cat, fontes=diagnosticos.montar_fontes(cat), documentos=ctx.compartilhado.get("documentos", []),
            csvs=[a for a in ctx.compartilhado.get("artefatos", []) if a.tipo_detectado == "csv"],
            mcp_habilitado=ctx.settings.mcp_oracle_habilitado,
            nomenclatura=nomenclatura.contexto_de(cat, ctx.compartilhado.get("artefatos", []), ctx.compartilhado.get("documental")))
        diag, resumo_diag = diagnosticos.executar(dados)
        decl = dados.nomenclatura.declaracao
        if decl.fontes:
            res.mensagens.append("Declaração de escopo de nomenclatura: " + ", ".join(decl.fontes)
                                 + (f" ({len(decl.erros)} aviso(s): {'; '.join(decl.erros[:3])})" if decl.erros else ""))

        q = select(Regra).where(Regra.ativa.is_(True))
        if ctx.modo == "conformidade":
            q = q.where(Regra.status == "aprovada")
        else:
            q = q.where(Regra.status != "descontinuada")
        regras = list(ctx.db.scalars(q.order_by(Regra.codigo)))
        # Padrões e Regras: regra com versão aprovada e validador validado por testes entra como CONFORMIDADE, com o conteúdo
        # da versão aprovada (governanca.elegibilidade). As demais seguem como diagnóstico técnico, exatamente como antes.
        regras = elegibilidade.aplicar(ctx.db, regras)
        simulacao = _regras_simuladas(ctx, regras) if ctx.simular_propostas else []
        regras = regras + simulacao
        achados_regra, uso, total_avaliados, total_violacoes = [], [], 0, 0
        for r in regras:
            ev = avaliar(r.verificacao, dados, diag)
            simulada = getattr(r, "simulada", "")
            oficial = r.status == "aprovada" and not simulada
            padrao_nomes = (r.verificacao or {}).get("tipo") == "nomenclatura_padrao"
            rotulo = ((getattr(r, "rotulo_oficial", "") or "Padrão oficial QA Local") if oficial else
                      (f"Simulação de {simulada}" if simulada else f"Regra {r.status.replace('_', ' ')}") + " — NÃO é padrão oficial")
            estados = Counter(i.estado for i in ev.itens)
            uso.append({"id": r.id, "codigo": r.codigo, "titulo": r.titulo, "versao": r.versao, "status": r.status,
                        **({"simulacao": simulada} if simulada else {}),
                        "avaliados": ev.avaliados, "violacoes": len(ev.violacoes),
                        "situacao": ("nao_aplicavel" if ev.itens and set(estados) == {"inaplicavel"} else
                                     "nao_verificavel" if ev.nao_verificado else "avaliada"),
                        "requer": requisito(r.verificacao) if ev.nao_verificado else "",
                        **(getattr(r, "evidencia", None) or {"origem": "diagnostico"}),
                        **({"estados": dict(estados), "fonte": (r.verificacao or {}).get("fonte")} if padrao_nomes else {})})
            base = {"origem": "regra", "codigo": r.codigo, "regra_id": r.id, "regra_versao": r.versao,
                    "regra_status": "simulacao" if simulada else r.status, "severidade": r.severidade}
            if padrao_nomes:
                achados_regra += _indeterminados_agregados(base, r, ev.itens, rotulo)
            if ev.nao_verificado:
                continue  # registrada em regras_utilizadas (situacao=nao_verificavel, requer=...) — sem achado genérico
            if oficial:
                total_avaliados += ev.avaliados
                total_violacoes += min(len({v["objeto"] for v in ev.violacoes}), ev.avaliados)
            for v in ev.violacoes:
                achados_regra.append({**base, "titulo": r.titulo, "classificacao": "nao_conforme" if oficial else "recomendacao",
                                      "objeto": v["objeto"] or "", "artefato_id": v.get("artefato_id"), "linha": v.get("linha"),
                                      "evidencia": v["evidencia"],
                                      "justificativa": (f"{rotulo}. " + (f"{_secao_fonte(r)}. " if padrao_nomes else "") + r.justificativa).strip(),
                                      "recomendacao": r.descricao or ""})
            if not ev.violacoes:
                achados_regra.append({**base, "titulo": r.titulo, "classificacao": "conforme", "objeto": "(projeto)",
                                      "evidencia": f"{ev.avaliados} objeto(s) avaliado(s) sem violações.",
                                      "justificativa": rotulo + (f". {_secao_fonte(r)}" if padrao_nomes else ""), "recomendacao": ""})

        cat_tem = {"sql": bool(cat.todos_oracle()), "odi": bool(cat.todos_odi())}
        achados_doc, dependentes = _achados_documentais(ctx, cat, cat_tem, regras)

        nomes_art = {a.id: a.nome_original for a in ctx.compartilhado.get("artefatos", [])}
        diag = elegibilidade.deduplicar(diag, achados_regra, regras)  # mesma ocorrência não aparece duas vezes
        for a in diag + achados_regra + achados_doc:
            ctx.db.add(Achado(analise_id=ctx.analise.id, origem=a["origem"], codigo=a["codigo"], titulo=a["titulo"][:300],
                              classificacao=a["classificacao"], severidade=a.get("severidade", "media"),
                              regra_id=a.get("regra_id"), regra_versao=a.get("regra_versao"), regra_status=a.get("regra_status"),
                              objeto=(a.get("objeto") or "")[:300], artefato_id=a.get("artefato_id"),
                              artefato_nome=nomes_art.get(a.get("artefato_id"), ""), linha=a.get("linha"),
                              evidencia=a.get("evidencia", ""), justificativa=a.get("justificativa", ""),
                              recomendacao=a.get("recomendacao", "")))
        aprovadas = [r for r in regras if r.status == "aprovada" and not getattr(r, "simulada", "")]
        an = ctx.analise
        an.regras_utilizadas = uso
        if ctx.modo == "conformidade" and aprovadas and total_avaliados:
            an.nota_conformidade = round(100 * (total_avaliados - total_violacoes) / total_avaliados, 1)
            an.motivo_sem_nota = ""
        else:
            an.nota_conformidade = None
            if ctx.modo == "diagnostico":
                an.motivo_sem_nota = "Modo diagnóstico: não se atribui nota de conformidade institucional."
            elif not aprovadas:
                an.motivo_sem_nota = "Não existem regras oficiais aprovadas e ativas; nota de conformidade não é aplicável."
            else:
                an.motivo_sem_nota = "Regras aprovadas não tiveram objetos aplicáveis neste projeto."
        todos = diag + achados_regra + achados_doc
        cont = Counter(a["classificacao"] for a in todos)
        por_origem: dict[str, dict] = {}
        for a in todos:
            por_origem.setdefault(a["origem"], Counter())[a["classificacao"]] += 1
        tem_tecnico = cat_tem["sql"] or cat_tem["odi"]
        ctx.compartilhado["qa"] = {"contagem": dict(cont), "contagem_por_origem": {k: dict(v) for k, v in por_origem.items()},
                                   "tem_tecnico": tem_tecnico, "artefatos_tecnicos": cat_tem,
                                   "verificacoes_dependentes": dependentes,
                                   "verificacoes": resumo_diag, "regras": uso,
                                   "base_nota": {"regras": len(aprovadas), "avaliados": total_avaliados,
                                                 "conformes": total_avaliados - total_violacoes},
                                   "achados": todos, "regras_aprovadas": len(aprovadas),
                                   "conformidade": [r for r in regras if getattr(r, "evidencia", None)],
                                   "simulacao": {"regras": [r.codigo for r in simulacao]} if ctx.simular_propostas else None}
        executadas = sum(1 for v in resumo_diag if v["situacao"] == "aplicada")
        nao_verif_regras = sum(1 for u in uso if u["situacao"] == "nao_verificavel")
        if not tem_tecnico:
            res.mensagens.append("QA técnico não executável: nenhum SQL/DDL nem XML ODI no projeto. "
                                 "Nenhuma reprovação ou conformidade técnica foi declarada.")
        res.mensagens.append(f"Verificações técnicas executadas: {executadas} de {len(resumo_diag)}; regras do catálogo avaliadas: "
                             f"{len(regras) - nao_verif_regras} de {len(regras)} ({len(aprovadas)} aprovada(s)); "
                             f"{nao_verif_regras} aguardando artefatos.")
        if achados_doc:
            res.mensagens.append(f"Análise documental: {len(achados_doc)} achado(s) (lacunas, inconsistências e verificações dependentes).")
        res.mensagens.append("Resultado: " + ", ".join(f"{k}={v}" for k, v in sorted(cont.items())))
        if cont.get("erro_comprovado"):
            res.status = "aviso"
        res.dados = {"contagem": dict(cont)}
        return res


def _regras_simuladas(ctx: ContextoExecucao, ativas: list) -> list:
    """Propostas do padrão de nomenclatura fora do motor (inativas) e revisões pendentes, como objetos transitórios.

    Nada é gravado em `regras`; cada uma é identificada como simulação no achado e em regras_utilizadas.
    """
    from types import SimpleNamespace
    ids_ativos = {r.id for r in ativas}
    out = []
    for r in ctx.db.scalars(select(Regra).where(Regra.status == "proposta").order_by(Regra.codigo)):
        if r.id not in ids_ativos and (r.verificacao or {}).get("tipo") == "nomenclatura_padrao":
            out.append(SimpleNamespace(**{k: getattr(r, k) for k in ("id", "codigo", "titulo", "descricao", "versao", "status",
                                                                     "severidade", "justificativa", "exemplo_conforme", "verificacao")},
                                       simulada="regra proposta inativa"))
    for r in ctx.db.scalars(select(Regra).where(Regra.status != "descontinuada").order_by(Regra.codigo)):
        for rv in service.revisoes(ctx.db, r):
            c = rv["conteudo"]
            if rv["estado"] == "pendente" and (c.get("verificacao") or {}).get("tipo") == "nomenclatura_padrao":
                out.append(SimpleNamespace(id=r.id, codigo=f"{r.codigo}#rev-{rv['id'][:6]}", titulo=c.get("titulo", r.titulo),
                                           descricao=c.get("descricao", ""), versao=r.versao, status="proposta",
                                           severidade=c.get("severidade", r.severidade), justificativa=c.get("justificativa", ""),
                                           exemplo_conforme=c.get("exemplo_conforme", ""), verificacao=c["verificacao"],
                                           simulada=f"revisão proposta {rv['id']} de {r.codigo}"))
    return out


def _secao_fonte(r: Regra) -> str:
    f = (r.verificacao or {}).get("fonte") or {}
    return f"{nomenclatura.FONTE['documento']}, v{nomenclatura.FONTE['versao']}, seção {f.get('secao', '?')}" if f else ""


def _indeterminados_agregados(base: dict, r: Regra, itens: list, rotulo: str, origem: str = "regra") -> list[dict]:
    """Um achado `nao_verificado` por regra e motivo, listando os objetos (sem repetir o mesmo apontamento)."""
    grupos: dict[str, list] = {}
    for it in itens:
        if it.estado == "indeterminado":
            grupos.setdefault(it.motivo or "evidência insuficiente", []).append(it)
    out = []
    for motivo, lst in grupos.items():
        nomes = sorted({i.item.rotulo for i in lst})
        pend = sorted({p for i in lst for p in i.pendencias})
        requer = next((i.requer for i in lst if i.requer), "")
        parcial = next((i.parcial for i in lst if i.parcial), "")
        out.append({**base, "origem": origem, "titulo": f"{r.titulo}: avaliação inconclusiva ({len(nomes)} objeto(s))",
                    "classificacao": "nao_verificado", "severidade": "info",
                    "objeto": ", ".join(nomes[:12]) + (f" e mais {len(nomes) - 12}" if len(nomes) > 12 else ""),
                    "artefato_id": lst[0].item.artefato_id if len({i.item.artefato_id for i in lst}) == 1 else None,
                    "linha": lst[0].item.linha if len(lst) == 1 else None,
                    "evidencia": f"Motivo: {motivo}." + (f" Alcance parcial: {parcial}." if parcial else "")
                                 + (f" Pendências do documento: {', '.join(pend)}." if pend else ""),
                    "justificativa": f"{rotulo}. {_secao_fonte(r)}. Ausência de evidência não vira conformidade nem divergência.",
                    "recomendacao": "Requer: " + (requer or "evidência adicional") + "."})
    return out


def _sev(importancia: str) -> str:
    return {"alta": "alta", "media": "media", "baixa": "baixa"}.get(importancia, "media")


def _nomes_citados_fora_do_padrao(ctx: ContextoExecucao, regras: list) -> list[dict]:
    """Nomes citados em documentos (sem DDL/XML) confrontados com as regras do padrão de nomenclatura.

    Só gera recomendação quando há evidência de escopo (declaração); sem ela, um único `nao_verificado`.
    """
    nctx = nomenclatura.contexto_de(ctx.compartilhado["catalogo"], ctx.compartilhado.get("artefatos", []),
                                    ctx.compartilhado.get("documental"))
    if not nctx.documentais:
        return []
    out, indet = [], set()
    for r in regras or []:
        v = r.verificacao or {}
        if v.get("tipo") != "nomenclatura_padrao":
            continue
        for res in nomenclatura.avaliar_criterio(v["criterio"], v, nctx, documental=True):
            if res.estado == "divergente":
                out.append({"origem": "documental", "codigo": f"DOC-NOM-{r.codigo}", "regra_id": r.id, "regra_versao": r.versao,
                            "regra_status": "simulacao" if getattr(r, "simulada", "") else r.status,
                            "severidade": "baixa", "classificacao": "recomendacao",
                            "titulo": f"Nome citado na documentação diverge de {r.codigo}: {r.titulo}",
                            "objeto": res.item.nome, "artefato_id": res.item.artefato_id, "linha": res.item.linha,
                            "evidencia": res.evidencia,
                            "justificativa": f"Regra {r.codigo} v{r.versao} ("
                                             + (f"simulação de {r.simulada}" if getattr(r, "simulada", "") else r.status.replace('_', ' '))
                                             + ("" if r.status == "aprovada" and not getattr(r, "simulada", "") else " — NÃO é padrão oficial")
                                             + f"), aplicada só ao nome escrito no documento. {_secao_fonte(r)}.",
                            "recomendacao": "Confirmar no DDL ou no XML do ODI. Objetos existentes não precisam ser renomeados."})
            elif res.estado == "indeterminado":
                indet.add(res.item.nome)
    if indet:
        nomes = sorted(indet)
        out.append({"origem": "documental", "codigo": "DOC-NOM-ESCOPO", "severidade": "info", "classificacao": "nao_verificado",
                    "titulo": f"Padrão de nomenclatura: {len(nomes)} nome(s) citado(s) sem escopo comprovado",
                    "objeto": ", ".join(nomes[:12]) + (f" e mais {len(nomes) - 12}" if len(nomes) > 12 else ""),
                    "evidencia": "Os nomes foram lidos no documento, sem evidência de que são objetos novos ou de sua função.",
                    "justificativa": "O padrão vale só para objetos novos; objetos existentes não precisam ser renomeados.",
                    "recomendacao": "Requer: " + nomenclatura.REQUER_ESCOPO + "."})
    return out


def _achados_documentais(ctx: ContextoExecucao, cat, cat_tem: dict, regras: list | None = None) -> tuple[list[dict], list[dict]]:
    """Achados da análise documental: lacunas, inconsistências e verificações que aguardam artefatos."""
    doc = ctx.compartilhado.get("documental") or {}
    if not doc:
        return [], []
    arts = {a.nome_original: a.id for a in ctx.compartilhado.get("artefatos", [])}

    def art_de(fonte: str):
        return arts.get((fonte or "").split(":")[0])
    out = []
    base = {"origem": "documental"}
    for c in doc.get("completude", []):
        if not c["presente"]:
            out.append({**base, "codigo": f"DOC-COMP-{c['id'].upper()}", "titulo": f"Informação ausente na documentação: {c['item']}",
                        "classificacao": "recomendacao", "severidade": _sev(c["importancia"]), "objeto": "(documentação)",
                        "artefato_id": art_de(doc["documentos"][0]) if len(doc.get("documentos", [])) == 1 else None,
                        "evidencia": f"Item não encontrado em: {', '.join(doc.get('documentos', []))}.",
                        "justificativa": "Análise de completude documental (não é verificação técnica).",
                        "recomendacao": f"Complementar a documentação com: {c['item'].lower()}."})
    for i in doc.get("inconsistencias", []):
        fonte = i.get("fonte", "")
        out.append({**base, "codigo": i["codigo"], "titulo": i["titulo"], "classificacao": "recomendacao", "severidade": "media",
                    "objeto": "(documentação)", "artefato_id": art_de(fonte), "linha": i.get("linha"),
                    "evidencia": i["evidencia"], "justificativa": "Consistência documental.",
                    "recomendacao": "Revisar o documento e alinhar com os responsáveis."})
    out += _nomes_citados_fora_do_padrao(ctx, regras or [])
    dependentes = documental.verificacoes_dependentes(doc, cat_tem["sql"], cat_tem["odi"], cat)
    for v in dependentes:
        if v["situacao"] not in ("pendente", "parcial"):
            continue
        fonte = (v.get("fontes") or [""])[0]
        out.append({**base, "codigo": "DOC-DEP-" + v["tipo_objeto"], "titulo": f"Não verificado: {v['verificacao']}",
                    "classificacao": "nao_verificado", "severidade": "info", "objeto": v["objeto"],
                    "artefato_id": art_de(fonte), "linha": int(fonte.split(":")[1]) if fonte.count(":") == 1 and fonte.split(":")[1].isdigit() else None,
                    "evidencia": ("Citado na documentação" + (f" ({', '.join(v['fontes'])})" if v.get("fontes") else "") + "; "
                                  + ("implementação não rastreável automaticamente nos artefatos enviados." if v["situacao"] == "parcial"
                                     else "o artefato técnico correspondente não foi enviado.")),
                    "justificativa": "Verificação técnica dependente de artefato. Não há reprovação nem conformidade declarada.",
                    "recomendacao": "Requer: " + " ou ".join(v["requer"]) + "."})
    return out, dependentes



class AgenteDocumentador:
    nome = "documentador"
    descricao = "Produz a documentação técnica no padrão QA Local (Markdown na tela e Word timbrado)."

    def executar(self, ctx: ContextoExecucao) -> ResultadoAgente:
        res = ResultadoAgente(self.nome)
        aprovadas = list(ctx.db.scalars(select(Regra).where(Regra.status == "aprovada", Regra.ativa.is_(True)).order_by(Regra.codigo)))
        aprovadas += ctx.compartilhado.get("qa", {}).get("conformidade", [])  # aprovadas e validadas (Padrões e Regras)
        doc = docgen_modelo.construir(ctx, aprovadas)
        ctx.analise.documentacao_md = gerar_markdown(doc)
        n_sec = len(doc.secoes)
        res.mensagens.append(f"{doc.titulo}: {n_sec} seção(ões), {len(doc.imagens)} diagrama(s), {doc.pontos} ponto(s) a confirmar"
                             + (" — PRELIMINAR (sem SQL/XML)." if doc.preliminar else "."))
        try:
            dados = gerar_docx(doc, ctx.settings.docx_modelo)
            rel = f"projeto_{ctx.projeto.id}/analises/analise_{ctx.analise.id}.docx"
            get_storage().salvar_derivado(rel, dados)
            ctx.compartilhado["docx"] = {"caminho": rel, "tamanho": len(dados), "titulo": doc.titulo}
            res.mensagens.append(f"Word gerado sobre o modelo {ctx.settings.docx_modelo.name} ({len(dados) // 1024} KB).")
        except Exception as e:  # o Markdown continua disponível
            res.status = "aviso"
            res.mensagens.append(f"Word não gerado: {type(e).__name__}: {e}")
        if not doc.imagens and any(f for f in doc.secoes if "Fatos" in f.titulo):
            res.mensagens.append("Diagramas não gerados (Pillow ausente ou fatos sem dimensões).")
        return res


class AgenteRevisor:
    nome = "revisor"
    descricao = "Consolida resultados, identifica inconsistências e apresenta pendências."

    def executar(self, ctx: ContextoExecucao) -> ResultadoAgente:
        res = ResultadoAgente(self.nome)
        pend: list[dict] = []
        arts = ctx.compartilhado.get("artefatos", [])
        qa = ctx.compartilhado.get("qa", {})
        for a in arts:
            if a.status_extracao in ("erro", "nao_suportado"):
                pend.append({"prioridade": "alta", "tipo": "ingestao", "descricao": f"Artefato '{a.nome_original}': {a.mensagem}"})
            elif a.status_extracao == "parcial" and a.tipo_detectado in ("sql", "odi_xml"):
                pend.append({"prioridade": "media", "tipo": "ingestao", "descricao": f"Extração parcial de '{a.nome_original}': {a.mensagem}"})
        for a in qa.get("achados", []):
            if a["classificacao"] == "erro_comprovado":
                pend.append({"prioridade": "alta", "tipo": "erro_tecnico", "descricao": f"[{a['codigo']}] {a['titulo']} — {a.get('objeto', '')}"})
            elif a["classificacao"] == "nao_conforme":
                pend.append({"prioridade": "alta", "tipo": "padrao_oficial", "descricao": f"[{a['codigo']}] {a['titulo']} — {a.get('objeto', '')}"})
        nv = [a for a in qa.get("achados", []) if a["classificacao"] == "nao_verificado" and a["origem"] == "diagnostico"]
        if nv:
            pend.append({"prioridade": "media", "tipo": "informacao_insuficiente",
                         "descricao": f"{len(nv)} verificação(ões) técnica(s) sem informação suficiente (DDL ausente, MCP desabilitado ou heurística)."})
        doc = ctx.compartilhado.get("documental") or {}
        for c in doc.get("completude", []):
            if not c["presente"]:
                pend.append({"prioridade": {"alta": "alta", "media": "media"}.get(c["importancia"], "baixa"), "tipo": "documentacao_ausente",
                             "descricao": f"Documentar: {c['item']}."})
        for i in doc.get("inconsistencias", []):
            pend.append({"prioridade": "media", "tipo": "inconsistencia_documental", "descricao": f"{i['titulo']} — {i['evidencia']}"})
        deps = [v for v in qa.get("verificacoes_dependentes", []) if v["situacao"] in ("pendente", "parcial")]
        if deps:
            por_req = Counter(r for v in deps for r in v["requer"][:1])
            pend.append({"prioridade": "media", "tipo": "artefatos_tecnicos",
                         "descricao": f"{len(deps)} verificação(ões) técnica(s) aguardam artefatos: "
                                      + ", ".join(f"{k} ({q})" for k, q in por_req.most_common()) + "."})
        if doc and not qa.get("tem_tecnico"):
            pend.append({"prioridade": "info", "tipo": "escopo_analise",
                         "descricao": "Projeto com documentação apenas: QA técnico não executado; envie SQL/DDL e/ou XML ODI para a validação técnica."})
        cat = ctx.compartilhado.get("catalogo")
        if cat:
            sem_com = [t["nome"] for t in cat.tabelas.values() if not t.get("comentario")]
            if sem_com:
                pend.append({"prioridade": "baixa", "tipo": "documentacao",
                             "descricao": f"{len(sem_com)} tabela(s) sem COMMENT ON TABLE: {', '.join(sem_com[:10])}"})
        if not doc:
            pend.append({"prioridade": "baixa", "tipo": "contexto",
                         "descricao": "Nenhum documento de contexto (objetivo, regras de negócio) anexado: análise documental não executada."})
        ia = ctx.compartilhado.get("ia") or {}
        if doc and not ia.get("utilizada"):
            pend.append({"prioridade": "info", "tipo": "limitacao_ia",
                         "descricao": "Interpretação documental feita só por heurísticas; IA desabilitada ou não autorizada: " + (ia.get("erro") or ia.get("motivo") or "").rstrip(".") + "."})
        ordem = {"alta": 0, "media": 1, "baixa": 2, "info": 3}
        pend.sort(key=lambda p: ordem.get(p["prioridade"], 9))
        ctx.analise.pendencias = pend
        cont = Counter(p["prioridade"] for p in pend)
        res.mensagens.append(f"{len(pend)} pendência(s): " + ", ".join(f"{k}={v}" for k, v in cont.items()))
        res.dados = {"pendencias": len(pend)}
        return res
