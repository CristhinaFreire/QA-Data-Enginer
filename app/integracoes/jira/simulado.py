"""JIRA SIMULADO — respostas controladas com dados SINTÉTICOS (nenhum dado corporativo).

Usado no modo ``simulado`` e nos testes. Servido por ``httpx.MockTransport``: o código real do cliente
(paginação, redirecionamentos, controle de host, erros HTTP) é exercitado sem sair do processo.
Host fictício ``jira.simulado.invalid`` (o domínio ``.invalid`` nunca resolve na internet).

Projetos (v0.8.0): os ids 17116, 10264, 17149, 18076, 18634, 16087, 18508, 18405 e 18574 pertencem à lista APROVADA
(``jira/escopo_aprovado.json``), mas aqui têm chaves e nomes SINTÉTICOS (SINT, SINTB…SINTH) e descrições/campo URL que
exercitam as situações do vínculo com o SharePoint simulado (vinculado, divergente, ambíguo, fora do permitido, ausente,
sem permissão); 99001 (OUTRO, outra categoria), 99002 (SINTN, categoria da equipe mas NÃO
aprovado) e 99003 (CINAV, com a issue CINAV-23 bloqueada) exercitam os bloqueios.
Cenário do projeto SINT: épico SINT-1 (em andamento) com subtarefas SINT-2/SINT-3 (elegíveis), SINT-4 (403),
SINT-5 (Pausado) e SINT-8 (concluída); SINT-6 criada em 2025; SINT-7 com Team de outra equipe; SINT-10 com Equipe de
outra equipe; vínculo para OUTRO-9 (outro projeto). A busca é DELIBERADAMENTE permissiva: devolve todas as issues do
projeto pedido, ignorando as cláusulas de escopo da JQL — prova que o backend reverifica cada issue (segunda barreira).
Todas as JQL recebidas ficam em ``JQL_RECEBIDAS`` (inspeção nos testes).
"""
from __future__ import annotations

import json
import re
from urllib.parse import urlsplit

import httpx

from ...config import BASE_DIR

HOST = "jira.simulado.invalid"
HOST_MIDIA = "media.simulado.invalid"
SAMPLES = BASE_DIR / "samples"
JQL_RECEBIDAS: list[str] = []
CAT_EQUIPE = {"id": "10011", "name": "Equipe Engenharia de Dados"}


def _sp(pasta: str, formato: str = "direto") -> str:
    """Link da pasta no SharePoint SIMULADO em um dos três formatos encontrados nos espaços reais."""
    from ..sharepoint import simulado as sps
    url = sps.url_codificada(pasta)
    caminho = url.split(sps.HOST_SITE, 1)[1]
    if formato == "compartilhamento":
        return f"https://{sps.HOST_SITE}/:f:/r{caminho}?d=w0sintetico&csf=1&web=1&e=Abc123"
    if formato == "allitems":
        biblioteca = next(b for b in sps.BIBLIOTECAS if pasta.startswith(b + "/"))
        base = sps.url_codificada(biblioteca)
        return f"{base}/Forms/AllItems.aspx?id={caminho.replace('/', '%2F')}&viewid=00000000-sint"
    return url


def _descricao(objetivo: str, link: str | None = None, rotulo: str = "Pasta do projeto") -> str:
    """Descrição no padrão institucional (wiki markup): Objetivo, Benefícios, Riscos e Documentação."""
    linhas = [f"*Objetivo:* {objetivo}", "*Benefícios:* Informação confiável para a área de negócio (sintético).",
              "*Riscos:* Dependência de dados de origem (sintético)."]
    if link:
        linhas.append(f"*Documentação:* [{rotulo}|{link}]")
    return "\n".join(linhas)


def _projetos() -> dict:
    from ..sharepoint import simulado as sps
    return {
        # Vinculado pelo campo URL (link de compartilhamento) — a descrição concorda (caminho direto)
        "17116": {"id": "17116", "key": "SINT", "name": "SINT - Carga de Matriculas", "projectCategory": CAT_EQUIPE,
                  "url": _sp(sps.PASTA_PROJETO, "compartilhamento"),
                  "description": _descricao("Carga diária de matrículas no DW_DEMO (sintético).", _sp(sps.PASTA_PROJETO))},
        # Vinculado pela descrição (formato AllItems.aspx), biblioteca de Processos
        "10264": {"id": "10264", "key": "SINTB", "name": "SINTB - Projeto sem issues elegíveis", "projectCategory": CAT_EQUIPE,
                  "description": _descricao("Padronizar a publicação de painéis (sintético).",
                                            _sp(sps.PASTA_PROCESSOS, "allitems"), "Documentação do projeto")},
        # Ambíguos: a mesma pasta em dois projetos aprovados
        "17149": {"id": "17149", "key": "SINTC", "name": "SINTC - Atlas de Indicadores (sintético)", "projectCategory": CAT_EQUIPE,
                  "description": _descricao("Atlas de indicadores (sintético).", _sp(sps.PASTA_AMBIGUA, "compartilhamento"))},
        "18076": {"id": "18076", "key": "SINTD", "name": "SINTD - Indicadores OKR (sintético)", "projectCategory": CAT_EQUIPE,
                  "url": _sp(sps.PASTA_AMBIGUA),
                  "description": _descricao("Painel de OKR (sintético).", _sp(sps.PASTA_AMBIGUA))},
        # Ausente: descrição sem bloco Documentação
        "18634": {"id": "18634", "key": "SINTE", "name": "SINTE - Projeto sem vínculo (sintético)", "projectCategory": CAT_EQUIPE,
                  "description": ""},
        # Divergente: campo URL ≠ link da descrição
        "16087": {"id": "16087", "key": "SINTF", "name": "SINTF - Projeto com links divergentes (sintético)",
                  "projectCategory": CAT_EQUIPE, "url": _sp(sps.PASTA_OUTRA),
                  "description": _descricao("Projeto com links divergentes (sintético).",
                                            _sp(f"{sps.BIBLIOTECA}/SENAI - Pasta antiga (sintetica)"))},
        # Fora do permitido: outro site
        "18508": {"id": "18508", "key": "SINTG", "name": "SINTG - Link para outro site (sintético)", "projectCategory": CAT_EQUIPE,
                  "description": _descricao("Projeto apontando outro site (sintético).",
                                            f"https://{sps.HOST_SITE}/sites/OutroSite/Documentos%20Compartilhados/Projeto")},
        # Id 18574 (aprovado): conteúdo FICTÍCIO para exercitar a seleção, a página e o vínculo; sem issues elegíveis
        "18574": {"id": "18574", "key": "SINTM", "name": "SINTM - Matrículas fase 2 (fictício)", "projectCategory": CAT_EQUIPE,
                  "url": _sp(sps.PASTA_MATRICULAS, "compartilhamento"),
                  "description": ("*Objetivo:*\nDisponibilizar uma solução analítica FICTÍCIA de matrículas para testes da "
                                  "plataforma, com carga, modelo semântico e painel gerencial.\n\n*Benefícios:*\n\n"
                                  "* Centralização fictícia das informações de matrículas;\n* Indicadores padronizados (fictício).\n\n"
                                  "*Riscos:*\n\n* Divergência fictícia entre painéis legados e o novo produto.\n\n"
                                  f"*Documentação:*\n[Pasta do projeto|{_sp(sps.PASTA_MATRICULAS)}]")},
        # Pasta sem permissão para a identidade do aplicativo
        "18405": {"id": "18405", "key": "SINTH", "name": "SINTH - Pasta restrita (sintético)", "projectCategory": CAT_EQUIPE,
                  "description": _descricao("Projeto com pasta restrita (sintético).", _sp(sps.PASTA_RESTRITA))},
        "99001": {"id": "99001", "key": "OUTRO", "name": "OUTRO - Projeto Alheio", "projectCategory": {"id": "10013", "name": "Sustentação"}},
        "99002": {"id": "99002", "key": "SINTN", "name": "SINTN - Projeto novo não aprovado", "projectCategory": CAT_EQUIPE},
        "99003": {"id": "99003", "key": "CINAV", "name": "SINT - Controles (simulado)", "projectCategory": CAT_EQUIPE},
    }


PROJETOS = _projetos()
TEAM_EQUIPE = {"id": "8f6ed162-4858-42c2-8610-05d858b09754", "name": "Engenharia de Dados"}
TEAM_OUTRA = {"id": "00000000-0000-4000-8000-000000000001", "name": "Outra equipe (sintética)"}
ST = {  # id -> (nome, categoria)
    "3": ("Em Desenvolvimento", 4), "10001": ("Em andamento", 4), "10002": ("Em revisão", 4),
    "10345": ("Pausado", 4), "10409": ("Dependência", 4), "10004": ("Concluído", 3), "10000": ("Backlog", 2),
}


def _t(texto, *marks):
    n = {"type": "text", "text": texto}
    if marks:
        n["marks"] = [{"type": m} for m in marks]
    return n


def _p(*nos):
    return {"type": "paragraph", "content": list(nos)}


def _h(nivel, texto):
    return {"type": "heading", "attrs": {"level": nivel}, "content": [_t(texto)]}


def _lista(tipo, itens):
    return {"type": tipo, "content": [{"type": "listItem", "content": [_p(_t(i))]} for i in itens]}


DESC_EPICO = {"type": "doc", "version": 1, "content": [
    _p(_t("Épico "), _t("sintético", "strong"), _t(" para demonstrar a importação assistida: carga diária da FAT_MATRICULA.")),
    _h(2, "Regras de negócio"),
    _lista("bulletList", ["RN01: Considerar apenas matrículas com DT_MATRICULA a partir de 01/01/2020.",
                          "RN02: A unidade deve ser obtida da DIM_UNIDADE pelo CD_UNIDADE.",
                          "RN03: Matrículas canceladas são excluídas (DIM_SITUACAO_MATRICULA)."]),
    _h(2, "Critérios de aceite"),
    _lista("orderedList", ["A FAT_MATRICULA contém somente matrículas ativas.",
                           "A carga termina antes das 06h."]),
    _h(2, "Objetos previstos"),
    {"type": "table", "content": [
        {"type": "tableRow", "content": [{"type": "tableHeader", "content": [_p(_t("Objeto"))]},
                                         {"type": "tableHeader", "content": [_p(_t("Tipo"))]}]},
        {"type": "tableRow", "content": [{"type": "tableCell", "content": [_p(_t("DW_DEMO.FAT_MATRICULA", "code"))]},
                                         {"type": "tableCell", "content": [_p(_t("Tabela"))]}]},
        {"type": "tableRow", "content": [{"type": "tableCell", "content": [_p(_t("DW_DEMO.VW_MATRICULA_CURSO", "code"))]},
                                         {"type": "tableCell", "content": [_p(_t("View"))]}]}]},
    {"type": "codeBlock", "attrs": {"language": "sql"},
     "content": [_t("SELECT COUNT(*) FROM DW_DEMO.FAT_MATRICULA WHERE DT_MATRICULA >= DATE '2020-01-01'")]},
]}


def _arquivo(nome: str, padrao: bytes = b"") -> bytes:
    p = SAMPLES / nome
    return p.read_bytes() if p.is_file() else padrao


ANEXOS = {  # id -> (nome, conteúdo, tamanho declarado)
    "10001": ("especificacao_carga.md", _arquivo("04_regras_negocio_matriculas.md"), None),
    "10002": ("prc_carga_matricula.sql", _arquivo("02_prc_carga_matricula.sql"), None),
    "10003": ("painel_matriculas.pbix", b"\x00\x01binario-sintetico", None),
    "10004": ("backup_completo.zip", b"", 900 * 1024 * 1024),
    "10005": ("ddl_dw_demo.sql", _arquivo("01_ddl_dw_demo.sql"), None),
    "10006": ("export_odi_dw_demo.xml", _arquivo("03_export_odi_dw_demo.xml"), None),
    "10007": ("notas_pausado.md", b"# Notas de issue pausada (sintetico)\n", None),
    "10008": ("entrega_concluida.sql", b"SELECT 1 FROM DUAL;\n", None),
    "10009": ("outra_equipe.md", b"# Documento de outra equipe (sintetico)\n", None),
}


def _anexo(aid: str) -> dict:
    nome, dados, declarado = ANEXOS[aid]
    return {"id": aid, "filename": nome, "size": declarado or len(dados), "created": "2026-11-10T09:00:00.000-0300",
            "mimeType": "application/octet-stream", "content": f"https://{HOST}/rest/api/3/attachment/content/{aid}"}


def _projeto(chave: str) -> dict:
    return next(p for p in PROJETOS.values() if p["key"] == chave)


def _issue(chave, resumo, tipo, status, *, desc=None, anexos=(), pai=None, subtarefas=(), links=(), projeto="SINT",
           atualizada="2026-11-12T10:00:00.000-0300", criada="2026-11-01T08:00:00.000-0300", team=None, equipe=None, iid=None,
           rotulos=("sintetico",), extra=None, pai_resumo="Carga de matrículas (sintético)", pai_tipo=None):
    nome_st, cat = ST[status]
    nivel = 1 if tipo in ("Epic", "Épico") else -1 if tipo in ("Subtarefa", "Sub-task") else 0
    base_id = {"SINT": 20000, "SINTB": 21000, "SINTN": 22000, "OUTRO": 23000, "CINAV": 24000, "SINTM": 25000}[projeto]
    return {"id": iid or str(base_id + int(chave.split("-")[1])), "key": chave, "fields": {
        "summary": resumo, "issuetype": {"name": tipo, "subtask": nivel == -1, "hierarchyLevel": nivel},
        "status": {"id": status, "name": nome_st, "statusCategory": {"id": cat, "key": {4: "indeterminate", 3: "done", 2: "new"}[cat]}},
        "priority": {"name": "Média"}, "project": dict(_projeto(projeto)), "assignee": {"displayName": "Pessoa Sintética", "emailAddress": "pessoa@exemplo.invalid"},
        "reporter": {"displayName": "Relator Sintético (não exibir)"},
        "created": criada, "updated": atualizada, "duedate": "2026-12-15", "labels": list(rotulos),
        "description": desc, "attachment": [_anexo(a) for a in anexos],
        "customfield_10001": team, "customfield_10292": equipe,
        "parent": {"key": pai, "fields": {"summary": pai_resumo, **({"issuetype": pai_tipo} if pai_tipo else {})}} if pai else None,
        "subtasks": [{"key": s, "fields": {"summary": f"Subtarefa {s}"}} for s in subtarefas],
        "issuelinks": [{"type": {"name": "Relates", "inward": "relaciona-se a", "outward": "relaciona-se a"},
                        "outwardIssue": {"key": k, "fields": {"summary": f"Issue {k}"}}} for k in links],
        "resolution": {"name": "Concluído"} if cat == 3 else None, **(extra or {})}}


# ------------------------------------------------------------------ cenário FICTÍCIO do id 18574 (padrão institucional)
def _cenario_sintm() -> dict:
    """Projeto fictício com a estrutura da skill po-estrutura-projetos-dados: Gestão transversal (etiqueta gestao-projeto,
    com as histórias Status Report e Pontos de Atenção — sem comentários), Estruturação concluída, Carga em execução com prazo ajustado, Modelo, Produto,
    Homologação, QA, Implantação (com Go-live) e Governança; SEM o épico Encerramento (para a conformidade). Fase de entrega
    "Fase 2" no campo Fase Projeto — não é etapa. Tudo sintético."""
    tipos = {"Epic": {"name": "Epic", "hierarchyLevel": 1}, "História": {"name": "História", "hierarchyLevel": 0}}
    d = lambda ini=None, fim=None, aj=None, motivo=None, fase=None: {  # noqa: E731
        "customfield_10049": ini, "customfield_10050": fim, "customfield_10696": aj,
        "customfield_11191": {"value": motivo} if motivo else None, "customfield_11224": {"value": fase} if fase else None}
    ep = lambda c, r, st, rot=("sintetico",), **k: (c, _issue(c, r, "Epic", st, projeto="SINTM", rotulos=rot, extra=d(**k),  # noqa: E731
                                                              criada="2026-08-13T09:00:00.000-0300", desc=_doc("Épico fictício.")))
    sufixo = " - Matrículas (fictício)"
    epicos = dict([
        ep("SINTM-1", "Gestão do Projeto" + sufixo, "10001", rot=("gestao-projeto",), ini="2026-08-13", fim="2027-02-26"),
        ep("SINTM-10", "Estruturação do Projeto" + sufixo, "10004", ini="2026-08-13", fim="2026-09-15"),
        ep("SINTM-20", "Carga e Cubo de Dados" + sufixo, "3", ini="2026-09-16", fim="2026-10-31", aj="2026-11-30T18:00:00.000-0300", motivo="Local",
           fase="Fase 2"),
        ep("SINTM-30", "Modelo Semântico em Power BI" + sufixo, "10000", ini="2026-12-01", fim="2026-12-18", fase="Fase 2"),
        ep("SINTM-40", "Produto de Dados em Power BI" + sufixo, "10000", ini="2026-12-01", fase="Fase 2"),   # sem Data Final
        ep("SINTM-50", "Homologação" + sufixo, "10000", ini="2027-01-04", fim="2027-01-22"),
        ep("SINTM-60", "Qualidade e Segurança dos Dados" + sufixo, "10000", ini="2027-01-25", fim="2027-02-05"),
        ep("SINTM-70", "Implantação em Produção" + sufixo, "10000", ini="2027-02-08", fim="2027-02-12"),
        ep("SINTM-80", "Governança" + sufixo, "10000", ini="2027-02-15", fim="2027-02-26"),
    ])

    def h(c, r, st, pai, tipo="História", **k):
        pt = tipos["Epic"] if tipo == "História" else tipos["História"]
        resumo_pai = (epicos.get(pai) or {}).get("fields", {}).get("summary") or "História (fictícia)"
        return c, _issue(c, r, tipo, st, projeto="SINTM", pai=pai, pai_resumo=resumo_pai, pai_tipo=pt, extra=d(**k),
                         criada="2026-08-20T09:00:00.000-0300", desc=_doc("Card fictício."))
    cards = dict([
        h("SINTM-2", "Status Report" + sufixo, "10001", "SINTM-1"),
        h("SINTM-3", "Pontos de Atenção" + sufixo, "10001", "SINTM-1"),
        h("SINTM-4", "Reuniões do Projeto" + sufixo, "10001", "SINTM-1"),
        h("SINTM-11", "Realizar Discovery do Negócio" + sufixo, "10004", "SINTM-10", ini="2026-08-13", fim="2026-08-22"),
        h("SINTM-12", "Realizar Discovery", "10004", "SINTM-11", tipo="Subtarefa", ini="2026-08-13", fim="2026-08-22"),
        h("SINTM-13", "Identificar Stakeholders", "10004", "SINTM-11", tipo="Subtarefa", ini="2026-08-13", fim="2026-08-22"),
        h("SINTM-14", "Definir Requisitos" + sufixo, "10004", "SINTM-10", ini="2026-08-25", fim="2026-09-05"),
        h("SINTM-15", "Aprovar Desenvolvimento" + sufixo, "10004", "SINTM-10", ini="2026-09-08", fim="2026-09-15"),
        h("SINTM-21", "Modelagem da Carga" + sufixo, "3", "SINTM-20", ini="2026-09-16", fim="2026-10-15", aj="2026-11-14",
          motivo="Local"),
        h("SINTM-22", "Criar Fato Matrícula", "10004", "SINTM-21", tipo="Subtarefa", ini="2026-09-16", fim="2026-10-15"),
        h("SINTM-23", "Criar Dimensões", "3", "SINTM-21", tipo="Subtarefa", ini="2026-09-16", fim="2026-10-15"),
        h("SINTM-24", "Desenvolvimento da Carga" + sufixo, "10000", "SINTM-20", ini="2026-10-16", fim="2026-10-31",
          aj="2026-11-30", motivo="Local"),
        h("SINTM-31", "Modelagem Semântica" + sufixo, "10000", "SINTM-30"),
        h("SINTM-41", "Design do Produto de Dados" + sufixo, "10000", "SINTM-40"),
        h("SINTM-51", "Preparar Homologação" + sufixo, "10000", "SINTM-50"),
        h("SINTM-61", "QA Técnico" + sufixo, "10000", "SINTM-60"),
        h("SINTM-71", "Go-live" + sufixo, "10000", "SINTM-70", fim="2027-02-12"),
        h("SINTM-81", "Publicar Atlas de Indicadores" + sufixo, "10000", "SINTM-80"),
    ])
    # responsáveis FICTÍCIOS (campo assignee); alguns cards sem responsável para exercitar "Não atribuído"
    resp = {"SINTM-1": "Gestora Fictícia", "SINTM-10": "Analista Fictício A", "SINTM-20": "Analista Fictício B",
            "SINTM-21": "Analista Fictício B", "SINTM-22": "Analista Fictício C", "SINTM-24": "Analista Fictício B",
            "SINTM-30": "Analista Fictício A", "SINTM-50": "Gestora Fictícia"}
    tudo = {**epicos, **cards}
    for k, v in tudo.items():
        v["fields"]["assignee"] = ({"displayName": resp[k], "emailAddress": "ficticio@exemplo.invalid", "accountId": f"sint-{k}"}
                                   if k in resp else None)
    return tudo


def _doc(texto: str) -> dict:
    return {"type": "doc", "content": [_p(_t(texto))]}


def issues() -> dict[str, dict]:
    return {
        "SINT-1": _issue("SINT-1", "Carga de matrículas (sintético)", "Epic", "10001", desc=DESC_EPICO,
                         anexos=("10001", "10002", "10003", "10004"), subtarefas=("SINT-2", "SINT-3", "SINT-4", "SINT-5", "SINT-8"),
                         links=("OUTRO-9", "SINT-7"), team=TEAM_EQUIPE, equipe={"id": "13032", "value": "Equipe Engenharia de Dados"}),
        "SINT-2": _issue("SINT-2", "DDL das tabelas do DW_DEMO", "Subtarefa", "3", pai="SINT-1", anexos=("10005",),
                         desc=_doc("Criar as tabelas ODS_MATRICULA, DIM_CURSO, DIM_UNIDADE e FAT_MATRICULA.")),
        "SINT-3": _issue("SINT-3", "Mapeamento ODI da fato", "Subtarefa", "10002", pai="SINT-1", anexos=("10006",), desc=None),
        "SINT-4": None,   # existe, mas a conta não tem permissão (403)
        "SINT-5": _issue("SINT-5", "Ajuste pausado aguardando área de negócio", "Subtarefa", "10345", pai="SINT-1",
                         anexos=("10007",), desc=_doc("Issue pausada (fora do escopo).")),
        "SINT-6": _issue("SINT-6", "Levantamento iniciado em 2025", "História", "3", criada="2025-12-31T23:30:00.000-0300",
                         desc=_doc("Criada em 31/12/2025 no fuso de São Paulo (01/01/2026 em UTC).")),
        "SINT-7": _issue("SINT-7", "Item de outra equipe", "História", "3", team=TEAM_OUTRA, anexos=("10009",),
                         desc=_doc("Team de outra equipe (fora do escopo).")),
        "SINT-8": _issue("SINT-8", "Entrega concluída", "Subtarefa", "10004", pai="SINT-1", anexos=("10008",),
                         desc=_doc("Concluída (fora do escopo).")),
        "SINT-10": _issue("SINT-10", "Item marcado para outra equipe", "História", "3",
                          equipe={"id": "10810", "value": "Equipe Oracle"}, desc=_doc("Equipe divergente.")),
        "SINTB-1": _issue("SINTB-1", "Dependência externa", "História", "10409", projeto="SINTB", desc=_doc("Dependência.")),
        "SINTB-2": _issue("SINTB-2", "Ainda não iniciada", "História", "10000", projeto="SINTB", desc=_doc("To Do.")),
        **_cenario_sintm(),
        "SINTN-1": _issue("SINTN-1", "Projeto novo, ainda não aprovado", "História", "3", projeto="SINTN",
                          desc=_doc("Atende aos critérios de issue, mas o projeto não foi aprovado.")),
        "CINAV-23": _issue("CINAV-23", "Issue bloqueada explicitamente (sintética)", "História", "3", projeto="CINAV",
                           team=TEAM_OUTRA, desc=_doc("Bloqueada por decisão de 17/11/2026."), iid="85669"),
        "OUTRO-9": _issue("OUTRO-9", "Demanda de outro projeto", "Tarefa", "3", projeto="OUTRO",
                          desc=_doc("Não pertence ao projeto SINT.")),
    }


def _json(dados, status=200, headers=None):
    return httpx.Response(status, content=json.dumps(dados).encode(), headers={"Content-Type": "application/json", **(headers or {})})


def _responder(req: httpx.Request) -> httpx.Response:
    if req.method != "GET":
        return httpx.Response(405)
    u = urlsplit(str(req.url))
    caminho = u.path
    if u.hostname == HOST_MIDIA and caminho.startswith("/file/"):
        aid = caminho.split("/")[2]
        nome, dados, declarado = ANEXOS.get(aid, ("", b"", None))
        if declarado:
            return httpx.Response(200, content=b"", headers={"Content-Length": str(declarado)})
        return httpx.Response(200, content=dados)
    if caminho == "/rest/api/3/myself":
        return _json({"accountId": "sim-0001", "displayName": "Conta de serviço SIMULADA", "accountType": "app"})
    base = issues()
    por_id = {v["id"]: k for k, v in base.items() if v}
    if caminho.startswith("/rest/api/3/project/") and caminho != "/rest/api/3/project/search":
        ref = caminho.rsplit("/", 1)[-1]
        p = PROJETOS.get(ref) or next((x for x in PROJETOS.values() if x["key"] == ref), None)
        return _json(p) if p else _json({"errorMessages": ["No project could be found"]}, 404)
    if caminho == "/rest/api/3/project/search":
        cat = req.url.params.get("categoryId")
        vals = [p for p in PROJETOS.values() if not cat or p["projectCategory"]["id"] == cat]
        return _json({"values": vals, "startAt": 0, "maxResults": 50, "total": len(vals), "isLast": True})
    if caminho.endswith("/comment"):           # decisão de 18/11/2026: a plataforma nunca consulta comentários
        return _json({"errorMessages": ["Comentários não são servidos pelo simulador."]}, 404)
    if caminho.startswith("/rest/api/3/issue/"):
        chave = caminho.rsplit("/", 1)[-1]
        chave = por_id.get(chave, chave)
        if chave not in base:
            return _json({"errorMessages": ["Issue does not exist or you do not have permission to see it."]}, 404)
        if base[chave] is None:
            return _json({"errorMessages": ["Forbidden"]}, 403)
        return _json(base[chave])
    if caminho == "/rest/api/3/search/jql":
        jql = req.url.params.get("jql", "")
        JQL_RECEBIDAS.append(jql)
        del JQL_RECEBIDAS[:-200]
        token = req.url.params.get("nextPageToken")
        visiveis = {k: v for k, v in base.items() if v}
        pai = re.search(r'parent = "([A-Z0-9_-]+)"', jql)
        if pai:
            if pai.group(1) == "SINT-1":
                if not token:
                    return _json({"issues": [base["SINT-2"]], "nextPageToken": "pagina-2", "isLast": False})
                return _json({"issues": [base["SINT-3"]], "isLast": True})
            return _json({"issues": [], "isLast": True})
        chaves = re.search(r"issuekey in \(([^)]*)\)", jql)
        if chaves:
            alvo = [por_id.get(c.strip(), c.strip()) for c in chaves.group(1).split(",")]   # o JIRA aceita chave ou id
            return _json({"issues": [visiveis[c] for c in alvo if c in visiveis], "isLast": True})
        proj = re.search(r"project = \"?([A-Z0-9_]+)\"?", jql)
        if proj:
            ref = proj.group(1)
            p = PROJETOS.get(ref) or next((x for x in PROJETOS.values() if x["key"] == ref), None)
            return _json({"issues": [v for v in visiveis.values() if p and v["fields"]["project"]["id"] == p["id"]], "isLast": True})
        lista = re.search(r"project in \(([^)]*)\)", jql)
        if lista:                       # listagem de escopo: devolve TUDO dos projetos citados (permissivo)
            ids = {x.strip() for x in lista.group(1).split(",")}
            return _json({"issues": [v for v in visiveis.values() if v["fields"]["project"]["id"] in ids], "isLast": True})
        return _json({"issues": [], "isLast": True})
    if caminho.startswith("/rest/api/3/attachment/content/"):
        aid = caminho.rsplit("/", 1)[-1]
        if aid not in ANEXOS:
            return _json({}, 404)
        return httpx.Response(303, headers={"Location": f"https://{HOST_MIDIA}/file/{aid}/binary"})
    return _json({"errorMessages": ["não simulado"]}, 404)


def transporte() -> httpx.MockTransport:
    return httpx.MockTransport(_responder)
