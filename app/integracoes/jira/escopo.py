"""Escopo JIRA aprovado (v0.8.0) — ÚNICO ponto de decisão sobre o que pode ser descoberto, baixado e importado.

Regra ``2026-11-17.1`` (decisão do responsável; ver ``escopo_aprovado.json`` e docs/integracoes/DIAGNOSTICO_JIRA_v0.8.0.md).
Uma issue está no escopo somente se TODAS as condições valem:

1. ``project.id`` na lista aprovada (ids — nunca chaves ou nomes);
2. ``project.projectCategory.id`` = 10011 (lido do JIRA a cada operação: projeto que sair da categoria é bloqueado);
3. ``created`` em 2026 no fuso de São Paulo;
4. ``status.statusCategory.id`` = 4 (*In Progress*) — nunca pelo nome do status;
5. status diferente de Pausado e Dependência, pelos ids oficiais (10345, 10409) **ou** pelo nome normalizado;
6. Team (``customfield_10001``) vazio ou igual à equipe da equipe; Equipe (``customfield_10292``) vazio ou igual à opção da equipe;
7. fora das exclusões explícitas (CINAV-23; GDPP e os seis projetos fora da categoria).

Barreiras: (a) a JQL é montada SÓ aqui, a partir de ids validados, e a restrição do pedido entra isolada em
parênteses; (b) cada issue retornada passa por ``motivos_bloqueio`` antes de virar candidato; (c) o download e a
confirmação releem a issue e reaplicam a regra (``jira.descoberta.obter_conteudo`` e ``revalidar_origens``).
O ambiente (``JIRA_ESCOPO_PROJETOS_IDS``) só RESTRINGE a lista aprovada; ids fora dela são ignorados com aviso.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .. import auditoria
from ..contratos import IntegracaoErro

ARQUIVO = Path(__file__).with_name("escopo_aprovado.json")
_DADOS = json.loads(ARQUIVO.read_text(encoding="utf-8"))

VERSAO_REGRA: str = _DADOS["versao_regra"]
PROJETOS_APROVADOS: frozenset[str] = frozenset(_DADOS["projetos_aprovados"])
CATEGORIA: str = str(_DADOS["categoria_projeto_id"])
STATUS_CATEGORIA_EM_ANDAMENTO: int = int(_DADOS["status_categoria_id"])
STATUS_BLOQUEADOS_ID: frozenset[str] = frozenset(_DADOS["status_bloqueados"])
TEAM_CAMPO, TEAM_ID = _DADOS["campo_team"], _DADOS["team_id"]
EQUIPE_CAMPO, EQUIPE_OPCAO = _DADOS["campo_equipe"], str(_DADOS["equipe_opcao_id"])
ISSUES_BLOQUEADAS: frozenset[str] = frozenset(_DADOS["issues_bloqueadas"])
PROJETOS_EXCLUIDOS_CHAVE: frozenset[str] = frozenset(_DADOS["projetos_excluidos_chave"])
INICIO, FIM = _DADOS["periodo_criacao"]["inicio"], _DADOS["periodo_criacao"]["fim_exclusivo"]
ANO = int(INICIO[:4])


def periodo_texto() -> str:
    """Como o período de criação da regra vigente aparece nas mensagens. O período vem SÓ de ``escopo_aprovado.json``
    (``periodo_criacao``): nenhum ano fica fixado no código. Trocar o período é mudar o arquivo aprovado, com nova
    aprovação explícita — o ambiente não o altera."""
    if INICIO[4:] == "-01-01" and FIM == f"{int(INICIO[:4]) + 1}-01-01":
        return f"em {INICIO[:4]}"
    return f"entre {INICIO} e {FIM} (exclusivo)"
# America/Sao_Paulo está em UTC-03:00 fixo desde 2019 (sem horário de verão); deslocamento fixo evita depender do
# pacote tzdata no Windows. Revisar se a legislação mudar.
FUSO = timezone(timedelta(hours=-3), "America/Sao_Paulo")

# Identificação de referência (chave e nome registrados na aprovação) — só para IDENTIFICAR os ids quando a plataforma
# não consulta o JIRA; nunca autoriza nada (a autorização continua sendo PROJETOS_APROVADOS).
_REFERENCIA = json.loads(ARQUIVO.with_name("escopo_referencia.json").read_text(encoding="utf-8"))
REFERENCIA: dict[str, dict] = _REFERENCIA["projetos"]
assert set(REFERENCIA) == PROJETOS_APROVADOS and all(REFERENCIA[i]["chave"] == _DADOS["projetos_aprovados"][i] for i in REFERENCIA), \
    "escopo_referencia.json diverge da lista aprovada"


def referencia(projeto_id: str) -> dict | None:
    r = REFERENCIA.get(str(projeto_id))
    if not r:
        return None
    return {"chave": r["chave"], "nome": r["nome"], "fonte": "registro da aprovação",
            "registrado_em": _REFERENCIA["registrado_em"], "conferido_em": _REFERENCIA["conferido_em"]}


ID_NUMERICO = re.compile(r"^\d{1,12}$")
CHAVE_ISSUE = re.compile(r"^[A-Z][A-Z0-9_]{1,19}-\d{1,9}$")
CHAVE_PROJETO = re.compile(r"^[A-Z][A-Z0-9_]{1,19}$")
for _i in PROJETOS_APROVADOS | STATUS_BLOQUEADOS_ID | {CATEGORIA, EQUIPE_OPCAO}:
    assert ID_NUMERICO.match(_i), f"identificador inválido no escopo aprovado: {_i!r}"
assert re.fullmatch(r"[0-9a-f-]{36}", TEAM_ID) and all(CHAVE_ISSUE.match(k) for k in ISSUES_BLOQUEADAS)

CAMPOS_REGRA = ("project", "status", "created", TEAM_CAMPO, EQUIPE_CAMPO)
MOTIVOS = {
    "projeto_nao_aprovado": "projeto fora da lista aprovada",
    "projeto_restrito_ambiente": "projeto aprovado, mas fora da restrição configurada no ambiente",
    "categoria_diferente": "projeto fora da categoria 10011 (Equipe Engenharia de Dados)",
    "projeto_excluido": "projeto explicitamente excluído",
    "issue_bloqueada": "issue explicitamente bloqueada",
    "criacao_fora_do_periodo": f"issue não criada {periodo_texto()}",
    "criacao_invalida": "data de criação ausente ou inválida",
    "status_categoria_nao_em_andamento": "categoria de status diferente de In Progress",
    "status_bloqueado": "status Pausado ou Dependência",
    "team_divergente": "campo Team aponta outra equipe",
    "equipe_divergente": "campo Equipe aponta outra equipe",
    "sem_permissao_ou_inexistente": "issue relacionada sem permissão ou inexistente (vínculo não verificável)",
    "outro_projeto": "issue relacionada de outro projeto",
    "usuario_nao_autorizado": "usuário sem autorização para este projeto do JIRA",
}
_NOMES_BLOQUEADOS = frozenset(unicodedata.normalize("NFKD", n).encode("ascii", "ignore").decode().strip().casefold()
                              for n in _DADOS["status_bloqueados"].values())


def _norm(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(c)).strip().casefold()


@dataclass(frozen=True)
class Regra:
    """Lista efetiva = aprovados ∩ restrição do ambiente (nunca maior que a aprovada)."""
    efetivos: frozenset[str]
    restricao_ambiente: tuple[str, ...]
    ignorados_ambiente: tuple[str, ...]

    @property
    def hash_ids(self) -> str:
        return hashlib.sha256(",".join(sorted(self.efetivos, key=int)).encode()).hexdigest()[:16]

    def publico(self) -> dict:
        return {"versao_regra": VERSAO_REGRA, "regra_importacao": regra_importacao(), "versao_regra_efetiva": versao_regra_efetiva(),
                "equipe": _DADOS["equipe"], "categoria_projeto_id": CATEGORIA,
                "projetos_aprovados": len(PROJETOS_APROVADOS), "projetos_efetivos": len(self.efetivos),
                "projetos": [{"id": i, "chave_na_aprovacao": _DADOS["projetos_aprovados"][i], "efetivo": i in self.efetivos}
                             for i in sorted(PROJETOS_APROVADOS, key=int)],
                "restricao_ambiente": list(self.restricao_ambiente) or None,
                "ignorados_ambiente": list(self.ignorados_ambiente) or None,
                "criterios": {"criacao": f"{INICIO} a {FIM} (exclusivo), fuso America/Sao_Paulo",
                              "status_categoria": "In Progress (id 4)",
                              "status_excluidos": [f"{v} ({k})" for k, v in _DADOS["status_bloqueados"].items()],
                              "team": f"{TEAM_CAMPO} vazio ou {TEAM_ID}", "equipe": f"{EQUIPE_CAMPO} vazio ou opção {EQUIPE_OPCAO}",
                              "issues_bloqueadas": sorted(ISSUES_BLOQUEADAS),
                              "projetos_excluidos": sorted(PROJETOS_EXCLUIDOS_CHAVE),
                              "vinculo": ("demanda vinculada ao Projeto QA de destino (ou filha direta dela): qualquer ano e situação"
                                          if condicao_vinculo_ativa() else "condição de vínculo desligada")},
                "hash_ids": self.hash_ids, "jql_base": jql(rg=self)}


# ------------------------------------------------------------------ regra de importação 2026-12-04.1 (aprovada em 04/12/2026)
# Uma demanda só pode ser descoberta, baixada e importada se valem as condições 1 a 5 (projeto aprovado por id, categoria da
# Equipe, status diferente de Pausado e Dependência, Team/Equipe, exclusões explícitas) E uma destas:
#   6a. foi criada no período aprovado (``periodo_criacao``) e está em andamento — a regra 2026-11-17.1, mantida; ou
#   6b. está VINCULADA ao Projeto QA de destino por vínculo ativo confirmado por uma pessoa — ela própria ou uma filha direta
#       dela (história de épico vinculado, subtarefa de história vinculada) —, qualquer que seja o ano ou a situação.
# O vínculo do projeto JIRA inteiro NÃO libera a 6b. Este módulo não lê o banco: quem chama informa ``vinculada=True`` depois
# de conferir o vínculo ativo (``app.fontes.vinculo_jira_ativo``); a conferência se repete no download e na confirmação.
# A condição 6b nasce DESLIGADA (``restrita``). Liga-se só com ``JIRA_REGRA_IMPORTACAO=ampliada`` e com o JIRA em modo
# ``simulado`` ou ``ativo``. O uso no JIRA corporativo foi autorizado pela responsável em 04/12/2026 (até então a condição só
# existia com o simulador); os critérios 1 a 5, a exigência de vínculo ativo confirmado por pessoa e a repetição da
# conferência no download e na confirmação não mudaram. Com o JIRA desabilitado, ou sem a variável, vale a regra restrita.
# A pesquisa para VINCULAR (``jql_pesquisa``) é outra autorização: todos os anos e situações, só metadados de exibição.
REGRA_VINCULO = "2026-12-04.1"
REGRA_AMPLIADA = REGRA_VINCULO          # nome anterior, mantido para quem o importa


def condicao_vinculo_ativa() -> bool:
    """A condição 6b está ligada? Só com ``JIRA_REGRA_IMPORTACAO=ampliada`` e com o JIRA em modo simulado ou ativo
    (JIRA corporativo: autorização da responsável de 04/12/2026). Qualquer outro valor da variável mantém a regra restrita."""
    from .. import configuracao
    pedido = os.getenv("JIRA_REGRA_IMPORTACAO", "restrita").strip().lower()
    return pedido == "ampliada" and configuracao.modo("jira") in ("simulado", "ativo")


def regra_importacao() -> str:
    """``ampliada`` = regra 2026-12-04.1 com a condição de vínculo ligada; ``restrita`` = só a condição 6a."""
    return "ampliada" if condicao_vinculo_ativa() else "restrita"


def versao_regra_efetiva() -> str:
    return REGRA_VINCULO if condicao_vinculo_ativa() else VERSAO_REGRA


def usuario_autorizado(projeto_jira_id: str, usuario: str = "") -> bool:
    """PONTO ÚNICO da autorização por usuário (item 9 da regra). O modelo de acesso do JIRA ainda não foi decidido:
    hoje todo usuário com entrada na aplicação é aceito. Quando houver decisão, a restrição entra AQUI — a pesquisa, a
    descoberta, o download e a confirmação já passam por esta função. Nenhuma estrutura de segregação foi criada."""
    return True


def regra() -> Regra:
    bruto = [x.strip() for x in os.getenv("JIRA_ESCOPO_PROJETOS_IDS", "").split(",") if x.strip()]
    if not bruto:
        return Regra(PROJETOS_APROVADOS, (), ())
    validos = tuple(x for x in bruto if x in PROJETOS_APROVADOS)
    ignorados = tuple(x for x in bruto if x not in PROJETOS_APROVADOS)
    return Regra(frozenset(validos), tuple(bruto), ignorados)   # restrição sem ids válidos ⇒ nenhum projeto


# ------------------------------------------------------------------ verificação (segunda barreira)
def motivos_projeto(projeto: dict | None, rg: Regra | None = None) -> list[str]:
    rg = rg or regra()
    p = projeto or {}
    pid = str(p.get("id", ""))
    m: list[str] = []
    if pid not in PROJETOS_APROVADOS:
        m.append("projeto_nao_aprovado")
    elif pid not in rg.efetivos:
        m.append("projeto_restrito_ambiente")
    if str((p.get("projectCategory") or {}).get("id", "")) != CATEGORIA:
        m.append("categoria_diferente")
    if p.get("key") in PROJETOS_EXCLUIDOS_CHAVE:
        m.append("projeto_excluido")
    return m


def _fora_do_periodo(criada: datetime) -> bool:
    """Criada fora de [INICIO, FIM) no fuso de São Paulo. Os limites vêm do arquivo aprovado."""
    ini = datetime.fromisoformat(INICIO).replace(tzinfo=FUSO)
    fim = datetime.fromisoformat(FIM).replace(tzinfo=FUSO)
    return not ini <= criada.astimezone(FUSO) < fim


def motivos_bloqueio(issue: dict | None, rg: Regra | None = None, *, vinculada: bool = False, usuario: str = "") -> list[str]:
    """Lista de motivos (códigos de ``MOTIVOS``); vazia = issue no escopo. Função pura (sem rede e sem banco).

    ``vinculada=True`` é a condição 6b da regra 2026-12-04.1: quem chama JÁ conferiu que a demanda (ou a mãe direta dela)
    tem vínculo ativo com o Projeto QA de destino. Só tem efeito com a condição ligada (``condicao_vinculo_ativa``); com o
    JIRA corporativo o parâmetro é ignorado e vale a 6a. As demais condições valem sempre, para cada demanda."""
    f = (issue or {}).get("fields") or {}
    st = f.get("status") or {}
    m = motivos_projeto(f.get("project"), rg)
    if (issue or {}).get("key") in ISSUES_BLOQUEADAS:
        m.append("issue_bloqueada")
    ampliada = vinculada and condicao_vinculo_ativa()      # 6b: ano e situação deixam de restringir SÓ para a demanda vinculada
    try:
        criada = datetime.fromisoformat(re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", str(f.get("created")).replace("Z", "+00:00")))
        if criada.tzinfo is None or (_fora_do_periodo(criada) and not ampliada):
            m.append("criacao_fora_do_periodo")
    except ValueError:
        m.append("criacao_invalida")
    if (st.get("statusCategory") or {}).get("id") != STATUS_CATEGORIA_EM_ANDAMENTO and not ampliada:
        m.append("status_categoria_nao_em_andamento")
    if not usuario_autorizado(str((f.get("project") or {}).get("id", "")), usuario):
        m.append("usuario_nao_autorizado")
    if str(st.get("id")) in STATUS_BLOQUEADOS_ID or _norm(st.get("name", "")) in _NOMES_BLOQUEADOS:
        m.append("status_bloqueado")
    team = f.get(TEAM_CAMPO)
    if team and (team.get("id") if isinstance(team, dict) else team) != TEAM_ID:
        m.append("team_divergente")
    equipe = f.get(EQUIPE_CAMPO)
    if equipe and str(equipe.get("id") if isinstance(equipe, dict) else equipe) != EQUIPE_OPCAO:
        m.append("equipe_divergente")
    return m


def descrever(motivos: list[str]) -> str:
    return "; ".join(MOTIVOS.get(x, x) for x in motivos)


def exigir_issue(issue: dict, contexto: str, rg: Regra | None = None, *, vinculada: bool = False, usuario: str = "") -> None:
    m = motivos_bloqueio(issue, rg, vinculada=vinculada, usuario=usuario)
    if m:
        raise IntegracaoErro(f"{contexto}: issue {issue.get('key') or issue.get('id')} fora do escopo aprovado ({descrever(m)}).",
                             "bloqueado")


# ------------------------------------------------------------------ JQL (primeira barreira)
def jql(restricao: str = "", rg: Regra | None = None, *, vinculada: bool = False) -> str:
    """JQL de escopo. ``restricao`` só pode vir de ``restricao_*`` (ids e chaves validados) — nunca de texto livre.
    ``vinculada=True`` (condição 6b) só é aceita COM restrição: nunca existe consulta ampla sem período e situação."""
    if vinculada and not restricao:
        raise IntegracaoErro("A condição de vínculo exige a restrição à demanda vinculada.", "entrada")
    rg = rg or regra()
    ids = ", ".join(sorted(rg.efetivos, key=int)) or "-1"          # lista vazia ⇒ nada (project = -1 não existe)
    sq = EQUIPE_CAMPO.split("_")[1]
    periodo_e_situacao = "" if vinculada and condicao_vinculo_ativa() else (
        f"AND created >= \"{INICIO}\" AND created < \"{FIM}\" AND statusCategory = {STATUS_CATEGORIA_EM_ANDAMENTO} ")
    base = (f"project in ({ids}) AND category = {CATEGORIA} {periodo_e_situacao}"
            f"AND status not in ({', '.join(sorted(STATUS_BLOQUEADOS_ID, key=int))}) "
            f"AND (\"Team[Team]\" is EMPTY OR \"Team[Team]\" = {TEAM_ID}) "
            f"AND (cf[{sq}] is EMPTY OR cf[{sq}] = {EQUIPE_OPCAO}) "
            f"AND issuekey not in ({', '.join(sorted(ISSUES_BLOQUEADAS))})")
    return f"({base}) AND ({restricao})" if restricao else base


# ------------------------------------------------------------------ exibição (v0.8.0, decisão 1 de 18/11/2026)
# Leitura SÓ de metadados de TODAS as issues dos projetos aprovados (inclusive concluídas), para mostrar histórico e
# andamento. Autorização SEPARADA da importação: estas issues nunca viram candidato, nada é baixado e os campos são fixos
# (sem descrição, comentários ou anexos). A JQL de importação continua sendo ``jql()``.
CAMPOS_EXIBICAO = ("summary", "status", "issuetype", "parent", "project", "created", "updated", "resolutiondate", "duedate",
                   # estrutura institucional (skill po-estrutura-projetos-dados, seção 11): etiquetas, resolução, datas
                   # institucionais, motivo do ajuste, fase de entrega e pré-projeto — todos metadados, nenhum conteúdo
                   "labels", "resolution", "customfield_10049", "customfield_10050", "customfield_10696", "customfield_11191",
                   "customfield_11224", "customfield_12806")
CAMPO_RESPONSAVEL = "assignee"          # Responsável (nunca "reporter"/Relator); pedido só com JIRA_EXIBIR_RESPONSAVEL=true


def exibir_responsavel() -> bool:
    """Exibição autorizada em 18/11/2026 e ligada no ``.env`` da v0.8.0. Sem a variável, o código NÃO pede nem mostra o
    responsável (o padrão seguro continua sendo não exibir)."""
    return os.getenv("JIRA_EXIBIR_RESPONSAVEL", "false").strip().lower() in ("1", "true", "sim", "yes")


LIMITE_EXIBICAO = 1000


def projeto_autorizado(projeto_id: str, rg: Regra | None = None) -> str:
    """Primeira barreira das leituras de exibição: o id precisa estar na lista efetiva ANTES de qualquer chamada ao JIRA."""
    rg = rg or regra()
    v = str(projeto_id).strip()
    if not ID_NUMERICO.match(v):
        raise IntegracaoErro("Informe o id numérico de um projeto aprovado.", "entrada")
    if v not in PROJETOS_APROVADOS:
        raise IntegracaoErro(f"Projeto {v} fora da lista aprovada.", "bloqueado")
    if v not in rg.efetivos:
        raise IntegracaoErro(f"Projeto {v} fora da restrição configurada no ambiente.", "bloqueado")
    return v


def exigir_projeto(projeto: dict, contexto: str, rg: Regra | None = None) -> None:
    """Segunda barreira: o projeto lido no JIRA continua aprovado, na categoria 10011 e fora das exclusões."""
    m = motivos_projeto(projeto, rg)
    if m:
        raise IntegracaoErro(f"{contexto}: projeto {projeto.get('key') or projeto.get('id')} fora do escopo aprovado "
                             f"({descrever(m)}).", "bloqueado")


def jql_exibicao(projeto_id: str, rg: Regra | None = None) -> str:
    """JQL das leituras de exibição: um projeto aprovado, categoria 10011, todas as datas e situações (histórico)."""
    pid = projeto_autorizado(projeto_id, rg)
    return f"project = {pid} AND category = {CATEGORIA} AND issuekey not in ({', '.join(sorted(ISSUES_BLOQUEADAS))})"


def restricao_projeto(projeto_id: str) -> str:
    if not ID_NUMERICO.match(str(projeto_id)):
        raise IntegracaoErro("Identificador de projeto inválido.", "entrada")
    return f"project = {projeto_id}"


def restricao_filhas(chave_ou_id: str) -> str:
    v = str(chave_ou_id).upper()
    if not (CHAVE_ISSUE.match(v) or ID_NUMERICO.match(v)):
        raise IntegracaoErro("Identificador de issue inválido.", "entrada")
    return f'parent = "{v}"'


def restricao_issues(chaves: list[str]) -> str:
    vs = [str(c).upper() for c in chaves]
    if not vs or not all(CHAVE_ISSUE.match(v) or ID_NUMERICO.match(v) for v in vs):
        raise IntegracaoErro("Identificador de issue inválido.", "entrada")
    return f"issuekey in ({', '.join(vs)})"


def filtrar(issues: list[dict], rg: Regra | None = None, *, vinculada: bool = False,
            usuario: str = "") -> tuple[list[dict], dict[str, int]]:
    rg = rg or regra()
    ok, contagem = [], {}
    for i in issues:
        m = motivos_bloqueio(i, rg, vinculada=vinculada, usuario=usuario)
        if m:
            for x in m:
                contagem[x] = contagem.get(x, 0) + 1
        else:
            ok.append(i)
    return ok, contagem


# ------------------------------------------------------------------ pesquisa de demandas (MVP 1.1, decisão D2 de 27/11/2026)
# Pesquisa para EXIBIR e ASSOCIAR demandas a um projeto do QA: todos os anos e situações, sempre dentro dos projetos
# aprovados e só com os campos de exibição. NÃO muda a regra de importação: ``jql()`` e ``motivos_bloqueio`` continuam
# decidindo o que pode ser baixado. O texto digitado nunca entra como JQL: é reduzido a letras, números e espaços e
# vira o VALOR de ``summary ~``; chaves, anos e categorias são validados; tipos e categorias vêm de listas fechadas.
TIPOS_PESQUISA = ("epico", "historia", "tarefa", "subtarefa")
CATEGORIAS_PESQUISA = {"a_fazer": 2, "em_andamento": 4, "concluida": 3}
LIMITE_PESQUISA = 100
_FORA_DO_TEXTO = re.compile(r"[^0-9A-Za-zÀ-ÖØ-öø-ÿ ]")


def texto_pesquisa(texto: str | None) -> str:
    """Texto de pesquisa reduzido a letras, números e espaços (até 80 caracteres). Aspas, parênteses, operadores e
    qualquer outro símbolo são descartados, de modo que o texto não consegue alterar a consulta."""
    return re.sub(r"\s+", " ", _FORA_DO_TEXTO.sub(" ", str(texto or ""))).strip()[:80]


def ano_pesquisa(valor) -> int | None:
    if valor in (None, "", "todos"):
        return None
    try:
        ano = int(valor)
    except (TypeError, ValueError) as e:
        raise IntegracaoErro("Ano inválido.", "entrada") from e
    if not 2000 <= ano <= 2100:
        raise IntegracaoErro("Ano inválido.", "entrada")
    return ano


def jql_pesquisa(*, projetos: list[str] | None = None, texto: str = "", chaves: list[str] | None = None,
                 tipos: tuple[str, ...] = (), categorias: tuple[str, ...] = (), ano_de: int | None = None,
                 ano_ate: int | None = None, rg: Regra | None = None) -> str:
    """JQL da pesquisa de demandas. Todos os pedaços vêm de valores validados aqui; nada é concatenado como veio."""
    rg = rg or regra()
    ids = sorted({projeto_autorizado(p, rg) for p in projetos}, key=int) if projetos else sorted(rg.efetivos, key=int)
    partes = [f"project in ({', '.join(ids) or '-1'})", f"category = {CATEGORIA}",
              f"issuekey not in ({', '.join(sorted(ISSUES_BLOQUEADAS))})"]
    if chaves:
        partes.append(restricao_issues(chaves))
    t = texto_pesquisa(texto)
    if t:
        partes.append(f'summary ~ "{t}"')
    if any(x not in TIPOS_PESQUISA for x in tipos) or any(x not in CATEGORIAS_PESQUISA for x in categorias):
        raise IntegracaoErro("Filtro de tipo ou de situação inválido.", "entrada")
    if tipos and set(tipos) == {"subtarefa"}:
        partes.append("issuetype in subTaskIssueTypes()")
    elif tipos and "subtarefa" not in tipos:
        partes.append("issuetype in standardIssueTypes()")
    if categorias:
        partes.append(f"statusCategory in ({', '.join(str(CATEGORIAS_PESQUISA[c]) for c in sorted(set(categorias)))})")
    de, ate = ano_pesquisa(ano_de), ano_pesquisa(ano_ate)
    if de and ate and de > ate:
        raise IntegracaoErro("Período inválido: o ano inicial é maior que o final.", "entrada")
    if de:
        partes.append(f'created >= "{de}-01-01"')
    if ate:
        partes.append(f'created < "{ate + 1}-01-01"')
    return " AND ".join(partes)


def ano_de_criacao(issue: dict) -> int | None:
    try:
        criada = datetime.fromisoformat(re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2",
                                               str(((issue or {}).get("fields") or {}).get("created")).replace("Z", "+00:00")))
    except ValueError:
        return None
    return criada.astimezone(FUSO).year if criada.tzinfo else criada.year


# ------------------------------------------------------------------ auditoria dos filtros
def auditar(operacao: str, *, usuario: str = "", alvo: str = "", jql_usada: str | None = None, incluidas: int | None = None,
            bloqueadas: dict[str, int] | None = None, resultado: str = "ok", modo: str = "", extra: dict | None = None,
            rg: Regra | None = None) -> None:
    """Registra o filtro aplicado: versão da regra, hash/quantidade dos ids, JQL efetiva e contagens por motivo.
    Nunca registra conteúdo de issue, token ou e-mail."""
    rg = rg or regra()
    det = {"versao_regra": versao_regra_efetiva(), "regra_importacao": regra_importacao(), "ids_hash": rg.hash_ids, "ids_qtd": len(rg.efetivos),
           "restricao_ambiente": bool(rg.restricao_ambiente)}
    if jql_usada is not None:
        det["jql"] = jql_usada[:2000]
    if incluidas is not None:
        det["incluidas"] = incluidas
    if bloqueadas:
        det["bloqueadas_por_motivo"] = dict(sorted(bloqueadas.items()))
    det.update(extra or {})
    auditoria.registrar("jira", f"escopo_{operacao}", resultado=resultado, modo=modo, usuario=usuario, alvo=alvo[:200], detalhes=det)
