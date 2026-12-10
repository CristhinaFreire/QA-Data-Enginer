"""Similaridade textual entre o nome de um projeto e o nome de uma pasta (MVP 1.1, 30/11/2026). Determinística, sem IA,
sem rede e sem dependência externa (só a biblioteca padrão). Funções puras.

O percentual é SIMILARIDADE TEXTUAL entre os nomes — não é a probabilidade de a pasta pertencer ao projeto. Ele serve para
ordenar sugestões; o vínculo só existe depois que uma pessoa confirma.

Como o número é calculado:
  1. normalização: sem acentos, minúsculas, pontuação e espaços repetidos viram separador;
  2. palavras vazias (de, da, do, e…) e marcadores (fictício, sintético, demonstração) são ignorados;
  3. cada palavra tem um PESO: sigla ou termo próprio em maiúsculas (GESAD, SINT) 1,5 · palavra comum 1 · entidade
     (QA Local, SESI, SENAI, IEL, CIERGS) 0,5 · número 0,3 · palavra GENÉRICA (projeto, painel, produto, dados…) 0,25;
  4. duas palavras casam com 1,0 quando são iguais; 0,95 quando só diferem em singular/plural; 0,80 quando uma é o começo
     da outra; e, para pequenas diferenças de escrita, pela razão de semelhança quando ela é de pelo menos 0,82;
  5. a ordem das palavras não importa: mede-se quanto do nome do projeto está na pasta (cobertura do projeto) e quanto da
     pasta está no projeto (cobertura da pasta), ponderados pelos pesos; a similaridade é a média harmônica das duas —
     palavras a mais ou a menos de qualquer lado reduzem o resultado;
  6. sem ao menos UMA palavra não genérica em comum, não há sugestão (evita casar só por "Projeto", "Painel", "Dados").

Correspondência EXATA: as mesmas palavras relevantes, em qualquer ordem, depois da normalização (sem contar plural).
O CONTEXTO DO CAMINHO (entidade e área nas pastas-mãe) não entra no percentual: só desempata a ordem.

Limites calibrados com os cenários sintéticos (``tests/test_sharepoint_sugestoes.py``):
  ``MINIMO`` 0,62 ........ abaixo disso a pasta não é sugerida;
  ``ALTA`` 0,85 .......... rótulo "alta similaridade";
  ``MELHOR`` 0,80 e ``FOLGA`` 0,03 ... só há "melhor correspondência" quando a primeira passa de 0,80 e supera a segunda
                          por 0,03 (somando o contexto do caminho); se não, as correspondências são tratadas como próximas.

RapidFuzz foi avaliado e não adotado nesta etapa: os nomes são curtos e a lista tem poucos milhares de pastas, de modo que
a biblioteca padrão basta; a ponderação por tipo de palavra (o que evita as sugestões por termos genéricos) teria de ser
escrita de qualquer forma; e a biblioteca acrescentaria uma dependência compilada a instalar no servidor.
"""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

MINIMO, ALTA, MELHOR, FOLGA, MAX_SUGESTOES = 0.62, 0.85, 0.80, 0.03, 5
BONUS_CONTEXTO = 0.05
VAZIAS = frozenset("de da do das dos e a o as os em no na nos nas para por com ao aos um uma".split())
MARCADORES = frozenset("ficticio ficticia ficticios sintetico sintetica sinteticos demonstracao demo exemplo teste".split())
GENERICAS = frozenset(("projeto projetos painel paineis produto produtos dado dados carga cargas relatorio relatorios dashboard dashboards bi "
                       "sistema sistemas analise analises gestao fase documentacao documentos pasta geral novo nova").split())
ENTIDADES = frozenset("qa_local sesi senai iel ciergs".split())
_PALAVRA = re.compile(r"[A-Za-zÀ-ÿ0-9]+")


def _sem_acento(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def radical(t: str) -> str:
    """Singular aproximado, só para comparar plural com singular (não é um lematizador)."""
    if len(t) <= 4:
        return t
    for fim, novo in (("oes", "ao"), ("aes", "ao"), ("ais", "al"), ("eis", "el"), ("ois", "ol"), ("ns", "m"), ("res", "r"), ("zes", "z"), ("ses", "s")):
        if t.endswith(fim):
            return t[:-len(fim)] + novo
    return t[:-1] if t.endswith("s") else t


def palavras(nome: str) -> list[dict]:
    """Palavras relevantes do nome: ``{t, peso, generica}``. Vazias e marcadores ficam de fora."""
    out, vistos = [], set()
    for bruto in _PALAVRA.findall(nome or ""):
        t = _sem_acento(bruto).lower()
        if not t or t in VAZIAS or t in MARCADORES or t in vistos:
            continue
        vistos.add(t)
        if t in GENERICAS:
            peso = 0.25
        elif t in ENTIDADES:
            peso = 0.5
        elif t.isdigit():
            peso = 0.3
        elif bruto.isupper() and 2 <= len(bruto) <= 10 and bruto.isalpha():
            peso = 1.5                                   # sigla ou termo próprio escrito em maiúsculas
        else:
            peso = 1.0
        out.append({"t": t, "peso": peso, "generica": peso <= 0.5})
    return out


def casa(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if radical(a) == radical(b):
        return 0.95
    if a.isdigit() or b.isdigit():
        return 0.0
    if min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a)):
        return 0.80
    if min(len(a), len(b)) >= 5:
        r = SequenceMatcher(None, a, b).ratio()
        if r >= 0.82:
            return round(r, 4)
    return 0.0


def _cobertura(de: list[dict], em: list[dict]) -> tuple[float, bool]:
    """(parte ponderada de ``de`` encontrada em ``em``; alguma palavra NÃO genérica casou?)"""
    total = sum(p["peso"] for p in de)
    if not total:
        return 0.0, False
    soma, relevante = 0.0, False
    for p in de:
        melhor = max((casa(p["t"], q["t"]) for q in em), default=0.0)
        soma += p["peso"] * melhor
        relevante = relevante or (melhor >= 0.8 and not p["generica"])
    return soma / total, relevante


def comparar(projeto: str, pasta: str) -> dict:
    """Similaridade entre os dois nomes: ``{similaridade (0–1), exata, relevante}``."""
    p, f = palavras(projeto), palavras(pasta)
    if not p or not f:
        return {"similaridade": 0.0, "exata": False, "relevante": False}
    exata = sorted(x["t"] for x in p) == sorted(x["t"] for x in f)
    cp, rel = _cobertura(p, f)
    cf, _ = _cobertura(f, p)
    s = 1.0 if exata else (2 * cp * cf / (cp + cf) if cp and cf else 0.0)
    if exata:
        rel = any(not x["generica"] for x in p)
    return {"similaridade": round(min(s, 0.99) if not exata else 1.0, 4), "exata": exata, "relevante": rel}


def contexto(projeto: str, pais: list[str], entidade: str = "") -> tuple[float, list[str]]:
    """(desempate de 0 a ``BONUS_CONTEXTO``, termos do projeto ou da entidade presentes nas pastas-mãe)."""
    alvo = [x["t"] for x in palavras(projeto) if x["peso"] >= 0.5 and not x["t"].isdigit()]
    if entidade:
        e = _sem_acento(entidade).lower()
        if e and e not in alvo:
            alvo.append(e)
    caminho = [x["t"] for nome in pais for x in palavras(nome)]
    achados = [t for t in alvo if any(casa(t, c) >= 0.95 for c in caminho)]
    return (BONUS_CONTEXTO * min(1.0, len(achados) / 2), achados)


def so_generico(nome: str) -> bool:
    """O nome não tem nenhuma palavra capaz de identificar o projeto (só genéricas, entidades ou números)."""
    return not any(not x["generica"] for x in palavras(nome))


def ordenar(nomes: list[str], pastas: list[dict], entidade: str = "") -> dict:
    """Até ``MAX_SUGESTOES`` pastas para um projeto conhecido por um ou mais ``nomes``. ``pastas``: itens do índice
    (``nome``, ``pais``…). Devolve ``{sugestoes, melhor, proximas, motivo}``; cada sugestão ganha ``similaridade``,
    ``similaridade_pct``, ``exata``, ``alta``, ``nome_comparado`` e ``contexto``."""
    nomes = [n for n in dict.fromkeys((n or "").strip() for n in nomes) if n]
    uteis = [n for n in nomes if not so_generico(n)]
    if not uteis:
        return {"sugestoes": [], "melhor": None, "proximas": False,
                "motivo": "O nome do projeto só tem palavras genéricas (como Projeto, Painel, Produto ou Dados): não há termo para comparar."}
    cands = []
    for f in pastas:
        melhor = None
        for n in uteis:
            c = comparar(n, f.get("nome") or "")
            if not c["relevante"] or c["similaridade"] < MINIMO:
                continue
            bonus, termos = contexto(n, f.get("pais") or [], entidade)
            ordem = c["similaridade"] + bonus + (0.5 if c["exata"] else 0)
            if melhor is None or ordem > melhor["_ordem"]:
                melhor = {**f, "similaridade": c["similaridade"], "similaridade_pct": round(c["similaridade"] * 100), "exata": c["exata"],
                          "alta": c["similaridade"] >= ALTA, "nome_comparado": n, "contexto": termos, "_ordem": ordem}
        if melhor:
            cands.append(melhor)
    cands.sort(key=lambda x: (-x["_ordem"], len(x.get("pais") or []), (x.get("nome") or "").casefold(), " / ".join(x.get("pais") or []).casefold()))
    top = cands[:MAX_SUGESTOES]
    melhor = None
    if top and (top[0]["exata"] or top[0]["similaridade"] >= MELHOR) and (len(top) == 1 or top[0]["_ordem"] - top[1]["_ordem"] >= FOLGA):
        melhor = 0
    proximas = len(top) > 1 and melhor is None
    for i, x in enumerate(top):
        x["melhor"] = i == melhor
        x.pop("_ordem", None)
    return {"sugestoes": top, "melhor": melhor, "proximas": proximas, "total_acima_do_minimo": len(cands),
            "motivo": "" if top else "Nenhuma pasta da biblioteca tem nome suficientemente parecido com o do projeto."}
