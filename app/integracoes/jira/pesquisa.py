"""Pesquisa de demandas do JIRA e contexto de uma demanda vinculada (MVP 1.1, decisões D1 e D2 de 27/11/2026).

PESQUISA (D2): épicos, histórias, tarefas e subtarefas dos projetos APROVADOS, de qualquer ano e situação, por texto,
chave, tipo, situação e período. Devolve só os campos de exibição (``escopo.CAMPOS_EXIBICAO``) — a mesma autorização
de leitura do painel — e serve para ASSOCIAR a demanda a um projeto do QA. Não muda o que pode ser importado: cada
resultado traz ``elegivel_importacao`` calculado pela regra vigente (``escopo.motivos_bloqueio``).
Duas barreiras, como no restante da integração: a JQL é montada só em ``escopo.jql_pesquisa`` e cada issue devolvida
é reconferida aqui (projeto aprovado, fora das exclusões e TODOS os filtros pedidos), porque a resposta do JIRA nunca
é tomada como prova de que o filtro foi aplicado.

CONTEXTO (D1): descrição, critérios de aceite, relacionamentos e lista de anexos (só metadados) de UMA demanda já
vinculada a um projeto do QA, lidos sob demanda e só em memória. Nesta etapa só o JIRA SIMULADO responde: com o JIRA
corporativo a leitura é recusada até autorização específica (``JIRA_CONTEXTO_DEMANDAS=autorizado``).
Critérios de aceite: nada é presumido — campo configurado (``JIRA_CAMPO_CRITERIOS``), senão a seção "Critérios de
aceite" da descrição, senão "não identificado". Comentários nunca são consultados.
"""
from __future__ import annotations

import os

from ..contratos import IntegracaoErro, avaliar_formato, normalizar_nome
from . import escopo, estrutura, painel, transformacao
from .cliente import ClienteJira

ROTULO_TIPO = {"epico": "Épico", "historia": "História", "tarefa": "Tarefa", "subtarefa": "Subtarefa"}


def tipo_demanda(issue_type: dict | None) -> str:
    """epico | historia | tarefa | subtarefa, pelo nível hierárquico e, no nível padrão, pelo nome do tipo."""
    n = estrutura.nivel(issue_type or {})
    if n != "historia":
        return n
    nome = normalizar_nome((issue_type or {}).get("name", ""))
    return "tarefa" if nome in ("tarefa", "task") or nome.startswith(("tarefa ", "task ")) else "historia"


def _confere(issue: dict, rg, *, projetos: set[str], palavras: list[str], chaves: set[str], prefixo: str,
             tipos: tuple[str, ...], categorias: tuple[str, ...], ano_de: int | None, ano_ate: int | None) -> bool:
    """Segunda barreira: a issue devolvida está nos projetos aprovados pedidos e atende a todos os filtros."""
    f = issue.get("fields") or {}
    chave = str(issue.get("key") or "")
    if str((f.get("project") or {}).get("id", "")) not in projetos or chave in escopo.ISSUES_BLOQUEADAS:
        return False
    if escopo.motivos_projeto(f.get("project"), rg):
        return False
    if chaves and chave not in chaves and str(issue.get("id")) not in chaves:
        return False
    if prefixo and not chave.startswith(prefixo + "-"):
        return False
    resumo = normalizar_nome(f.get("summary") or "")
    if palavras and not all(p in resumo for p in palavras):
        return False
    if tipos and tipo_demanda(f.get("issuetype")) not in tipos:
        return False
    cat = painel.CATEGORIA_STATUS.get(((f.get("status") or {}).get("statusCategory") or {}).get("id"), "a_fazer")
    if categorias and cat not in categorias:
        return False
    ano = escopo.ano_de_criacao(issue)
    if (ano_de or ano_ate) and ano is None:
        return False
    if ano_de and ano < ano_de or ano_ate and ano > ano_ate:
        return False
    return True


def _campos() -> str:
    return ",".join(escopo.CAMPOS_EXIBICAO + (escopo.TEAM_CAMPO, escopo.EQUIPE_CAMPO)
                    + ((escopo.CAMPO_RESPONSAVEL,) if escopo.exibir_responsavel() else ()))


def _projecao(issue: dict, cli: ClienteJira, rg) -> dict:
    f = issue.get("fields") or {}
    d = painel._metadados(issue, cli, rg)
    proj = f.get("project") or {}
    motivos = escopo.motivos_bloqueio(issue, rg)
    d.update({"tipo_demanda": tipo_demanda(f.get("issuetype")), "projeto": {"id": str(proj.get("id", "")), "chave": proj.get("key")},
              "ano_criacao": escopo.ano_de_criacao(issue),
              "motivo_nao_elegivel": escopo.descrever(motivos) if motivos else None,
              # regra 2026-12-04.1: demanda fora do período ou da situação passa a ser importável DEPOIS de vinculada
              "importavel_por_vinculo": bool(motivos) and escopo.condicao_vinculo_ativa()
              and not escopo.motivos_bloqueio(issue, rg, vinculada=True)})
    return d


def pesquisar(*, texto: str = "", chave: str = "", tipos: tuple[str, ...] = (), categorias: tuple[str, ...] = (),
              ano_de=None, ano_ate=None, projeto_id: str = "", usuario: str = "", cliente: ClienteJira | None = None) -> dict:
    cli = cliente or ClienteJira()
    rg = escopo.regra()
    try:
        projetos = [escopo.projeto_autorizado(projeto_id, rg)] if str(projeto_id or "").strip() else sorted(rg.efetivos, key=int)
        ref = str(chave or "").strip().upper()
        chaves, prefixo = [], ""
        if ref:
            if escopo.CHAVE_ISSUE.match(ref):
                chaves = [ref]
            elif escopo.CHAVE_PROJETO.match(ref):
                prefixo = ref                 # chave de projeto: filtra pelo prefixo das chaves devolvidas (nunca vira JQL)
            else:
                raise IntegracaoErro("Chave inválida: informe a chave de uma demanda (ex.: ABC-123) ou de um projeto (ex.: ABC).", "entrada")
        de, ate = escopo.ano_pesquisa(ano_de), escopo.ano_pesquisa(ano_ate)
        q = escopo.jql_pesquisa(projetos=projetos, texto=texto, chaves=chaves or None, tipos=tuple(tipos),
                                categorias=tuple(categorias), ano_de=de, ano_ate=ate, rg=rg)
        brutas = cli.buscar(q + " ORDER BY updated DESC", escopo.LIMITE_PESQUISA + 1 if not cli.simulado else 2000, campos=_campos())
        palavras = normalizar_nome(escopo.texto_pesquisa(texto)).split()
        ok = [i for i in brutas if _confere(i, rg, projetos=set(projetos), palavras=palavras, chaves=set(chaves), prefixo=prefixo,
                                            tipos=tuple(tipos), categorias=tuple(categorias), ano_de=de, ano_ate=ate)]
        resultados = [_projecao(i, cli, rg) for i in ok[:escopo.LIMITE_PESQUISA]]
        escopo.auditar("pesquisa", usuario=usuario, alvo=f"{len(projetos)} projeto(s)", jql_usada=q, incluidas=len(resultados),
                       modo=painel._modo(cli), rg=rg,
                       extra={"descartadas_defesa": len(brutas) - len(ok), "campos": list(escopo.CAMPOS_EXIBICAO),
                              "filtros": {"texto": bool(palavras), "chave": bool(ref), "tipos": list(tipos),
                                          "categorias": list(categorias), "ano_de": de, "ano_ate": ate}})
        return {"resultados": resultados, "total": len(resultados), "limite": escopo.LIMITE_PESQUISA,
                "limite_atingido": len(ok) > escopo.LIMITE_PESQUISA, "simulado": cli.simulado,
                "fonte_dados": "simulador" if cli.simulado else "jira_corporativo",
                "filtros": {"texto": escopo.texto_pesquisa(texto), "chave": ref, "tipos": list(tipos), "categorias": list(categorias),
                            "ano_de": de, "ano_ate": ate, "projeto_id": projeto_id or None},
                "aviso": "Somente metadados (sem descrição, comentários ou anexos). Vincular uma demanda não a importa: a "
                         "importação continua restrita às issues elegíveis pela regra aprovada."}
    finally:
        if cliente is None:
            cli.fechar()


def obter(referencia: str, *, usuario: str = "", cliente: ClienteJira | None = None) -> dict:
    """Metadados de UMA demanda (chave ou id) dos projetos aprovados — usado para validar um vínculo no servidor."""
    ref = str(referencia or "").strip().upper()
    if not (escopo.CHAVE_ISSUE.match(ref) or escopo.ID_NUMERICO.match(ref)):
        raise IntegracaoErro("Informe a chave ou o id de uma demanda.", "entrada")
    cli = cliente or ClienteJira()
    rg = escopo.regra()
    try:
        q = escopo.jql_pesquisa(chaves=[ref], rg=rg)
        achadas = [i for i in cli.buscar(q, 5, campos=_campos())
                   if (i.get("key") == ref or str(i.get("id")) == ref)
                   and _confere(i, rg, projetos=set(rg.efetivos), palavras=[], chaves=set(), prefixo="", tipos=(), categorias=(),
                                ano_de=None, ano_ate=None)]
        escopo.auditar("pesquisa", usuario=usuario, alvo=ref, jql_usada=q, incluidas=len(achadas), modo=painel._modo(cli), rg=rg,
                       extra={"leitura": "demanda"})
        if not achadas:
            raise IntegracaoErro(f"Demanda {ref} não encontrada nos projetos aprovados (ou sem permissão de leitura).", "bloqueado")
        return {**_projecao(achadas[0], cli, rg), "simulado": cli.simulado}
    finally:
        if cliente is None:
            cli.fechar()


# ------------------------------------------------------------------ contexto de uma demanda vinculada (D1)
def contexto_autorizado(cli: ClienteJira) -> bool:
    return cli.simulado or os.getenv("JIRA_CONTEXTO_DEMANDAS", "simulado").strip().lower() == "autorizado"


def contexto(issue_id: str, *, usuario: str = "", cliente: ClienteJira | None = None) -> dict:
    ref = str(issue_id or "").strip().upper()
    if not (escopo.ID_NUMERICO.match(ref) or escopo.CHAVE_ISSUE.match(ref)):
        raise IntegracaoErro("Identificador de demanda inválido.", "entrada")
    cli = cliente or ClienteJira()
    rg = escopo.regra()
    try:
        if not contexto_autorizado(cli):
            escopo.auditar("contexto_demanda", usuario=usuario, alvo=ref, resultado="bloqueado", modo=painel._modo(cli), rg=rg,
                           extra={"motivo": "leitura de descrição e anexos do JIRA corporativo ainda não autorizada"})
            raise IntegracaoErro("A consulta de descrição, critérios de aceite e anexos de demandas do JIRA corporativo ainda não foi "
                                 "autorizada. Nesta etapa ela funciona somente com o JIRA simulado.", "bloqueado")
        try:
            issue = cli.issue(ref)
        except IntegracaoErro as e:
            if e.codigo in ("sem_permissao", "nao_encontrado"):
                raise IntegracaoErro(f"Demanda {ref} não está acessível na origem ({e}).", "bloqueado") from e
            raise
        f = issue.get("fields") or {}
        motivos = [m for m in escopo.motivos_bloqueio(issue, rg)
                   if m in ("projeto_nao_aprovado", "projeto_restrito_ambiente", "categoria_diferente", "projeto_excluido",
                            "issue_bloqueada", "team_divergente", "equipe_divergente")]
        if motivos:
            escopo.auditar("contexto_demanda", usuario=usuario, alvo=str(issue.get("key")), resultado="bloqueado", modo=painel._modo(cli),
                           rg=rg, bloqueadas={m: 1 for m in motivos})
            raise IntegracaoErro(f"Demanda {issue.get('key')} fora do escopo de leitura ({escopo.descrever(motivos)}).", "bloqueado")
        descricao, criterios_desc = transformacao.separar_criterios(f.get("description"))
        campo = cli.cfg.campo_criterios
        if campo and f.get(campo):
            criterios = {"texto": transformacao.adf_para_markdown(f.get(campo)), "origem": "campo", "campo": campo}
        elif criterios_desc:
            criterios = {"texto": transformacao.adf_para_markdown(criterios_desc), "origem": "secao_da_descricao", "campo": None}
        else:
            criterios = {"texto": "", "origem": "nao_identificado", "campo": campo or None}
        secoes = [transformacao._inline(b.get("content")) for b in ((f.get("description") or {}).get("content") or [])
                  if isinstance(f.get("description"), dict) and b.get("type") == "heading"]
        anexos = []
        for a in f.get("attachment") or []:
            situacao, motivo, _ = avaliar_formato(a.get("filename") or "", a.get("size"), cli.cfg.max_anexo_bytes)
            anexos.append({"id": str(a.get("id")), "nome": a.get("filename"), "tamanho": a.get("size"),
                           "criado_em": a.get("created"), "situacao": situacao, "motivo": motivo})
        rel = []
        if f.get("parent"):
            rel.append({"relacao": "pai", "chave": f["parent"].get("key"), "resumo": ((f["parent"].get("fields") or {}).get("summary") or "")[:200]})
        for s in f.get("subtasks") or []:
            rel.append({"relacao": "subtarefa", "chave": s.get("key"), "resumo": ((s.get("fields") or {}).get("summary") or "")[:200]})
        for lk in f.get("issuelinks") or []:
            t = lk.get("type") or {}
            o, verbo = (lk["outwardIssue"], t.get("outward")) if lk.get("outwardIssue") else (lk.get("inwardIssue") or {}, t.get("inward"))
            rel.append({"relacao": verbo or "relaciona-se a", "chave": o.get("key"), "resumo": ((o.get("fields") or {}).get("summary") or "")[:200]})
        st = f.get("status") or {}
        escopo.auditar("contexto_demanda", usuario=usuario, alvo=str(issue.get("key")), modo=painel._modo(cli), rg=rg,
                       extra={"campos": ["description", "attachment (metadados)", "issuelinks", "subtasks", "parent"],
                              "anexos": len(anexos), "criterios": criterios["origem"], "persistido": False})
        return {"id": str(issue.get("id")), "chave": issue.get("key"), "resumo": (f.get("summary") or "")[:300],
                "tipo": (f.get("issuetype") or {}).get("name"), "status": st.get("name"),
                "categoria": painel.CATEGORIA_STATUS.get((st.get("statusCategory") or {}).get("id"), "a_fazer"),
                "criada": f.get("created"), "atualizada": f.get("updated"), "prazo": f.get("duedate"),
                "descricao": transformacao.adf_para_markdown(descricao)[:20000], "secoes_da_descricao": secoes[:40],
                "criterios_de_aceite": criterios, "anexos": anexos, "relacionamentos": rel[:100],
                "url": cli.url_issue(issue.get("key")), "simulado": cli.simulado,
                # o contexto é sempre de uma demanda VINCULADA ao projeto: vale a condição 6b, quando ligada
                "elegivel_importacao": not escopo.motivos_bloqueio(issue, rg, vinculada=True),
                "motivo_nao_elegivel": escopo.descrever(escopo.motivos_bloqueio(issue, rg, vinculada=True)) or None,
                "aviso": "Leitura sob demanda, só em memória: nada foi gravado. Comentários não são consultados."}
    finally:
        if cliente is None:
            cli.fechar()
