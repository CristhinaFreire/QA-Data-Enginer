"""JIRA no escopo aprovado (v0.8.0): projetos permitidos, descoberta (só metadados), download revalidado e
revalidação na confirmação da importação.

Toda decisão de escopo vem de ``jira.escopo`` (regra única). Aqui:
  * a JQL é sempre ``escopo.jql(<restrição validada>)`` (primeira barreira);
  * cada issue devolvida pelo JIRA passa por ``escopo.motivos_bloqueio`` (segunda barreira) — as que falham NÃO viram
    candidato (só entram na contagem por motivo e na auditoria);
  * a referência informada pelo usuário (projeto ou issue) é verificada antes de qualquer busca: fora do escopo ⇒ 403;
  * o download (``obter_conteudo``) e a confirmação (``revalidar_origens``) releem a issue no JIRA e reaplicam a regra;
    para anexo, exigem também que o anexo continue na issue.
"""
from __future__ import annotations

from datetime import datetime, timezone

from ..contratos import Candidato, IntegracaoErro, avaliar_formato, confianca, extensao, semelhanca
from . import escopo
from .cliente import CHAVE_ISSUE, CHAVE_PROJETO, ID_NUMERICO, ClienteJira
from .transformacao import issue_para_markdown

LIMITE_LISTAGEM = 2000


def _prefixo(cli: ClienteJira) -> str:
    return "jira-simulado" if cli.simulado else f"jira:{cli.cfg.site}"


def _modo(cli: ClienteJira) -> str:
    return "simulado" if cli.simulado else cli.cfg.modo


def _projeto_de(i: dict) -> dict:
    return (i.get("fields") or {}).get("project") or {}


def _soma(dest: dict, orig: dict) -> None:
    for k, v in orig.items():
        dest[k] = dest.get(k, 0) + v


def _restricao_v07(cli: ClienteJira, proj: dict) -> None:
    """``JIRA_PROJETOS_PERMITIDOS`` (0.7.0, por chave) continua valendo como restrição ADICIONAL — nunca amplia."""
    permitidos = cli.cfg.projetos_permitidos
    if permitidos and proj.get("key") not in permitidos:
        raise IntegracaoErro(f"Projeto JIRA {proj.get('key')} fora de JIRA_PROJETOS_PERMITIDOS.", "bloqueado")


# ------------------------------------------------------------------ projetos permitidos (etapa 3)
def listar_projetos(*, usuario: str = "", cliente: ClienteJira | None = None) -> dict:
    """Projetos aprovados com situação atual e contagem de issues elegíveis; projetos da categoria NÃO aprovados
    aparecem só como contagem de sugestões (nunca entram sem nova aprovação)."""
    cli = cliente or ClienteJira()
    rg = escopo.regra()
    try:
        categoria = {str(p.get("id")): p for p in cli.projetos_da_categoria(escopo.CATEGORIA)}
        q = escopo.jql(rg=rg)
        issues = cli.buscar(q, LIMITE_LISTAGEM, campos=",".join(escopo.CAMPOS_REGRA))
        elegiveis, bloqueadas = escopo.filtrar(issues, rg)
        por_proj: dict[str, int] = {}
        for i in elegiveis:
            pid = str(_projeto_de(i).get("id"))
            por_proj[pid] = por_proj.get(pid, 0) + 1
        projetos = []
        for pid in sorted(escopo.PROJETOS_APROVADOS, key=int):
            p = categoria.get(pid)
            if p is None:                                   # fora da categoria (ou não visível): consulta individual
                try:
                    p = cli.projeto(pid)
                except IntegracaoErro as e:
                    p = {"id": pid, "_erro": e.codigo}
            motivos = escopo.motivos_projeto(p, rg) if "_erro" not in p else []
            if "_erro" in p:
                # no simulado, "não encontrado" significa só que o simulador não tem dados fictícios para o id — nunca
                # deve parecer uma verificação da conta de serviço no JIRA corporativo
                situacao = ("nao_simulado" if cli.simulado else "nao_visivel") if p["_erro"] in ("nao_encontrado", "sem_permissao") \
                    else "erro"
            elif motivos:
                situacao = "bloqueado"
            else:
                situacao = "ativo" if por_proj.get(pid) else "sem_issues_elegiveis"
            ref = escopo.referencia(pid)
            item = {"id": pid, "situacao": situacao, "motivos": [escopo.MOTIVOS[m] for m in motivos],
                    "issues_elegiveis": por_proj.get(pid, 0) if situacao == "ativo" else 0, "referencia": ref}
            if cli.simulado:      # nome e chave do SIMULADOR: fictícios, nunca apresentados como o projeto real
                item.update({"chave": ref["chave"], "nome": None, "chave_simulada": p.get("key"), "nome_simulado": p.get("name"),
                             "dados_ficticios": True, "url": None})
            else:                 # integração ativa: nome e chave vêm da API do JIRA
                item.update({"chave": p.get("key") or ref["chave"], "nome": p.get("name"), "dados_ficticios": False,
                             "url": cli.site_web + f"/browse/{p.get('key')}" if p.get("key") else None})
            projetos.append(item)
        sugestoes = [p for k, p in categoria.items() if k not in escopo.PROJETOS_APROVADOS
                     and p.get("key") not in escopo.PROJETOS_EXCLUIDOS_CHAVE]
        res = {"versao_regra": escopo.VERSAO_REGRA, "simulado": cli.simulado, "projetos": projetos,
               "fonte_dados": "simulador" if cli.simulado else "jira_corporativo",
               "total_issues_elegiveis": sum(x["issues_elegiveis"] for x in projetos),
               "bloqueadas_por_motivo": bloqueadas,
               "bloqueadas_por_motivo_texto": {escopo.MOTIVOS.get(k, k): v for k, v in sorted(bloqueadas.items())},
               "sugestoes_nao_aprovadas": len(sugestoes),
               "aviso_sugestoes": "Projetos da categoria fora da lista aprovada não são consultados nem importados; "
                                  "a inclusão exige nova aprovação explícita." if sugestoes else None,
               "limite_atingido": len(issues) >= LIMITE_LISTAGEM}
        escopo.auditar("listagem", usuario=usuario, jql_usada=q, incluidas=len(elegiveis), bloqueadas=bloqueadas,
                       modo=_modo(cli), rg=rg, extra={"sugestoes_nao_aprovadas": len(sugestoes),
                                                      "projetos_bloqueados": sum(1 for x in projetos if x["situacao"] == "bloqueado")})
        return res
    finally:
        if cliente is None:
            cli.fechar()


# ------------------------------------------------------------------ descoberta (etapas 4 e 7)
def _filha_direta(it: dict, vinculo: dict) -> bool:
    """A demanda é filha DIRETA da demanda vinculada? (pelo id do pai; o simulador informa só a chave)"""
    pai = (it.get("fields") or {}).get("parent") or {}
    return bool(pai) and (str(pai.get("id") or "") == str(vinculo.get("issue_id")) if pai.get("id")
                          else pai.get("key") == vinculo.get("issue_chave"))


def descobrir(referencia: str, *, nome_projeto: str = "", cliente: ClienteJira | None = None, usuario: str = "",
              vinculo: dict | None = None) -> dict:
    """``vinculo`` (regra 2026-12-04.1, condição 6b): ``{"projeto_qa_id", "issue_id"}`` do vínculo ATIVO de uma demanda com
    o Projeto QA de destino, conferido por quem chama (``app.fontes.descobrir``). Só vale para a própria demanda vinculada
    e para as filhas diretas dela; demandas apenas relacionadas por link continuam na condição 6a."""
    cli = cliente or ClienteJira()
    rg = escopo.regra()
    por_vinculo = False
    vinc_de: dict[str, str] = {}                      # chave da issue -> "propria" | "filha" (entraram pela condição 6b)
    ref = (referencia or "").strip().upper()
    if not (CHAVE_ISSUE.match(ref) or CHAVE_PROJETO.match(ref) or ID_NUMERICO.match(ref)):
        raise IntegracaoErro("Informe a chave ou o id de um projeto aprovado (ex.: PDDGT ou 17116), ou a chave de um "
                             "épico/issue (ex.: PDDGT-123).", "entrada")
    avisos: list[str] = []
    bloqueadas: dict[str, int] = {}
    issues: list[tuple[dict, str, str]] = []          # (issue, relação com a referência, confiança estrutural)
    limite = cli.cfg.max_issues
    jqls: list[str] = []
    if CHAVE_ISSUE.match(ref):
        try:
            raiz = cli.issue(ref)
        except IntegracaoErro as e:
            if e.codigo in ("sem_permissao", "nao_encontrado"):
                escopo.auditar("descoberta", usuario=usuario, alvo=ref, resultado="bloqueado", modo=_modo(cli), rg=rg,
                               bloqueadas={e.codigo: 1})
            raise
        por_vinculo = bool(vinculo) and escopo.condicao_vinculo_ativa() and str(raiz.get("id")) == str(vinculo.get("issue_id"))
        if por_vinculo:
            vinculo = {**vinculo, "issue_chave": raiz.get("key")}
        m = escopo.motivos_bloqueio(raiz, rg, vinculada=por_vinculo, usuario=usuario)
        if m:
            escopo.auditar("descoberta", usuario=usuario, alvo=ref, resultado="bloqueado", modo=_modo(cli), rg=rg,
                           bloqueadas={x: 1 for x in m})
            raise IntegracaoErro(f"Issue {ref} fora do escopo aprovado ({escopo.descrever(m)}).", "bloqueado")
        proj = _projeto_de(raiz)
        _restricao_v07(cli, proj)
        issues.append((raiz, "issue informada", "alta"))
        if por_vinculo:
            vinc_de[raiz["key"]] = "propria"
        vistos = {raiz["key"]}
        f = raiz.get("fields") or {}
        q = escopo.jql(escopo.restricao_filhas(ref), rg=rg, vinculada=por_vinculo)
        jqls.append(q)
        filhas = cli.buscar(q, limite)
        ok, blq = escopo.filtrar(filhas, rg, vinculada=por_vinculo, usuario=usuario)     # cada filha passa pelas demais condições
        _soma(bloqueadas, blq)
        for i in ok:
            if i["key"] not in vistos and len(issues) < limite:
                vistos.add(i["key"])
                issues.append((i, "filha do épico informado", "alta"))
                if por_vinculo:
                    vinc_de[i["key"]] = "filha"
        relacionados = [(s["key"], "subtarefa da issue informada", "alta") for s in f.get("subtasks") or []]
        for lk in f.get("issuelinks") or []:
            o = lk.get("outwardIssue") or lk.get("inwardIssue") or {}
            if o.get("key"):
                relacionados.append((o["key"], "vinculada à issue informada", "media"))
        for chave, relacao, conf in relacionados:
            if chave in vistos:
                continue
            vistos.add(chave)
            if len(issues) >= limite:
                avisos.append(f"Limite de {limite} issues por descoberta atingido; demais relacionadas não listadas.")
                break
            try:
                it = cli.issue(chave)
            except IntegracaoErro as e:
                if e.codigo in ("sem_permissao", "nao_encontrado"):
                    _soma(bloqueadas, {"sem_permissao_ou_inexistente": 1})   # vínculo não verificável ⇒ excluído
                    continue
                raise
            # subtarefa = filha direta (condição 6b quando a mãe é a vinculada); demanda só relacionada por link = condição 6a
            filha = por_vinculo and relacao.startswith("subtarefa") and _filha_direta(it, vinculo)
            m = escopo.motivos_bloqueio(it, rg, vinculada=filha, usuario=usuario)
            if m or _projeto_de(it).get("id") != proj.get("id"):
                _soma(bloqueadas, {x: 1 for x in m} or {"outro_projeto": 1})
                continue
            issues.append((it, relacao, conf))
            if filha:
                vinc_de[it["key"]] = "filha"
    else:
        try:
            proj = cli.projeto(ref)
        except IntegracaoErro as e:
            if e.codigo in ("sem_permissao", "nao_encontrado"):
                raise IntegracaoErro(f"Projeto {ref} não encontrado ou fora do escopo aprovado.", "bloqueado") from e
            raise
        m = escopo.motivos_projeto(proj, rg)
        if m:
            escopo.auditar("descoberta", usuario=usuario, alvo=ref, resultado="bloqueado", modo=_modo(cli), rg=rg,
                           bloqueadas={x: 1 for x in m})
            raise IntegracaoErro(f"Projeto {proj.get('key') or ref} fora do escopo aprovado ({escopo.descrever(m)}).", "bloqueado")
        _restricao_v07(cli, proj)
        q = escopo.jql(escopo.restricao_projeto(str(proj["id"])), rg=rg)
        jqls.append(q)
        encontrados = cli.buscar(q + " ORDER BY updated DESC", limite + 1)
        ok, blq = escopo.filtrar(encontrados, rg)
        _soma(bloqueadas, blq)
        if len(ok) > limite:
            avisos.append(f"O projeto tem mais de {limite} issues elegíveis; listadas as {limite} atualizadas mais recentemente.")
        issues = [(i, "issue do projeto informado", "alta") for i in ok[:limite]]
        if not issues:
            raise IntegracaoErro(f"Nenhuma issue elegível no projeto {proj.get('key') or ref} "
                                 f"(criada {escopo.periodo_texto()}, em andamento, fora de Pausado/Dependência).", "nao_encontrado")
    if bloqueadas:
        avisos.append(f"{sum(bloqueadas.values())} issue(s) relacionada(s) fora do escopo aprovado não foram listadas: "
                      + ", ".join(f"{escopo.MOTIVOS.get(k, k)} ({v})" for k, v in sorted(bloqueadas.items())) + ".")
    candidatos = _candidatos(cli, issues, nome_projeto)
    for n, c in enumerate(candidatos, start=1):
        c.id = f"j{n}"
        relacao_vinculo = vinc_de.get(c.metadados.get("issue_chave") or c.metadados.get("issue"))
        if relacao_vinculo:        # entrou pela condição 6b: o download e a confirmação voltam a exigir o vínculo ativo
            c.metadados["vinculo"] = {"projeto_qa_id": vinculo["projeto_qa_id"], "issue_id": str(vinculo["issue_id"]),
                                      "issue_chave": vinculo.get("issue_chave"), "relacao": relacao_vinculo}
    escopo.auditar("descoberta", usuario=usuario, alvo=ref, jql_usada=" || ".join(jqls), incluidas=len(issues),
                   bloqueadas=bloqueadas, modo=_modo(cli), rg=rg, extra={"candidatos": len(candidatos)})
    return {"fonte": "jira", "referencia": ref, "simulado": cli.simulado, "candidatos": candidatos, "avisos": avisos,
            "issues": len(issues), "escopo": {"versao_regra": escopo.versao_regra_efetiva(), "bloqueadas_por_motivo": bloqueadas,
                                              "por_vinculo": len(vinc_de)}}


def _ident(it: dict) -> dict:
    p = _projeto_de(it)
    return {"issue_id": str(it.get("id")), "issue_chave": it.get("key"), "projeto_id": str(p.get("id")), "projeto_chave": p.get("key")}


def _candidatos(cli: ClienteJira, issues, nome_projeto: str) -> list[Candidato]:
    pre = _prefixo(cli)
    saida = []
    for it, relacao, conf in issues:
        f = it.get("fields") or {}
        chave = it["key"]
        proj = f.get("project") or {}
        ident = _ident(it)
        evid = f"{relacao}: {chave} (projeto JIRA {proj.get('key')})"
        sc = semelhanca(proj.get("name", ""), nome_projeto) if nome_projeto else None
        if sc is not None:
            evid += f"; nome do projeto JIRA “{proj.get('name')}” × projeto informado “{nome_projeto}”: semelhança {sc:.0%}"
        corr = {"criterio": relacao, "evidencia": evid,
                "confianca": conf if sc is None or sc >= 0.5 or conf == "baixa" else ("media" if conf == "alta" else confianca(sc))}
        saida.append(Candidato(
            id="", fonte="jira", tipo_item="issue", id_externo=chave, chave_origem=f"{pre}:issue:{it.get('id', chave)}",
            nome=f"jira_{chave}.md", caminho=f"jira/{chave}/jira_{chave}.md", url_web=cli.url_issue(chave), tamanho=None,
            versao_externa=f.get("updated") or "", modificado_em=f.get("updated"), extensao=".md", situacao="disponivel",
            motivo="documento Markdown gerado da issue (descrição, critérios, status, relacionamentos)", sugestao="incluir",
            correspondencia=corr, metadados={"status": (f.get("status") or {}).get("name"), "tipo": (f.get("issuetype") or {}).get("name"),
                                             "resumo": f.get("summary"), **ident}, simulado=cli.simulado))
        for a in f.get("attachment") or []:
            situacao, motivo, sugestao = avaliar_formato(a.get("filename", ""), a.get("size"), cli.cfg.max_anexo_bytes)
            saida.append(Candidato(
                id="", fonte="jira", tipo_item="anexo", id_externo=str(a.get("id")), chave_origem=f"{pre}:anexo:{a.get('id')}",
                nome=a.get("filename", "anexo"), caminho=f"jira/{chave}/anexos/{a.get('filename', 'anexo')}",
                url_web=cli.url_issue(chave), tamanho=a.get("size"), versao_externa=f"{a.get('id')}@{a.get('created', '')}",
                modificado_em=a.get("created"), extensao=extensao(a.get("filename", "")), situacao=situacao, motivo=motivo,
                sugestao=sugestao, correspondencia={**corr, "criterio": f"anexo de {chave}"},
                metadados={"issue": chave, **ident}, simulado=cli.simulado))
    return saida


# ------------------------------------------------------------------ download revalidado (etapa 5)
def _revalidar(cli: ClienteJira, ident: dict, anexo_id: str | None, contexto: str, vinculo_ativo=None, usuario: str = "") -> dict:
    """Relê a issue no JIRA e reaplica a regra; para anexo, exige que ele continue na issue. Devolve a issue atual.

    Regra 2026-12-04.1: a demanda passa pela condição 6a (período e andamento) OU pela 6b. A 6b só é aceita quando o item
    foi descoberto por vínculo, o vínculo CONTINUA ativo no Projeto QA de destino (``vinculo_ativo(projeto_qa_id, issue_id)``,
    informado por quem tem o banco) e, para filha, ela continua filha direta da demanda vinculada."""
    if not ident.get("issue_id"):
        raise IntegracaoErro(f"{contexto}: item sem identificação de issue (descoberta anterior à v0.8.0); descubra novamente.",
                             "bloqueado")
    it = cli.issue(ident["issue_id"])
    v = ident.get("vinculo") or {}
    if v and escopo.motivos_bloqueio(it, usuario=usuario):          # não passa pela 6a: só a 6b pode liberar
        if not (escopo.condicao_vinculo_ativa() and vinculo_ativo is not None
                and vinculo_ativo(v.get("projeto_qa_id"), str(v.get("issue_id")))):
            raise IntegracaoErro(f"{contexto}: a demanda {it.get('key')} só é importável pelo vínculo com o projeto, e esse vínculo "
                                 "não está ativo no projeto de destino. Vincule a demanda ao projeto e descubra novamente.", "bloqueado")
        if not (str(it.get("id")) == str(v.get("issue_id")) or _filha_direta(it, v)):
            raise IntegracaoErro(f"{contexto}: a demanda {it.get('key')} deixou de ser filha direta da demanda vinculada.", "bloqueado")
        escopo.exigir_issue(it, contexto, vinculada=True, usuario=usuario)
    else:
        escopo.exigir_issue(it, contexto, usuario=usuario)
    if ident.get("projeto_id") and str(_projeto_de(it).get("id")) != str(ident["projeto_id"]):
        raise IntegracaoErro(f"{contexto}: a issue {it.get('key')} mudou de projeto desde a descoberta.", "bloqueado")
    if anexo_id is not None and anexo_id not in {str(a.get("id")) for a in (it.get("fields") or {}).get("attachment") or []}:
        raise IntegracaoErro(f"{contexto}: o anexo {anexo_id} não pertence mais à issue {it.get('key')}.", "bloqueado")
    return it


def obter_conteudo(cand: dict, cliente: ClienteJira | None = None, *, vinculo_ativo=None, usuario: str = "") -> tuple[bytes, dict]:
    """(conteúdo, versão atual) de UM candidato selecionado, depois de revalidar o escopo no JIRA."""
    cli = cliente or ClienteJira()
    meta = cand.get("metadados") or {}
    anexo = cand["tipo_item"] == "anexo"
    it = _revalidar(cli, meta, cand["id_externo"] if anexo else None, f"Download de “{cand['nome']}”", vinculo_ativo, usuario)
    vinc = {"vinculo": meta["vinculo"]} if meta.get("vinculo") else {}       # segue com o item até a confirmação
    if not anexo:
        atualizada = (it.get("fields") or {}).get("updated") or cand.get("versao_externa", "")
        md = issue_para_markdown(it, url_web=cli.url_issue(it["key"]), simulado=cli.simulado,
                                 extraido_em=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                 campo_criterios=cli.cfg.campo_criterios)
        return md.encode("utf-8"), {"versao_externa": atualizada, "modificado_em": atualizada, "jira": {**_ident(it), **vinc}}
    if cand.get("tamanho") and cand["tamanho"] > cli.cfg.max_anexo_bytes:
        raise IntegracaoErro(f"“{cand['nome']}” excede o limite por arquivo.", "acima_do_limite")
    return cli.baixar_anexo(cand["id_externo"], cli.cfg.max_anexo_bytes), {"jira": {**_ident(it), "anexo_id": cand["id_externo"], **vinc}}


# ------------------------------------------------------------------ revalidação na confirmação (etapa 6)
def revalidar_origens(origens: list[dict], *, usuario: str = "", cliente: ClienteJira | None = None, vinculo_ativo=None) -> list[dict]:
    """Revalida no JIRA cada item de origem JIRA marcado para importar. Devolve ``[{caminho, motivo}]`` dos itens
    que deixaram de atender ao escopo (vazio = todos válidos). Falha de comunicação propaga ``IntegracaoErro``
    (a confirmação é recusada: sem revalidação, nada é gravado)."""
    if not origens:
        return []
    cli = cliente or ClienteJira()
    falhas: list[dict] = []
    motivos: dict[str, int] = {}
    try:
        for o in origens:
            ident = o.get("jira") or {}
            try:
                _revalidar(cli, ident, ident.get("anexo_id"), "Confirmação", vinculo_ativo, usuario)
            except IntegracaoErro as e:
                if e.codigo not in ("bloqueado", "sem_permissao", "nao_encontrado"):
                    raise
                falhas.append({"caminho": o.get("caminho_externo") or o.get("chave_origem"), "motivo": str(e)})
                motivos[e.codigo] = motivos.get(e.codigo, 0) + 1
        escopo.auditar("confirmacao", usuario=usuario, alvo=f"{len(origens)} item(ns) JIRA", incluidas=len(origens) - len(falhas),
                       bloqueadas=motivos, resultado="ok" if not falhas else "bloqueado", modo=_modo(cli))
    finally:
        if cliente is None:
            cli.fechar()
    return falhas
