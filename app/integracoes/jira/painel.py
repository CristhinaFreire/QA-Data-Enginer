"""Painel do projeto JIRA (v0.8.0): visão geral, andamento, documentação vinculada e resumo sob demanda.

Autorização de EXIBIÇÃO, separada da importação (decisão 1 de 18/11/2026):
  * vale para TODAS as issues dos projetos aprovados (inclusive concluídas), mas só METADADOS de campos fixos
    (``escopo.CAMPOS_EXIBICAO``): nunca descrição, comentários ou anexos;
  * nada daqui vira candidato de importação nem é baixado; a descoberta/importação continua em ``jira.descoberta``,
    restrita à regra de 2026 (``escopo.jql``);
  * o id do projeto passa por ``escopo.projeto_autorizado`` ANTES de qualquer chamada e o projeto lido por
    ``escopo.exigir_projeto`` (categoria 10011, exclusões); auditoria ``escopo_exibicao``.

Decisões finais de acompanhamento (18/11/2026): responsáveis exibidos quando ``JIRA_EXIBIR_RESPONSAVEL=true`` (campo
``assignee``, nunca o relator); datas dos próprios cards (10049, 10050, 10696); **nenhum comentário é consultado** (nem
Status Report nem Pontos de Atenção); acompanhamento em Concluído / Em andamento / Planejado pelo status de cada card.
"""
from __future__ import annotations

import hashlib
import json
import re
import time

from .. import auditoria, configuracao
from ..contratos import IntegracaoErro
from . import escopo, estrutura, vinculo
from .cliente import ClienteJira

CATEGORIA_STATUS = {2: "a_fazer", 4: "em_andamento", 3: "concluida"}
ROTULO_CATEGORIA = {"a_fazer": "A fazer", "em_andamento": "Em andamento", "concluida": "Concluída"}
ROTULO_SITUACAO = {"concluido": "Concluído", "em_andamento": "Em andamento", "planejado": "Planejado"}
_OBJETIVO = re.compile(r"^\W*objetivo\W*[:\-–]\s*(.+)$", re.I)


def _modo(cli: ClienteJira) -> str:
    return "simulado" if cli.simulado else cli.cfg.modo


def _projeto(cli: ClienteJira, projeto_id: str, rg) -> dict:
    pid = escopo.projeto_autorizado(projeto_id, rg)
    try:
        p = cli.projeto(pid)
    except IntegracaoErro as e:
        if e.codigo in ("nao_encontrado", "sem_permissao"):
            raise IntegracaoErro(f"Projeto {pid} não está visível para a conta de serviço.", "bloqueado") from e
        raise
    escopo.exigir_projeto(p, "Exibição", rg)
    if str(p.get("id")) != pid:
        raise IntegracaoErro("O JIRA devolveu outro projeto para o id solicitado.", "bloqueado")
    return p


def objetivo(descricao: str) -> str | None:
    """Texto da linha *Objetivo:* da descrição do espaço (padrão da equipe). Nada é inventado: sem a linha, ``None``."""
    for linha in str(descricao or "").splitlines():
        m = _OBJETIVO.match(linha.replace("*", "").strip())
        if m:
            return m.group(1).strip()[:600]
    return None


def visao_geral(projeto_id: str, *, usuario: str = "", cliente: ClienteJira | None = None) -> dict:
    cli = cliente or ClienteJira()
    rg = escopo.regra()
    try:
        p = _projeto(cli, projeto_id, rg)
        escopo.auditar("exibicao", usuario=usuario, alvo=f"projeto {p['id']}", modo=_modo(cli), rg=rg, extra={"leitura": "visao_geral"})
        ref = escopo.referencia(str(p["id"]))
        blocos = estrutura.blocos_descricao(p.get("description"))
        return {"id": str(p["id"]), "chave": p.get("key"), "nome": p.get("name"), "chave_na_aprovacao": ref["chave"],
                "beneficios": blocos["beneficios"], "riscos": blocos["riscos"],
                "descricao_padrao": {"objetivo": bool(blocos["objetivo"]), "beneficios": bool(blocos["beneficios"]),
                                     "riscos": bool(blocos["riscos"]), "documentacao": blocos["documentacao_presente"]},
                "referencia": ref, "dados_ficticios": cli.simulado, "fonte_dados": "simulador" if cli.simulado else "jira_corporativo",
                "objetivo": blocos["objetivo"] or objetivo(p.get("description")),
                "objetivo_fonte": "descrição do espaço JIRA (bloco “Objetivo”, seção 10 do padrão)",
                "categoria": (p.get("projectCategory") or {}).get("name"), "url_jira": f"{cli.site_web}/browse/{p.get('key')}",
                "simulado": cli.simulado, "versao_regra": escopo.VERSAO_REGRA}
    finally:
        if cliente is None:
            cli.fechar()


def _metadados(i: dict, cli: ClienteJira, rg) -> dict:
    """Projeção FIXA dos campos permitidos para exibição (descarta tudo o mais que a resposta trouxer)."""
    f = i.get("fields") or {}
    st = f.get("status") or {}
    cat = CATEGORIA_STATUS.get((st.get("statusCategory") or {}).get("id"), "a_fazer")
    pai = f.get("parent") or {}
    tipo = (f.get("issuetype") or {}).get("name") or ""
    nivel = estrutura.nivel(f.get("issuetype"))
    resp = f.get(escopo.CAMPO_RESPONSAVEL) if escopo.exibir_responsavel() else None
    return {"id": str(i.get("id")), "chave": i.get("key"), "resumo": (f.get("summary") or "")[:300], "tipo": tipo,
            "nivel": nivel, "pai": pai.get("key"),
            "status": st.get("name"), "categoria": cat,
            "epico": pai.get("key"),          # pai direto (compatibilidade da lista "etapas"); a hierarquia está em "estrutura"
            "epico_resumo": ((pai.get("fields") or {}).get("summary") or "")[:200] or None,
            "criada": f.get("created"), "atualizada": f.get("updated"), "concluida_em": f.get("resolutiondate"),
            "resolucao": (f.get("resolution") or {}).get("name"), "etiquetas": [str(x) for x in f.get("labels") or []][:20],
            "datas": estrutura.datas(f), "fase_entrega": estrutura.fase_entrega(f.get(estrutura.CAMPO_FASE_PROJETO), f.get("summary")),
            "responsavel": (resp or {}).get("displayName") if escopo.exibir_responsavel() else None,
            "prazo": f.get("duedate"), "url": cli.url_issue(i.get("key")),
            "elegivel_importacao": not escopo.motivos_bloqueio(i, rg)}


def andamento(projeto_id: str, *, usuario: str = "", cliente: ClienteJira | None = None) -> dict:
    cli = cliente or ClienteJira()
    rg = escopo.regra()
    try:
        p = _projeto(cli, projeto_id, rg)
        pid = str(p["id"])
        q = escopo.jql_exibicao(pid, rg)
        campos = ",".join(escopo.CAMPOS_EXIBICAO + (escopo.TEAM_CAMPO, escopo.EQUIPE_CAMPO)
                          + ((escopo.CAMPO_RESPONSAVEL,) if escopo.exibir_responsavel() else ()))
        brutas = cli.buscar(q + " ORDER BY updated DESC", escopo.LIMITE_EXIBICAO, campos=campos)
        issues, descartadas = [], 0
        for i in brutas:                                     # defesa: só issues do projeto pedido e fora das exclusões
            if str(((i.get("fields") or {}).get("project") or {}).get("id")) != pid or i.get("key") in escopo.ISSUES_BLOQUEADAS:
                descartadas += 1
                continue
            issues.append(_metadados(i, cli, rg))
        por_cat = {k: 0 for k in ROTULO_CATEGORIA}
        por_status: dict[str, int] = {}
        for i in issues:
            por_cat[i["categoria"]] += 1
            por_status[i["status"] or "—"] = por_status.get(i["status"] or "—", 0) + 1
        epicos = {i["chave"]: i for i in issues if i["tipo"].lower() in ("epic", "épico", "epico")}
        etapas: dict[str, dict] = {}
        for i in issues:
            if i["tipo"].lower() in ("epic", "épico", "epico"):
                continue
            k = i["epico"] or ""
            e = etapas.setdefault(k, {"epico": k or None, "resumo": (epicos.get(k) or {}).get("resumo") or i["epico_resumo"]
                                      or ("Sem épico" if not k else None),
                                      "status_epico": (epicos.get(k) or {}).get("status"), "url": cli.url_issue(k) if k else None,
                                      "a_fazer": 0, "em_andamento": 0, "concluida": 0})
            e[i["categoria"]] += 1
        for k, ep in epicos.items():
            etapas.setdefault(k, {"epico": k, "resumo": ep["resumo"], "status_epico": ep["status"], "url": ep["url"],
                                  "a_fazer": 0, "em_andamento": 0, "concluida": 0})
        concluidas = sorted((i for i in issues if i["categoria"] == "concluida"),
                            key=lambda i: i["concluida_em"] or i["atualizada"] or "", reverse=True)
        execucao = [i for i in issues if i["categoria"] == "em_andamento"]
        afazer = [i for i in issues if i["categoria"] == "a_fazer"]
        escopo.auditar("exibicao", usuario=usuario, alvo=f"projeto {pid}", jql_usada=q, incluidas=len(issues),
                       modo=_modo(cli), rg=rg, extra={"leitura": "andamento", "campos": list(escopo.CAMPOS_EXIBICAO),
                                                      "descartadas_defesa": descartadas,
                                                      "por_categoria": por_cat})
        return {"projeto": {"id": pid, "chave": p.get("key"), "nome": p.get("name")}, "simulado": cli.simulado,
                "total": len(issues), "por_categoria": por_cat, "rotulos": ROTULO_CATEGORIA,
                "por_status": dict(sorted(por_status.items(), key=lambda x: -x[1])),
                "etapas": sorted(etapas.values(), key=lambda e: (e["epico"] is None, e["epico"] or "")),
                "em_execucao": execucao[:200], "concluidas": concluidas[:50], "a_fazer": afazer[:30],
                "elegiveis_importacao": sum(1 for i in issues if i["elegivel_importacao"]),
                "estrutura": estrutura.montar(issues),
                "responsavel_exibido": escopo.exibir_responsavel(),
                "limite_atingido": len(brutas) >= escopo.LIMITE_EXIBICAO,
                "aviso": "Somente metadados para acompanhamento (sem descrição, comentários ou anexos). "
                         + (f"A importação alcança as issues criadas {escopo.periodo_texto()} em andamento e, de qualquer ano e situação, "
                            "as demandas vinculadas a um projeto do QA (somente simulador)."
                            if escopo.regra_importacao() == "ampliada" else
                            f"A importação continua restrita às issues criadas {escopo.periodo_texto()} em andamento do escopo aprovado.")}
    finally:
        if cliente is None:
            cli.fechar()


def estado_integracao() -> dict:
    """De onde vêm os dados da tela: simulador, JIRA corporativo ou nenhuma fonte. Nunca declara sucesso sem consulta."""
    cfg = configuracao.jira()
    if cfg.modo == "simulado":
        return {"modo": "simulado", "fonte_dados": "simulador", "consulta_real": False, "disponivel": True, "pendencias": [],
                "mensagem": "Modo simulado (JIRA_MODO=simulado): nomes, situação, issues, andamento e documentação vêm do "
                            "SIMULADOR e são FICTÍCIOS. A plataforma não está consultando o JIRA corporativo."}
    if cfg.modo == "desabilitado":
        return {"modo": "desabilitado", "fonte_dados": "nenhuma", "consulta_real": False, "disponivel": False, "pendencias": [],
                "mensagem": "Consulta ao JIRA indisponível: a integração está desabilitada (JIRA_MODO=desabilitado). "
                            "Abaixo, só a identificação registrada na aprovação dos projetos."}
    pend = cfg.pendencias()
    if pend:
        return {"modo": "ativo", "fonte_dados": "nenhuma", "consulta_real": False, "disponivel": False, "pendencias": pend,
                "mensagem": "A conexão institucional com o JIRA corporativo não está configurada. Nenhum dado foi consultado; "
                            "a configuração depende do administrador Atlassian (conta de serviço) e de autorização institucional."}
    return {"modo": "ativo", "fonte_dados": "jira_corporativo", "consulta_real": True, "disponivel": True, "pendencias": [],
            "mensagem": "Conexão institucional configurada com o JIRA corporativo (somente leitura, escopo aprovado). Os dados "
                        "são consultados ao abrir cada projeto; se a consulta falhar, a tela mostra o motivo e nenhum dado é exibido."}


def _sem_consulta(estado: dict, motivo: str | None = None) -> dict:
    """Lista dos 19 ids aprovados só com a identificação de referência — situação 'não consultado'."""
    projetos = [{"id": pid, "chave": escopo.REFERENCIA[pid]["chave"], "nome": None, "referencia": escopo.referencia(pid),
                 "situacao": "nao_consultado", "motivos": [], "issues_elegiveis": 0, "dados_ficticios": False, "url": None,
                 "vinculo": None} for pid in sorted(escopo.PROJETOS_APROVADOS, key=int)]
    return {"versao_regra": escopo.VERSAO_REGRA, "simulado": False, "fonte_dados": "nenhuma", "projetos": projetos,
            "estado": {**estado, **({"consulta_real": False, "disponivel": False, "fonte_dados": "nenhuma",
                                     "mensagem": motivo} if motivo else {})},
            "total_issues_elegiveis": 0, "bloqueadas_por_motivo": {}, "bloqueadas_por_motivo_texto": {}, "sugestoes_nao_aprovadas": 0}


def selecao(*, usuario: str = "", cliente: ClienteJira | None = None) -> dict:
    """Os projetos aprovados com situação no escopo e situação do vínculo SharePoint (para a tela de escolha).
    Sem fonte disponível (desabilitado, configuração incompleta ou falha de comunicação), devolve os 19 ids com a
    identificação de referência e o estado da integração — nunca uma consulta simulada como se fosse real."""
    from .descoberta import listar_projetos
    estado = estado_integracao()
    if cliente is None and not estado["disponivel"]:
        auditoria.registrar("jira", "consulta_indisponivel", resultado="indisponivel", modo=estado["modo"], usuario=usuario,
                            detalhes={"pendencias": len(estado["pendencias"])})
        return _sem_consulta(estado)
    cli = cliente or ClienteJira()
    try:
        try:
            base = listar_projetos(usuario=usuario, cliente=cli)
        except IntegracaoErro as e:
            if cli.simulado:
                raise
            auditoria.registrar("jira", "consulta_indisponivel", resultado="erro", modo=estado["modo"], usuario=usuario,
                                detalhes={"codigo": e.codigo})
            return _sem_consulta(estado, f"Consulta ao JIRA corporativo falhou ({e.codigo}): {e}. Nenhum dado foi exibido como consultado.")
        base["estado"] = estado
        for p in base["projetos"]:
            if p["situacao"] in ("nao_visivel", "nao_simulado", "bloqueado", "erro"):
                p["vinculo"] = None
                continue
            try:
                v = vinculo.resolver(p["id"], cliente=cli, usuario=usuario)
                p["vinculo"] = {"situacao": v["situacao"], "situacao_texto": v["situacao_texto"], "fonte": v["fonte"],
                                "pasta": (v["pasta"] or {}).get("caminho")}
            except IntegracaoErro as e:
                p["vinculo"] = {"situacao": "erro", "situacao_texto": f"Não verificado: {e}", "fonte": None, "pasta": None}
        return base
    finally:
        if cliente is None:
            cli.fechar()


# ------------------------------------------------------------------ documentação: pastas por etapa e Contexto para IA
def _pasta_validada(projeto_id: str, usuario: str, cliente) -> tuple[dict, dict | None]:
    """Vínculo relido agora (sem cache). Só uma pasta VALIDADA no Graph é navegada; senão devolve o motivo."""
    v = vinculo.resolver(projeto_id, cliente=cliente, usuario=usuario, fresco=True, auditar=False)
    return v, (v["pasta"] if v["permite_descoberta"] else None)


def _indisponivel(v: dict) -> dict:
    return {"situacao": "nao_consultado", "vinculo": {k: v.get(k) for k in ("situacao", "situacao_texto", "fonte", "detalhe")},
            "motivo": "Documentação não consultada: " + (v.get("detalhe") or v.get("situacao_texto") or "sem pasta validada")
                      + (" — integração SharePoint indisponível nesta instalação." if v.get("situacao") == "nao_verificado" else "")}


def documentos(projeto_id: str, *, usuario: str = "", cliente: ClienteJira | None = None) -> dict:
    """Pastas de primeiro nível da pasta vinculada (com a etapa de cada uma) e o índice do Contexto para IA (sem ler
    conteúdo). Só GET no Graph, dentro da pasta vinculada; nada é gravado."""
    from ..sharepoint import contexto
    from ..sharepoint.cliente import ClienteGraph
    v, pasta = _pasta_validada(projeto_id, usuario, cliente)
    if not pasta:
        return _indisponivel(v)
    g = ClienteGraph()
    try:
        pastas = contexto.estrutura_pastas(pasta, g)
        ctx = contexto.localizar(pasta, g)
    finally:
        g.fechar()
    ctx.pop("_ids", None)
    presentes = {p["etapa_id"] for p in pastas if p["etapa_id"]}
    auditoria.registrar("sharepoint", "documentos_projeto", usuario=usuario, alvo=f"projeto {v['projeto_id']}",
                        modo=configuracao.modo("sharepoint"), detalhes={"pastas": len(pastas), "contexto": ctx["situacao"]})
    return {"situacao": "consultado", "pasta": pasta, "fonte_vinculo": v["fonte"], "fonte_vinculo_texto": v["fonte_texto"],
            "pastas": pastas, "grupos": list(estrutura.GRUPOS_DOCUMENTOS), "contexto": ctx,
            "pastas_obrigatorias_ausentes": [estrutura.POR_ID[e[0]]["nome"] for e in estrutura.ETAPAS if e[3] and e[0] not in presentes],
            "simulado": bool(v.get("simulado"))}


def contexto_arquivo(projeto_id: str, arquivo: str, *, usuario: str = "", cliente: ClienteJira | None = None) -> dict:
    """Leitura SOB DEMANDA de um arquivo do Contexto para IA (só memória; não importa, não altera)."""
    from ..sharepoint import contexto
    from ..sharepoint.cliente import ClienteGraph
    v, pasta = _pasta_validada(projeto_id, usuario, cliente)
    if not pasta:
        raise IntegracaoErro(_indisponivel(v)["motivo"], "indisponivel" if v.get("situacao") == "nao_verificado" else "bloqueado")
    g = ClienteGraph()
    try:
        r = contexto.ler(pasta, arquivo, g)
    finally:
        g.fechar()
    auditoria.registrar("sharepoint", "contexto_leitura", usuario=usuario, alvo=f"projeto {v['projeto_id']}",
                        modo=configuracao.modo("sharepoint"), detalhes={"arquivo": r["arquivo"], "bytes": len(r["texto"].encode()),
                                                                         "persistido": False})
    return {**r, "simulado": bool(v.get("simulado"))}


# ------------------------------------------------------------------ resumo do projeto (decisão 5)
SISTEMA_RESUMO = """Você resume o andamento de um projeto de dados da QA Local a partir de METADADOS do JIRA.
Use SOMENTE as evidências entre <evidencias> (projeto e issues: chave, resumo, tipo, status, épico, datas).
Não invente issues, prazos, pessoas, objetos de banco ou decisões. Não trate hipótese como fato.
Classifique cada item como "inferencia" (conclusão a partir das evidências citadas) ou "hipotese" (possível risco ou
lacuna a validar com a equipe). Fatos do JIRA já são apresentados à parte; não os repita.
Responda APENAS com JSON: {"itens": [{"tipo": "inferencia|hipotese", "categoria": "explicacao|inconsistencia|recomendacao",
"texto": "...", "evidencias": ["E1"]}], "limitacoes": ["..."]}"""


def _fatos(visao: dict, anda: dict) -> list[dict]:
    """Fatos determinísticos extraídos do JIRA, cada um com referência verificável."""
    url_proj = visao["url_jira"]
    pc = anda["por_categoria"]
    fatos = [{"texto": f"O projeto {visao['chave']} tem {anda['total']} issue(s): {pc['concluida']} concluída(s), "
                       f"{pc['em_andamento']} em andamento e {pc['a_fazer']} a fazer.",
              "referencias": [{"rotulo": f"{visao['chave']} no JIRA", "url": url_proj}]}]
    if visao.get("objetivo"):
        fatos.append({"texto": f"Objetivo registrado no espaço JIRA: {visao['objetivo']}",
                      "referencias": [{"rotulo": "descrição do espaço", "url": url_proj}]})
    for e in [x for x in anda["etapas"] if x["epico"]][:8]:
        fatos.append({"texto": f"Etapa {e['epico']} — {e['resumo'] or 'sem título'}: {e['concluida']} concluída(s), "
                               f"{e['em_andamento']} em andamento, {e['a_fazer']} a fazer.",
                      "referencias": [{"rotulo": e["epico"], "url": e["url"]}]})
    for i in anda["em_execucao"][:10]:
        fatos.append({"texto": f"{i['chave']} ({i['tipo']}) está em “{i['status']}”: {i['resumo']}",
                      "referencias": [{"rotulo": i["chave"], "url": i["url"]}]})
    return fatos


def _evidencias(visao: dict, anda: dict, max_evid: int) -> list[dict]:
    """Evidências para a IA: o projeto, as etapas (épicos fora da Gestão) e os cards de cada etapa. A Gestão
    do Projeto é transversal e não entra como "etapa em execução"."""
    evid = [{"id": "", "tipo": "jira_projeto", "fonte": "jira", "referencia": visao["chave"], "url": visao["url_jira"],
             "texto": f"Projeto {visao['chave']} — {visao['nome']}. Objetivo: {visao.get('objetivo') or 'não informado'}. "
                      f"Totais: {json.dumps(anda['por_categoria'], ensure_ascii=False)}."}]
    est = anda.get("estrutura") or {}
    blocos = est.get("etapas") or []
    if blocos:
        for b in blocos:
            ep = b["epico"]
            hp = b["historias_por_situacao"]
            evid.append({"id": "", "tipo": "jira_etapa", "fonte": "jira", "referencia": ep["chave"], "url": ep["url"],
                         "texto": f"Etapa {b['etapa']['nome']} (épico {ep['chave']}): status do épico {ep['status']} "
                                  f"({ROTULO_SITUACAO[b['situacao']]}); histórias: {hp['concluido']} concluída(s), "
                                  f"{hp['em_andamento']} em andamento, {hp['planejado']} planejada(s); prazo vigente "
                                  f"{ep['datas']['prazo_vigente'] or 'não definido'}."})
            for h in b["historias"]:
                for f in (h["subtarefas"] or [h]):
                    evid.append({"id": "", "tipo": "jira_issue", "fonte": "jira", "referencia": f["chave"], "url": f["url"],
                                 "categoria_status": f["categoria"],
                                 "texto": f"{f['chave']} | {f['tipo']} | status {f['status']} ({ROTULO_CATEGORIA[f['categoria']]}) | "
                                          f"épico {ep['chave']} ({b['etapa']['nome']}) | atualizada {str(f['atualizada'] or '')[:10]} | "
                                          f"{f['resumo']}"})
    else:
        for i in anda["em_execucao"] + anda["concluidas"][:20] + anda["a_fazer"][:10]:
            evid.append({"id": "", "tipo": "jira_issue", "fonte": "jira", "referencia": i["chave"], "url": i["url"],
                         "categoria_status": i["categoria"],
                         "texto": f"{i['chave']} | {i['tipo']} | status {i['status']} ({ROTULO_CATEGORIA[i['categoria']]}) | "
                                  f"épico {i['epico'] or '—'} | atualizada {str(i['atualizada'] or '')[:10]} | {i['resumo']}"})
    evid = evid[:max_evid]
    for n, e in enumerate(evid, start=1):
        e["id"] = f"E{n}"
    return evid


def _ref(card: dict | None) -> list[dict]:
    return [{"rotulo": card["chave"], "url": card.get("url")}] if card and card.get("chave") else []


def _br(d: str | None) -> str | None:
    """Data ISO (aaaa-mm-dd) no formato brasileiro, sem conversão de fuso."""
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", d or "")
    return f"{m.group(3)}/{m.group(2)}/{m.group(1)}" if m else d


def _secoes(visao: dict, anda: dict, docs: dict | None, ctx: dict[str, dict]) -> tuple[dict, list[str]]:
    """Seções do resumo com FATOS (cada um com fonte: card JIRA ou documento) e a lista do que não pôde ser consultado."""
    est = anda["estrutura"]
    url = visao["url_jira"]
    proj = [{"rotulo": f"{visao['chave']} (espaço JIRA)", "url": url}]
    ausentes: list[str] = []
    S = {k: [] for k in ("objetivo", "situacao_atual", "entregas_concluidas", "em_execucao", "proximos_passos",
                         "pendencias_riscos", "documentacao", "pontos_qa")}

    def doc(nome: str) -> list[dict]:
        c = ctx.get(nome)
        return [{"rotulo": c["caminho"], "url": c.get("web_url")}] if c else []
    if visao.get("objetivo"):
        S["objetivo"].append({"texto": visao["objetivo"], "referencias": proj})
    else:
        ausentes.append("Objetivo não informado na descrição do espaço JIRA.")
    ac = est["acompanhamento"]

    def cont(c: dict) -> str:
        return f"{c['concluido']} concluído(s), {c['em_andamento']} em andamento e {c['planejado']} planejado(s)"
    S["situacao_atual"].append({"texto": f"Épicos (sem a Gestão): {cont(ac['epicos'])}; histórias: {cont(ac['historias'])}"
                                         + (f"; etapa(s) em andamento: {', '.join(est['etapas_em_andamento'])}" if est["etapas_em_andamento"] else "")
                                         + f"; período registrado nos épicos: {_br(est['datas']['inicio']) or 'sem Data Inicial'} a "
                                           f"{_br(est['datas']['data_final']) or est['datas']['data_final_texto']}.", "referencias": proj})
    if ctx.get("99_Resumo_Executivo.md"):
        S["situacao_atual"].append({"texto": "Resumo executivo registrado (trecho): "
                                             + re.sub(r"\s+", " ", re.sub(r"(?im)^atualizado em.*$|^#.*$", "", ctx["99_Resumo_Executivo.md"]["texto"])).strip()[:600],
                                    "referencias": doc("99_Resumo_Executivo.md")})
    for b in est["etapas"]:
        ep = b["epico"]
        if b["situacao"] == "concluido":
            S["entregas_concluidas"].append({"texto": f"Etapa concluída: {b['etapa']['nome']} (épico em “{ep['status']}”).",
                                             "referencias": _ref(ep)})
        else:
            for h in b["historias"]:
                if h["situacao"] == "concluido":
                    S["entregas_concluidas"].append({"texto": f"História concluída em {b['etapa']['nome']}: {h['resumo']}.",
                                                     "referencias": _ref(h)})
        for h in b["historias"]:
            if h["situacao"] == "em_andamento":
                S["em_execucao"].append({"texto": f"{h['chave']} em “{h['status']}” ({b['etapa']['nome']}): {h['resumo']}"
                                                  + (f" — responsável: {h['responsavel'] or 'não atribuído'}" if anda.get("responsavel_exibido") else "")
                                                  + (f" (prazo vigente {_br(h['datas']['prazo_vigente'])})" if h["datas"]["prazo_vigente"] else ""),
                                         "referencias": _ref(h)})
    atual = next((b for b in est["etapas"] if b["situacao"] == "em_andamento"), None)
    prox = next((b for b in est["etapas"] if b["situacao"] == "planejado"), None)
    for b in [x for x in (atual, prox) if x]:
        for h in b["historias"]:
            if h["situacao"] == "planejado":
                S["proximos_passos"].append({"texto": f"Planejado no JIRA ({b['etapa']['nome']}): {h['resumo']}"
                                                      + (f" — prazo {_br(h['datas']['prazo_vigente'])}" if h["datas"]["prazo_vigente"] else ""),
                                             "referencias": _ref(h)})
    for nome, chave, aberto in (("03_Pendencias.md", "pendencias", ("Aberto", "Em andamento")), ("04_Riscos.md", "riscos", ("Ativo",))):
        c = ctx.get(nome)
        if c:
            for it in c.get("itens") or []:
                if it.get("situacao") in aberto or it.get("situacao") is None:
                    S["pendencias_riscos"].append({"texto": it["linha"], "referencias": doc(nome)})
    for r in visao.get("riscos") or []:
        S["pendencias_riscos"].append({"texto": f"Risco registrado no espaço JIRA: {r}.", "referencias": proj})
    if docs and docs.get("situacao") == "consultado":
        S["documentacao"].append({"texto": "Pastas do projeto: " + ", ".join(p["pasta"] for p in docs["pastas"]) + ".",
                                  "referencias": [{"rotulo": docs["pasta"]["caminho"], "url": docs["pasta"].get("web_url")}]})
        cx = docs["contexto"]
        if cx.get("situacao") == "ausente":
            ausentes.append(f"Contexto para IA: {cx.get('motivo')}")
        for nome in cx.get("ausentes") or []:
            ausentes.append(f"{nome} não existe no Contexto para IA do projeto (não foi criado pela plataforma).")
        for a in cx.get("arquivos") or []:
            if a["presente"] and a["arquivo"] != "00_LEIA-ME.md" and a["arquivo"] not in ctx:
                ausentes.append(f"{a['arquivo']} existe mas não pôde ser lido (limite ou permissão).")
        S["documentacao"].append({"texto": f"Contexto para IA: {cx['situacao']}"
                                           + (f" (ausentes: {', '.join(cx['ausentes'])})" if cx.get("ausentes") else "") + ".",
                                  "referencias": [{"rotulo": cx.get("pasta_contexto") or "Contexto para IA", "url": None}]})
    else:
        ausentes.append((docs or {}).get("motivo") or "Documentação do SharePoint não consultada.")
    conf = est["conformidade"]
    if conf["etapas_obrigatorias_ausentes"]:
        S["pontos_qa"].append({"texto": "Etapas obrigatórias sem épico: " + ", ".join(conf["etapas_obrigatorias_ausentes"]) + ".",
                               "referencias": proj})
    if conf["epicos_sem_data_final"]:
        S["pontos_qa"].append({"texto": "Épicos sem Data Final: " + ", ".join(conf["epicos_sem_data_final"])
                                        + " — a data final do projeto fica \"A definir\".", "referencias": proj})
    ajustados = [b for b in est["etapas"] if b["epico"]["datas"]["prazo_ajustado"]]
    for b in ajustados:
        d = b["epico"]["datas"]
        S["pontos_qa"].append({"texto": f"Prazo ajustado em {b['etapa']['nome']}: Data Final {_br(d['data_final'])} → Data Final "
                                        f"Ajustada {_br(d['data_final_ajustada'])} (motivo: {d['motivo_ajuste']}).", "referencias": _ref(b["epico"])})
    for b in est["etapas"]:
        if b.get("observacao"):
            S["pontos_qa"].append({"texto": f"{b['etapa']['nome']}: {b['observacao']}", "referencias": _ref(b["epico"])})
    qa = next((b for b in est["etapas"] if b["etapa"]["id"] == "qualidade"), None)
    if qa:
        S["pontos_qa"].append({"texto": f"Etapa Qualidade e Segurança dos Dados: {ROTULO_SITUACAO[qa['situacao']]} "
                                        f"(status “{qa['epico']['status']}”).",
                               "referencias": _ref(qa["epico"])})
    if ctx.get("05_Fontes_e_Qualidade.md"):
        S["pontos_qa"].append({"texto": "Fontes e qualidade registradas (trecho): "
                                        + re.sub(r"\s+", " ", ctx["05_Fontes_e_Qualidade.md"]["texto"])[:400],
                               "referencias": doc("05_Fontes_e_Qualidade.md")})
    return S, ausentes


def resumo(projeto_id: str, *, usuario: str = "", cliente: ClienteJira | None = None, provedor=None) -> dict:
    """Acionado explicitamente pelo desenvolvedor. Fatos do JIRA (determinísticos, com referências) + interpretação da
    IA (inferências e hipóteses, validadas e rotuladas). Usa SÓ metadados autorizados para exibição."""
    from ..ia import interpretacao, provedor as prov
    cli = cliente or ClienteJira()
    try:
        visao = visao_geral(projeto_id, usuario=usuario, cliente=cli)
        anda = andamento(projeto_id, usuario=usuario, cliente=cli)
        try:
            docs = documentos(projeto_id, usuario=usuario, cliente=cli)
        except IntegracaoErro as e:
            docs = {"situacao": "nao_consultado", "motivo": f"Documentação não consultada: {e}"}
        ctx: dict[str, dict] = {}
        if docs.get("situacao") == "consultado":
            for a in (docs["contexto"].get("arquivos") or []):
                if a["presente"] and a["arquivo"] != "00_LEIA-ME.md":
                    try:
                        ctx[a["arquivo"]] = contexto_arquivo(projeto_id, a["arquivo"], usuario=usuario, cliente=cli)
                    except IntegracaoErro:
                        pass
    finally:
        if cliente is None:
            cli.fechar()
    secoes, ausentes = _secoes(visao, anda, docs, ctx)
    fatos = _fatos(visao, anda)
    vistos = {f["texto"] for f in fatos}
    fatos += [f for lst in secoes.values() for f in lst if f["texto"] not in vistos]
    cfg = configuracao.ia()
    p = provedor or prov.obter(cfg)
    ok, motivo = p.disponivel()
    aviso = ("Fatos: extraídos do JIRA e dos documentos do projeto, cada um com a fonte. Itens de IA: interpretações e "
             "hipóteses geradas por IA — validar.")
    if visao["simulado"]:
        aviso = "Dados FICTÍCIOS (simulador): este resumo não é um resumo corporativo validado. " + aviso
    base = {"projeto": anda["projeto"], "simulado": visao["simulado"], "fatos": fatos, "secoes": secoes, "ausentes": ausentes,
            "fontes_consultadas": {"descricao_espaco": True, "estrutura_jira": True,
                                   "comentarios": False,
                                   "sharepoint": docs.get("situacao") == "consultado", "contexto_para_ia": sorted(ctx)},
            "aviso": aviso,
            "ia": {"utilizada": False, "modo": getattr(p, "modo", cfg.modo), "provedor": p.nome, "modelo": p.modelo,
                   "itens": [], "limitacoes": []}}
    if not ok:
        base["ia"].update({"motivo": motivo, "limitacoes": [motivo, "Resumo apenas com os fatos extraídos do JIRA."]})
        return base
    evid = _evidencias(visao, anda, cfg.max_evidencias)
    for nome, c in list(ctx.items())[:6]:            # documentos do Contexto para IA (trechos), quando consultados
        if len(evid) >= cfg.max_evidencias:
            break
        evid.append({"id": f"E{len(evid) + 1}", "tipo": "sharepoint_doc", "fonte": "sharepoint", "referencia": c["caminho"],
                     "url": c.get("web_url"), "texto": re.sub(r"\s+", " ", c["texto"])[:1500]})
    mensagem = "<evidencias>\n" + json.dumps([{k: e[k] for k in ("id", "tipo", "referencia", "texto")} for e in evid],
                                             ensure_ascii=False) + "\n</evidencias>"
    t0 = time.perf_counter()
    det = {"projeto_id": anda["projeto"]["id"], "evidencias": len(evid), "provedor": p.nome, "modelo": p.modelo,
           "hash_contexto": hashlib.sha256(mensagem.encode()).hexdigest()[:16], "conteudo_enviado": "metadados (exibição)" + (" + Contexto para IA" if ctx else "")}
    try:
        texto = p.completar(SISTEMA_RESUMO, mensagem, max_tokens=2000)
    except Exception as e:  # provedor indisponível não impede a exibição dos fatos
        auditoria.registrar("ia", "resumo_projeto", resultado="erro", modo=base["ia"]["modo"], usuario=usuario,
                            alvo=f"projeto {anda['projeto']['id']}", duracao_ms=int((time.perf_counter() - t0) * 1000),
                            detalhes={**det, "erro": f"{type(e).__name__}: {e}"[:300]})
        base["ia"].update({"motivo": f"Falha do provedor de IA: {type(e).__name__}", "limitacoes": ["A IA não respondeu."]})
        return base
    conhecidos = {x.upper() for e in evid for x in interpretacao.IDENT.findall(e["texto"].upper())}
    val = interpretacao.validar_resposta(texto, evid, conhecidos)
    por_id = {e["id"]: e for e in evid}
    itens = []
    for it in val["itens"]:
        if it["tipo"] == "fato":       # fatos vêm do JIRA, não da IA: um "fato" da IA é tratado como inferência
            it["tipo"] = "inferencia"
            it["validacao"]["motivos"].append("fatos são apresentados a partir do JIRA; item da IA tratado como inferência")
        it["referencias"] = [{"evidencia": x, "rotulo": por_id[x]["referencia"], "url": por_id[x]["url"]} for x in it["evidencias"]]
        it["rotulo"] = "Gerado por IA — validar"
        itens.append(it)
    cont = {t: sum(1 for i in itens if i["tipo"] == t) for t in ("inferencia", "hipotese")}
    auditoria.registrar("ia", "resumo_projeto", resultado="ok" if val["valida"] else "resposta_invalida", modo=base["ia"]["modo"],
                        usuario=usuario, alvo=f"projeto {anda['projeto']['id']}", duracao_ms=int((time.perf_counter() - t0) * 1000),
                        detalhes={**det, "itens": len(itens), "por_tipo": cont,
                                  "rebaixados": sum(1 for i in itens if i["validacao"]["status"] == "rebaixado"), "erro": val.get("erro")})
    base["ia"].update({"utilizada": val["valida"], "itens": itens, "contagem": cont, "motivo": "" if val["valida"] else val["erro"],
                       "limitacoes": val["limitacoes"] + ([f"Resposta da IA descartada: {val['erro']}."] if not val["valida"] else []),
                       "evidencias": [{"id": e["id"], "referencia": e["referencia"], "url": e["url"]} for e in evid]})
    return base
