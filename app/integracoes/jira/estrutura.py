"""Estrutura institucional dos projetos da Equipe Engenharia de Dados (skill ``po-estrutura-projetos-dados`` v3.0, 17/11/2026).

Funções PURAS (sem rede) sobre os metadados de exibição das issues:

* **Etapas** (seção 3): 7 obrigatórias — Gestão do Projeto (transversal, fora da sequência), Estruturação, Homologação,
  Qualidade e Segurança dos Dados, Implantação em Produção, Governança, Encerramento — e 5 de desenvolvimento opcionais,
  entre Estruturação e Homologação. Sinônimos da seção 3. Épico sem etapa correspondente = "fora do modelo". A "Fase N"
  (campo Fase Projeto ou título) é a fase de ENTREGA, nunca uma etapa do ciclo de vida.
* **Hierarquia**: projeto → épicos → histórias → subtarefas (``issuetype.subtask``/``hierarchyLevel`` e ``parent``).
* **Acompanhamento** (decisão de 18/11/2026): três situações — Concluído, Em andamento, Planejado — pela categoria do status
  de CADA card (épico, história, subtarefa), preservando o status original. O épico vale pelo próprio status (nunca pelo das
  histórias); divergências são indicadas à parte. Sem percentual e sem os cálculos do Jiramon. O épico com a etiqueta
  ``gestao-projeto`` (transversal) fica fora das contagens e do período.
* **Datas** (seção 11): Data Inicial ``customfield_10049``, Data Final ``customfield_10050`` (linha de base), Data Final
  Ajustada ``customfield_10696`` (prevalece como prazo vigente, sem apagar a original) e Motivo do Ajuste ``customfield_11191``.
"""
from __future__ import annotations

import html
import re
import unicodedata
from datetime import date

CAMPO_DATA_INICIAL = "customfield_10049"
CAMPO_DATA_FINAL = "customfield_10050"
CAMPO_DATA_FINAL_AJUSTADA = "customfield_10696"
CAMPO_MOTIVO_AJUSTE = "customfield_11191"
CAMPO_FASE_PROJETO = "customfield_11224"
CAMPO_PRE_PROJETO = "customfield_12806"
CAMPOS_ESTRUTURA = ("labels", "resolution", CAMPO_DATA_INICIAL, CAMPO_DATA_FINAL, CAMPO_DATA_FINAL_AJUSTADA,
                    CAMPO_MOTIVO_AJUSTE, CAMPO_FASE_PROJETO, CAMPO_PRE_PROJETO)
ETIQUETA_GESTAO = "gestao-projeto"

# (id, nome padrão, fase, obrigatória, ordem na sequência; Gestão = 0 e fica fora da sequência)
ETAPAS = (
    ("gestao", "Gestão do Projeto", "Gestão (transversal)", True, 0),
    ("estruturacao", "Estruturação do Projeto", "Upstream", True, 1),
    ("integracoes", "Integrações", "Desenvolvimento", False, 2),
    ("lists", "Microsoft Lists", "Desenvolvimento", False, 3),
    ("carga", "Carga e Cubo de Dados", "Desenvolvimento", False, 4),
    ("modelo", "Modelo Semântico em Power BI", "Desenvolvimento", False, 5),
    ("produto", "Produto de Dados em Power BI", "Desenvolvimento", False, 6),
    ("homologacao", "Homologação", "Validação", True, 7),
    ("qualidade", "Qualidade e Segurança dos Dados", "Validação", True, 8),
    ("implantacao", "Implantação em Produção", "Entrega e governança", True, 9),
    ("governanca", "Governança", "Entrega e governança", True, 10),
    ("encerramento", "Encerramento", "Encerramento", True, 11),
)
POR_ID = {e[0]: {"id": e[0], "nome": e[1], "fase": e[2], "obrigatoria": e[3], "ordem": e[4]} for e in ETAPAS}
# nomes normalizados → etapa (nome padrão + sinônimos aceitos na seção 3); a ordem importa (mais específico primeiro)
_PADROES = (
    ("gestao", ("gestao do projeto",)),
    ("estruturacao", ("estruturacao do projeto",)),
    ("lists", ("estruturacao do microsoft lists", "microsoft lists")),
    ("integracoes", ("integracoes",)),
    ("carga", ("carga e cubo de dados", "carga de dados no formato de cubo", "carga e integracao de dados")),
    ("modelo", ("modelo semantico em power bi", "modelo semantico")),
    ("produto", ("produto de dados em power bi",)),
    ("homologacao", ("homologacao",)),
    ("qualidade", ("qualidade e seguranca dos dados", "qa")),
    ("implantacao", ("implantacao em producao", "publicacao em producao")),
    ("governanca", ("governanca do produto de dados", "governanca")),
    ("encerramento", ("encerramento",)),
)
_FASE = re.compile(r"\bfase\s*(\d+)\b", re.I)
CATEGORIA_STATUS = {2: "a_fazer", 4: "em_andamento", 3: "concluida"}


def _norm(s: str) -> str:
    t = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", t)).strip()


def classificar_nome(nome: str) -> str | None:
    """Etapa pelo nome do épico (ou da pasta): o nome padrão/sinônimo precisa ABRIR o nome, depois de remover o
    prefixo "[EXCLUIR]" e a numeração "NN " de pasta. Sufixos do projeto (" - Gestão de QBL") são aceitos."""
    n = _norm(re.sub(r"^\s*\[excluir\]\s*", "", nome or "", flags=re.I))
    n = re.sub(r"^\d{1,2}\s+", "", n)
    for etapa, padroes in _PADROES:
        for p in padroes:
            if n == p or n.startswith(p + " "):
                return etapa
    return None


def fase_entrega(campo, titulo: str) -> str | None:
    """Fase de ENTREGA (Fase 1, Fase 2…): campo Fase Projeto vence o título (seção 11). Não é etapa do ciclo de vida."""
    v = (campo or {}).get("value") if isinstance(campo, dict) else campo
    if v:
        return str(v)
    m = _FASE.search(titulo or "")
    return f"Fase {m.group(1)}" if m else None


def nivel(issue_type: dict) -> str:
    t = issue_type or {}
    nome = _norm(t.get("name", ""))
    if t.get("subtask") or t.get("hierarchyLevel") == -1 or nome in ("subtarefa", "sub task", "subtask"):
        return "subtarefa"
    if t.get("hierarchyLevel") == 1 or nome in ("epic", "epico"):
        return "epico"
    return "historia"


def _data(v) -> str | None:
    if not v:
        return None
    s = str(v)[:10]
    try:
        date.fromisoformat(s)
        return s
    except ValueError:
        return None


def datas(f: dict) -> dict:
    """Datas institucionais de um card. O prazo vigente usa a Data Final Ajustada quando existir; a original é mantida."""
    ini, fim, aj = _data(f.get(CAMPO_DATA_INICIAL)), _data(f.get(CAMPO_DATA_FINAL)), _data(f.get(CAMPO_DATA_FINAL_AJUSTADA))
    motivo = f.get(CAMPO_MOTIVO_AJUSTE)
    motivo = (motivo or {}).get("value") if isinstance(motivo, dict) else motivo
    return {"data_inicial": ini, "data_final": fim, "data_final_ajustada": aj, "prazo_vigente": aj or fim,
            "prazo_ajustado": bool(aj), "motivo_ajuste": motivo or (None if not aj else "não informado")}


# Três situações de acompanhamento (decisão de 18/11/2026): só pela CATEGORIA do status do próprio card; o nome original do
# status do JIRA é sempre preservado ao lado. Não há percentual nem cálculo de prazo do Jiramon.
SITUACAO = {"concluida": "concluido", "em_andamento": "em_andamento", "a_fazer": "planejado"}
SITUACOES = ("concluido", "em_andamento", "planejado")


def situacao(item: dict) -> str:
    return SITUACAO.get(item.get("categoria"), "planejado")


def _contagem(itens) -> dict:
    c = {s: 0 for s in SITUACOES}
    for i in itens:
        c[situacao(i)] += 1
    return c


# ------------------------------------------------------------------ árvore e acompanhamento
def montar(itens: list[dict]) -> dict:
    """``itens``: metadados de exibição (ver ``painel._metadados``) com ``nivel``, ``pai`` e datas. Devolve a estrutura do
    projeto: Gestão (transversal), etapas na ordem institucional (épico → histórias → subtarefas), conformidade e o
    acompanhamento em três situações (concluído, em andamento, planejado), sempre pelo status de cada card."""
    epicos = [i for i in itens if i["nivel"] == "epico"]
    filhos: dict[str, list[dict]] = {}
    for i in itens:
        if i["nivel"] != "epico":
            filhos.setdefault(i.get("pai") or "", []).append(i)

    def historias_de(chave: str) -> list[dict]:
        # filhos diretos que não são épicos: histórias (e subtarefas penduradas direto no épico, tratadas como histórias)
        hs = [i for i in filhos.get(chave, []) if i["nivel"] != "epico"]
        return [{**h, "subtarefas": sorted(filhos.get(h["chave"], []), key=_ordem) if h["nivel"] == "historia" else []}
                for h in sorted(hs, key=_ordem)]

    def observacao(ep: dict, hs: list[dict]) -> str | None:
        """Indica à parte quando o status do épico e o das histórias contam histórias diferentes (nada é corrigido)."""
        c = _contagem(hs)
        s = situacao(ep)
        if s == "concluido" and (c["em_andamento"] or c["planejado"]):
            return f"Épico concluído no JIRA, com {c['em_andamento'] + c['planejado']} história(s) ainda não concluída(s)."
        if s != "concluido" and hs and c["concluido"] == len(hs):
            return "Todas as histórias estão concluídas, mas o épico não está concluído no JIRA."
        if s == "planejado" and (c["em_andamento"] or c["concluido"]):
            return "Épico planejado no JIRA, mas com histórias já iniciadas."
        return None

    def bloco(ep: dict) -> dict:
        hs = historias_de(ep["chave"])
        subs = [s for h in hs for s in h["subtarefas"]]
        return {"epico": _publico(ep), "situacao": situacao(ep), "historias": [_publico(h, sub=True) for h in hs],
                "historias_por_situacao": _contagem(hs), "subtarefas_por_situacao": _contagem(subs),
                "total_historias": len(hs), "total_subtarefas": len(subs), "observacao": observacao(ep, hs),
                "fase_entrega": ep.get("fase_entrega"), "etiqueta_gestao": ETIQUETA_GESTAO in (ep.get("etiquetas") or [])}

    blocos: dict[str, dict] = {}
    fora, gestao = [], None
    for ep in sorted(epicos, key=_ordem):
        etapa = "gestao" if ETIQUETA_GESTAO in (ep.get("etiquetas") or []) else classificar_nome(ep["resumo"])
        b = bloco(ep)
        if etapa is None:
            fora.append({**b, "etapa": None})
            continue
        b["etapa"] = POR_ID[etapa]
        if etapa == "gestao":
            gestao = gestao or b
            continue
        if etapa in blocos:                                   # dois épicos da mesma etapa: o segundo é sinalizado
            fora.append({**b, "duplicado": True})
            continue
        blocos[etapa] = b
    orfas = historias_de("")                                   # histórias sem épico
    sequencia = [blocos[e[0]] for e in ETAPAS if e[0] in blocos]
    ausentes = [POR_ID[e[0]]["nome"] for e in ETAPAS if e[3] and e[0] not in blocos and not (e[0] == "gestao" and gestao)]

    # ---- acompanhamento (sem a Gestão, que é transversal): épicos, histórias e subtarefas pelo PRÓPRIO status
    acomp = [b for b in sequencia + fora if not b.get("etiqueta_gestao")]
    hs_todas = [h for b in acomp for h in historias_de(b["epico"]["chave"])] + orfas
    subs_todas = [s for h in hs_todas for s in h["subtarefas"]]
    por_status: dict[str, int] = {}
    for i in itens:
        por_status[i["status"] or "—"] = por_status.get(i["status"] or "—", 0) + 1
    # ---- período registrado nos épicos (sem a Gestão): só datas cadastradas; nada é inferido
    eps = [b["epico"] for b in acomp]
    sem_prazo = [e["chave"] for e in eps if not e["datas"]["prazo_vigente"]]
    sem_inicial = [e["chave"] for e in eps if not e["datas"]["data_inicial"]]
    inicios = [e["datas"]["data_inicial"] for e in eps if e["datas"]["data_inicial"]]
    prazos = [e["datas"]["prazo_vigente"] for e in eps if e["datas"]["prazo_vigente"]]
    data_final = max(prazos) if prazos and not sem_prazo else None
    return {
        "gestao": gestao, "etapas": sequencia, "fora_do_modelo": fora,
        "sem_epico": {"historias": [_publico(h, sub=True) for h in orfas], "por_situacao": _contagem(orfas)} if orfas else None,
        "conformidade": {"etapas_obrigatorias_ausentes": ausentes,
                         "epicos_fora_do_modelo": [x["epico"]["chave"] for x in fora if not x.get("duplicado")],
                         "epicos_duplicados": [x["epico"]["chave"] for x in fora if x.get("duplicado")],
                         "epicos_sem_data_final": sem_prazo, "epicos_sem_data_inicial": sem_inicial,
                         "gestao_sem_etiqueta": bool(gestao and not gestao["etiqueta_gestao"])},
        "acompanhamento": {
            "epicos": _contagem(b["epico"] for b in acomp), "historias": _contagem(hs_todas),
            "subtarefas": _contagem(subs_todas),
            "regra": "Concluído, Em andamento e Planejado seguem a categoria do status de cada card no JIRA (o status original "
                     "aparece ao lado). O épico vale pelo próprio status, não pelo das histórias. Sem a Gestão do Projeto "
                     "(transversal). Contagens para leitura do andamento — não são percentual nem indicador oficial.",
        },
        "cards_por_status": dict(sorted(por_status.items(), key=lambda x: -x[1])), "cards_total": len(itens),
        "datas": {"inicio": min(inicios) if inicios else None, "data_final": data_final,
                  "data_final_texto": data_final or (f"A definir ({len(sem_prazo)} épico(s) sem Data Final)" if sem_prazo else "A definir"),
                  "ultima_atualizacao": max((i["atualizada"] or "" for i in itens), default=None) or None},
        "etapas_em_andamento": [b["etapa"]["nome"] for b in sequencia if b["situacao"] == "em_andamento"],
    }


def _ordem(i: dict) -> tuple:
    m = re.search(r"-(\d+)$", i.get("chave") or "")
    return (int(m.group(1)) if m else 0, i.get("chave") or "")


def _publico(i: dict, sub: bool = False) -> dict:
    campos = ("id", "chave", "resumo", "tipo", "status", "categoria", "url", "datas", "atualizada", "responsavel",
              "elegivel_importacao", "fase_entrega")
    d = {**{k: i.get(k) for k in campos}, "situacao": situacao(i)}
    if sub:
        d["subtarefas"] = [{**{k: s.get(k) for k in campos}, "situacao": situacao(s)} for s in i.get("subtarefas") or []]
    return d


def pasta_etapa(nome_pasta: str) -> dict:
    """Etapa de uma pasta do projeto ("NN Nome da Etapa"), preservando nome e numeração reais."""
    m = re.match(r"^\s*(\d{1,2})\s+(.+)$", nome_pasta or "")
    etapa = classificar_nome(nome_pasta)
    return {"pasta": nome_pasta, "numero": m.group(1) if m else None, "etapa": POR_ID[etapa]["nome"] if etapa else None,
            "etapa_id": etapa, "grupo": _GRUPO.get(etapa, "Outras pastas")}


_GRUPO = {"gestao": "Gestão do Projeto", "estruturacao": "Estruturação", "integracoes": "Desenvolvimento",
          "lists": "Desenvolvimento", "carga": "Desenvolvimento", "modelo": "Desenvolvimento", "produto": "Desenvolvimento",
          "homologacao": "Homologação", "qualidade": "Qualidade e Segurança", "implantacao": "Implantação",
          "governanca": "Governança", "encerramento": "Encerramento"}
GRUPOS_DOCUMENTOS = ("Gestão do Projeto", "Estruturação", "Desenvolvimento", "Homologação", "Qualidade e Segurança",
                     "Implantação", "Governança", "Encerramento", "Outras pastas")


# ------------------------------------------------------------------ descrição do espaço (seção 10)
_TITULO = re.compile(r"^\s*\*?\s*(objetivo|benef[ií]cios|riscos|documenta[cç][aã]o)\s*:\s*\*?\s*(.*)$", re.I)


_BLOCO_HTML = re.compile(r"(?i)<\s*(br|/p|/li|/div|/h[1-6]|/ul|/ol|/tr)\s*/?>")


def texto_simples(descricao: str) -> str:
    """A descrição do projeto pode vir em texto, marcação wiki ou HTML (editor do JIRA Cloud): HTML vira texto com uma
    linha por bloco, itens de lista com "- " e entidades decodificadas. Só para LER os blocos; nada é reescrito."""
    t = str(descricao or "")
    if "<" in t and ">" in t:
        t = _BLOCO_HTML.sub("\n", t)
        t = re.sub(r"(?i)<\s*li[^>]*>", "- ", t)
        t = html.unescape(re.sub(r"<[^>]+>", "", t))
    return t


def blocos_descricao(descricao: str) -> dict:
    """Objetivo, Benefícios, Riscos e Documentação da descrição do espaço (padrão da seção 10). Nada é presumido:
    bloco ausente = ``None``. Aceita o título na mesma linha do texto ou em linha própria, em texto, wiki ou HTML."""
    blocos: dict[str, list[str]] = {}
    atual = None
    for linha in texto_simples(descricao).splitlines():
        m = _TITULO.match(linha)
        if m:
            atual = {"objetivo": "objetivo", "beneficios": "beneficios", "riscos": "riscos"}.get(_norm(m.group(1)), "documentacao")
            blocos.setdefault(atual, [])
            if m.group(2).strip():
                blocos[atual].append(m.group(2).strip())
            continue
        if atual and linha.strip():
            blocos[atual].append(linha.strip())

    def itens(b):
        lista = [re.sub(r"^[*\-•]\s*", "", x).rstrip(" ;.").strip() for x in blocos.get(b) or []]
        return [x for x in lista if x] or None
    obj = " ".join(blocos.get("objetivo") or []).strip() or None
    return {"objetivo": obj[:2000] if obj else None, "beneficios": itens("beneficios"), "riscos": itens("riscos"),
            "documentacao_presente": "documentacao" in blocos}

