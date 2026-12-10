"""Vínculo projeto JIRA → pasta do SharePoint (v0.8.0, decisões 2–4 de 18/11/2026).

Regra determinística, sem busca no SharePoint e sem inferir pastas pelo nome do projeto:

1. **Fontes** (lidas do espaço JIRA, nunca gravadas nele): campo **URL** do espaço (primária) e link do bloco
   *Documentação* da descrição com rótulo "Pasta do projeto" ou "Documentação do projeto" (secundária). Na falta de
   ambas, um vínculo **informado manualmente** pelo desenvolvedor (registro local com usuário e data).
2. **Normalização** dos três formatos encontrados (link de compartilhamento ``/:f:/r/…``, caminho direto e
   ``Forms/AllItems.aspx?id=…``) para ``https://host/sites/<site>/<biblioteca>/<pasta>``; parâmetros (``e=``, ``d=``…)
   são descartados; URL com credenciais, porta ou link opaco é recusada.
3. **Validação:** biblioteca dentro de ``SHAREPOINT_SITES_PERMITIDOS`` (as duas bibliotecas institucionais), pasta
   ABAIXO da raiz da biblioteca (nunca a biblioteca inteira), mesma pasta não vinculada a outro projeto aprovado
   (senão **ambíguo**: bloqueado até a correção no JIRA), fontes concordantes (senão **divergente**) e item resolvido no
   Graph como **pasta** acessível à identidade do aplicativo.
4. **Situações:** vinculado · divergente · ambiguo · fora_do_permitido · ausente · invalido. Só ``vinculado`` permite a
   descoberta de documentos. O vínculo manual só é aceito quando o JIRA não oferece um vínculo válido e o projeto não
   está ambíguo.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from ...config import BASE_DIR
from .. import auditoria, configuracao
from ..contratos import IntegracaoErro, normalizar_nome
from ..sharepoint.enderecos import normalizar   # normalização única (pura) dos endereços de pasta
from . import escopo

FONTES = {"campo_url": "campo URL do espaço JIRA", "descricao": "link “Documentação” da descrição do projeto JIRA",
          "manual": "URL informada manualmente pelo desenvolvedor"}
# vínculo registrado na plataforma a partir de uma pasta escolhida pela pessoa (MVP 1.1): mesma estrutura do vínculo manual
ORIGENS_ESCOLHA = {"sugestao": "pasta sugerida pelo nome do projeto e confirmada por uma pessoa",
                   "pesquisa": "pasta localizada na pesquisa manual e confirmada por uma pessoa"}
SITUACOES = {
    "vinculado": "Vinculado",
    "divergente": "Divergente: o campo URL e a descrição apontam pastas diferentes",
    "ambiguo": "Ambíguo: a mesma pasta está vinculada a mais de um projeto aprovado",
    "fora_do_permitido": "Fora do permitido: site ou biblioteca não autorizados",
    "ausente": "Ausente: o projeto JIRA não informa a pasta de documentação",
    "invalido": "Inválido: o link não pôde ser validado",
    "nao_verificado": "Não verificado: a integração SharePoint está indisponível nesta instalação",
}
ROTULOS = ("pasta do projeto", "documentacao do projeto")
_LINK_WIKI = re.compile(r"\[([^\[\]|]{0,120})\|(https?://[^\]\s]+)\]")
_LINK_MD = re.compile(r"\[([^\[\]]{0,120})\]\((https?://[^)\s]+)\)")
_LINK_HTML = re.compile(r"<a\s[^>]*href=[\"'](https?://[^\"']+)[\"'][^>]*>(.*?)</a>", re.I | re.S)
_URL_SOLTA = re.compile(r"https?://[^\s\]\)<>\"'|]+")
CACHE_S = 300
_cache: dict[str, tuple[float, dict]] = {}
_trava = threading.Lock()


# ------------------------------------------------------------------ extração e normalização (funções puras)
def extrair_links(projeto: dict) -> list[dict]:
    """Links candidatos do espaço JIRA: campo URL e links do bloco Documentação da descrição (com rótulo aceito)."""
    saida: list[dict] = []
    url = str(projeto.get("url") or "").strip()
    if url:
        saida.append({"fonte": "campo_url", "rotulo": "campo URL", "url": url})
    for linha in str(projeto.get("description") or "").splitlines():
        texto = normalizar_nome(re.sub(r"[*_]", " ", linha))
        bloco_doc = texto.startswith("documentacao")
        achados = [(m.group(1), m.group(2)) for m in _LINK_WIKI.finditer(linha)]
        achados += [(m.group(1), m.group(2)) for m in _LINK_MD.finditer(linha)]
        achados += [(re.sub(r"<[^>]+>", "", m.group(2)), m.group(1)) for m in _LINK_HTML.finditer(linha)]
        for rotulo, u in achados:
            if normalizar_nome(rotulo) in ROTULOS or bloco_doc:
                saida.append({"fonte": "descricao", "rotulo": rotulo.strip() or "link", "url": u.strip()})
        if bloco_doc and not achados:
            for u in _URL_SOLTA.findall(linha):
                saida.append({"fonte": "descricao", "rotulo": "link sem rótulo", "url": u.strip()})
    return saida


def bibliotecas_permitidas(sites: tuple[str, ...]) -> tuple[str, ...]:
    """Prefixos aceitos para vínculo: só entradas no nível de BIBLIOTECA (https://host/sites/<site>/<biblioteca>)."""
    saida = []
    for s in sites:
        try:
            canon = normalizar(s)
        except ValueError:
            continue
        if len([x for x in urlsplit(canon).path.split("/") if x]) >= 3:
            saida.append(canon)
    return tuple(saida)


def biblioteca_de(canon: str, permitidas: tuple[str, ...]) -> tuple[str | None, str]:
    """(biblioteca, motivo). A pasta precisa estar ABAIXO da raiz de uma biblioteca permitida."""
    c = canon.casefold()
    for b in permitidas:
        if c == b.casefold():
            return None, "o link aponta a biblioteca inteira; informe a pasta do projeto"
        if c.startswith(b.casefold() + "/"):
            return b, ""
    return None, "site ou biblioteca fora dos autorizados (SHAREPOINT_SITES_PERMITIDOS)"


def _chave(canon: str) -> str:
    return canon.casefold()


def _publica(u: str) -> str:
    """Exibição sem parâmetros (evita mostrar tokens de compartilhamento)."""
    try:
        return normalizar(u)
    except ValueError:
        p = urlsplit(u)
        return f"{p.scheme}://{p.hostname or ''}{p.path[:200]}"


# ------------------------------------------------------------------ registro dos vínculos manuais
def _arquivo_manual() -> Path:
    p = Path(os.getenv("INTEGRACOES_DIR", str(BASE_DIR / "data" / "integracoes")))
    p.mkdir(parents=True, exist_ok=True)
    return p / "vinculos_manuais.json"


def manuais() -> dict:
    f = _arquivo_manual()
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
    except (OSError, ValueError):
        return {}


def _gravar_manuais(dados: dict) -> None:
    f = _arquivo_manual()
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, f)


# ------------------------------------------------------------------ resolução
def _links_normalizados(projeto: dict) -> tuple[list[dict], set[str]]:
    links, pastas = [], set()
    for lk in extrair_links(projeto):
        item = {"fonte": lk["fonte"], "fonte_texto": FONTES[lk["fonte"]], "rotulo": lk["rotulo"], "url": _publica(lk["url"])}
        try:
            item["canonica"] = normalizar(lk["url"])
            pastas.add(_chave(item["canonica"]))
        except ValueError as e:
            item["erro"] = str(e)
        links.append(item)
    return links, pastas


def _pastas_de_todos(cli, rg, fresco: bool) -> dict[str, set[str]]:
    """Pastas citadas por cada projeto aprovado (JIRA) e pelos vínculos manuais — base da detecção de ambiguidade."""
    agora = time.time()
    chave = f"todos:{rg.hash_ids}"
    with _trava:
        c = _cache.get(chave)
        if c and not fresco and agora - c[0] < CACHE_S:
            base = c[1]
        else:
            base = {}
            for pid in sorted(rg.efetivos, key=int):
                try:
                    p = cli.projeto(pid)
                except IntegracaoErro as e:
                    if e.codigo in ("nao_encontrado", "sem_permissao"):
                        continue
                    raise
                if escopo.motivos_projeto(p, rg):
                    continue
                base[pid] = _links_normalizados(p)[1]
            _cache[chave] = (agora, base)
    pastas = {k: set(v) for k, v in base.items()}
    for pid, m in manuais().items():
        if pid in rg.efetivos and m.get("canonica"):
            pastas.setdefault(pid, set()).add(_chave(m["canonica"]))
    return pastas


def limpar_cache() -> None:
    with _trava:
        _cache.clear()


def _validar_no_graph(canon: str, graph) -> tuple[dict | None, str, str]:
    """(pasta, situacao, detalhe). Resolve o item no Graph (somente GET) e exige pasta acessível."""
    from ..sharepoint.cliente import caminho_item
    try:
        it = graph.resolver(canon)
    except IntegracaoErro as e:
        if e.codigo == "sem_permissao":
            return None, "invalido", "a identidade institucional do aplicativo não tem permissão de leitura na pasta"
        if e.codigo == "nao_encontrado":
            return None, "invalido", "a pasta não existe (ou foi renomeada/movida)"
        if e.codigo == "bloqueado":
            return None, "fora_do_permitido", str(e)
        raise
    if "folder" not in it:
        return None, "invalido", "o link aponta para um arquivo, não para a pasta do projeto"
    drive = (it.get("parentReference") or {}).get("driveId", "")
    _, caminho = caminho_item(it)
    if not caminho and it.get("id"):
        _, caminho = caminho_item(graph.item(drive, it["id"]))
    return ({"drive_id": drive, "item_id": it.get("id"), "caminho": caminho, "nome": it.get("name"),
             "web_url": it.get("webUrl") or canon}, "vinculado", "")


def _avaliar(url: str, fonte: str, outros: dict[str, set[str]], grafo) -> dict:
    """Ambiguidade (pasta de outro projeto aprovado) → biblioteca permitida → pasta acessível no Graph."""
    conflitos = sorted(k for k, v in outros.items() if _chave(url) in v)
    if conflitos:
        return {"situacao": "ambiguo", "url": None, "fonte": fonte,
                "conflitos": [{"projeto_id": k, "projeto_chave": escopo._DADOS["projetos_aprovados"].get(k)} for k in conflitos],
                "detalhe": "A mesma pasta está no cadastro de outro(s) projeto(s) aprovado(s)."}
    try:
        g = grafo()
    except IntegracaoErro as e:
        if e.codigo in ("desabilitado", "configuracao"):     # link identificado no JIRA, mas sem como validá-lo agora
            return {"situacao": "nao_verificado", "url": url, "fonte": fonte,
                    "detalhe": f"Link identificado ({FONTES.get(fonte, fonte)}); a pasta não foi validada: {e}"}
        raise
    biblioteca, motivo = biblioteca_de(url, bibliotecas_permitidas(g.sites))
    if not biblioteca:
        return {"situacao": "fora_do_permitido", "url": url, "fonte": fonte, "detalhe": motivo}
    pasta, situacao, det = _validar_no_graph(url, g)
    if pasta:
        motivo_id = _identidade_biblioteca(pasta, biblioteca, g)
        if motivo_id:
            return {"situacao": "fora_do_permitido", "url": url, "fonte": fonte, "detalhe": motivo_id}
    return {"situacao": situacao, "url": url, "fonte": fonte, "pasta": pasta, "biblioteca": biblioteca, "detalhe": det}


def _identidade_biblioteca(pasta: dict, biblioteca: str, graph) -> str | None:
    """O prefixo da URL não basta: a pasta resolvida no Graph precisa estar NA MESMA biblioteca (driveId) que a biblioteca
    autorizada resolvida no Graph, e o endereço devolvido pelo Graph também precisa estar abaixo dela."""
    try:
        raiz = graph.resolver(biblioteca)
    except IntegracaoErro as e:
        if e.codigo in ("sem_permissao", "nao_encontrado", "bloqueado"):
            return f"não foi possível confirmar a biblioteca autorizada no Graph ({e})"
        raise
    drive_lib = (raiz.get("parentReference") or {}).get("driveId") or (raiz.get("driveId"))
    if not drive_lib or drive_lib != pasta.get("drive_id"):
        return "a pasta resolvida no Graph não pertence à biblioteca autorizada (identidade da biblioteca diferente)"
    try:
        web = normalizar(pasta.get("web_url") or "")
    except ValueError:
        return "o Graph devolveu um endereço de pasta inválido"
    if not web.casefold().startswith(biblioteca.casefold() + "/"):
        return "o endereço devolvido pelo Graph está fora da biblioteca autorizada"
    return None


def _graph():
    from ..sharepoint.cliente import ClienteGraph
    return ClienteGraph()


def resolver(projeto_id: str, *, cliente=None, graph=None, usuario: str = "", fresco: bool = False, auditar: bool = True) -> dict:
    """Situação do vínculo do projeto aprovado ``projeto_id``. Somente leitura (JIRA e Graph); nada é gravado no JIRA."""
    from .cliente import ClienteJira
    rg = escopo.regra()
    pid = escopo.projeto_autorizado(projeto_id, rg)
    if not fresco:
        with _trava:
            c = _cache.get(f"res:{pid}:{rg.hash_ids}")
        if c and time.time() - c[0] < CACHE_S:
            return json.loads(json.dumps(c[1]))
    cli = cliente or ClienteJira()
    g = None
    try:
        proj = cli.projeto(pid)
        escopo.exigir_projeto(proj, "Vínculo SharePoint", rg)
        links, _ = _links_normalizados(proj)
        outros = {k: v for k, v in _pastas_de_todos(cli, rg, fresco).items() if k != pid}
        manual = manuais().get(pid)
        res = {"projeto_id": pid, "projeto_chave": proj.get("key"), "projeto_nome": proj.get("name"),
               "links": links, "manual": None, "conflitos": [], "pasta": None, "url": None, "fonte": None,
               "biblioteca": None, "detalhe": "", "simulado": bool(getattr(cli, "simulado", False))}
        validas = sorted({lk["canonica"] for lk in links if lk.get("canonica")}, key=str.casefold)
        unicas = {_chave(u): u for u in validas}

        def grafo():
            nonlocal g
            if g is None:
                g = graph or _graph()
            return g

        if len(unicas) > 1:
            res["opcoes"] = list(unicas.values())
            av = {"situacao": "divergente", "url": None, "fonte": None,
                  "detalhe": "Corrija o campo URL ou o link da descrição no JIRA para que apontem a mesma pasta."}
        elif len(unicas) == 1:
            u = next(iter(unicas.values()))
            fonte = next(lk["fonte"] for lk in links if lk.get("canonica") and _chave(lk["canonica"]) == _chave(u))
            av = _avaliar(u, fonte, outros, grafo)
        elif links:
            av = {"situacao": "invalido", "url": None, "fonte": None,
                  "detalhe": "; ".join(sorted({lk["erro"] for lk in links if lk.get("erro")}))}
        else:
            av = {"situacao": "ausente", "url": None, "fonte": None, "detalhe": ""}
        # vínculo manual: só quando o JIRA não oferece vínculo válido e o projeto não está ambíguo no JIRA
        if manual:
            res["manual"] = {k: manual.get(k) for k in ("url", "usuario", "registrado_em", "situacao_jira_no_registro", "origem", "similaridade_pct")}
            if av["situacao"] in ("vinculado", "ambiguo"):
                res["manual"]["ignorado"] = ("substituído pelo vínculo do JIRA" if av["situacao"] == "vinculado"
                                             else "ignorado: o vínculo do JIRA está ambíguo para este projeto")
            else:
                res["situacao_jira"] = av["situacao"]
                av = _avaliar(manual["canonica"], "manual", outros, grafo)
        res.update(av)
        situacao = av["situacao"]
        res["situacao"] = situacao
        res["situacao_texto"] = SITUACOES[situacao]
        res["fonte_texto"] = FONTES.get(res["fonte"] or "", None)
        if res["fonte"] == "manual" and (manual or {}).get("origem") in ORIGENS_ESCOLHA:
            res["fonte_texto"] = ORIGENS_ESCOLHA[manual["origem"]]
        res["permite_descoberta"] = situacao == "vinculado" and bool(res["pasta"])
        res["permite_manual"] = situacao in ("ausente", "divergente", "fora_do_permitido", "invalido") or \
            (situacao == "vinculado" and res["fonte"] == "manual")
        res["orientacao"] = _orientacao(res)
        res["assinatura"] = assinatura(res)
        if auditar:
            auditoria.registrar("jira", "vinculo_resolucao", resultado=situacao, modo=configuracao.modo("jira"), usuario=usuario,
                                alvo=f"projeto {pid}", detalhes={"situacao": situacao, "fonte": res["fonte"],
                                                                 "pasta": (res["pasta"] or {}).get("caminho"),
                                                                 "conflitos": [c["projeto_id"] for c in res["conflitos"]],
                                                                 "links": len(links)})
        with _trava:
            _cache[f"res:{pid}:{rg.hash_ids}"] = (time.time(), json.loads(json.dumps(res)))
        return res
    finally:
        if cliente is None:
            cli.fechar()
        if g is not None and graph is None:
            g.fechar()


def assinatura(res: dict) -> str:
    """Identidade do vínculo usada na revalidação da confirmação (situação, fonte e pasta resolvida)."""
    p = res.get("pasta") or {}
    base = "|".join(str(x) for x in (res.get("projeto_id"), res.get("situacao"), res.get("fonte"), p.get("drive_id"),
                                     p.get("item_id"), (p.get("caminho") or "").casefold()))
    return hashlib.sha256(base.encode()).hexdigest()[:16]


def _orientacao(res: dict) -> str:
    s = res["situacao"]
    if s == "vinculado":
        return "" if res["fonte"] != "manual" else ("Vínculo informado manualmente: registre a pasta no campo URL do espaço "
                                                    "JIRA (padrão da equipe) para que ele passe a ser a fonte oficial.")
    if s == "nao_verificado":
        return ("A pasta só é validada (biblioteca autorizada, permissão e existência) com a integração SharePoint ativa e "
                "configurada pelo administrador. Até lá nenhum documento do SharePoint é descoberto.")
    if s == "ambiguo":
        return ("Corrija no JIRA o campo URL ou o link “Documentação” de um dos projetos para que cada projeto aponte a sua "
                "própria pasta. Enquanto isso, a descoberta e a importação de documentos do SharePoint ficam bloqueadas.")
    if s == "divergente":
        return "Ajuste no JIRA o campo URL e a descrição para a mesma pasta, ou informe manualmente a pasta correta."
    if s == "ausente":
        return ("Preencha no JIRA o campo URL do espaço com a pasta do projeto em “BI - Documentação Projetos/Demandas” "
                "(ou informe a pasta manualmente aqui; o JIRA não é alterado).")
    return "Corrija o link no JIRA ou informe manualmente a pasta do projeto (validada antes de ser aceita)."


# ------------------------------------------------------------------ vínculo manual
def registrar_manual(projeto_id: str, url: str, *, usuario: str, cliente=None, graph=None) -> dict:
    """Valida e registra uma URL informada pelo desenvolvedor. Nunca altera o JIRA."""
    if not (usuario or "").strip():
        raise IntegracaoErro("Identifique o usuário (cabeçalho X-Usuario) para registrar o vínculo.", "entrada")
    atual = resolver(projeto_id, cliente=cliente, graph=graph, usuario=usuario, fresco=True, auditar=False)
    pid = atual["projeto_id"]
    if atual["situacao"] == "ambiguo":
        raise IntegracaoErro("O vínculo deste projeto está ambíguo no JIRA: corrija o cadastro no JIRA antes de prosseguir.",
                             "bloqueado")
    if atual["situacao"] == "vinculado" and atual["fonte"] != "manual":
        raise IntegracaoErro("O projeto já tem vínculo válido no JIRA; o vínculo manual não é necessário.", "entrada", 409)
    try:
        canon = normalizar(url)
    except ValueError as e:
        raise IntegracaoErro(f"URL não aceita: {e}.", "entrada") from e
    g = graph or _graph()
    if hasattr(g, "canonica"):
        canon = g.canonica(canon)
    try:
        biblioteca, motivo = biblioteca_de(canon, bibliotecas_permitidas(g.sites))
        if not biblioteca:
            raise IntegracaoErro(f"URL não aceita: {motivo}.", "bloqueado")
        rg = escopo.regra()
        from .cliente import ClienteJira
        cli = cliente or ClienteJira()
        try:
            outros = {k: v for k, v in _pastas_de_todos(cli, rg, True).items() if k != pid}
        finally:
            if cliente is None:
                cli.fechar()
        conflitos = sorted(k for k, v in outros.items() if _chave(canon) in v)
        if conflitos:
            raise IntegracaoErro("Esta pasta já é o vínculo de outro projeto aprovado ("
                                 + ", ".join(escopo._DADOS["projetos_aprovados"].get(k, k) for k in conflitos)
                                 + "); um projeto não pode reutilizar a pasta de outro.", "bloqueado")
        pasta, situacao, det = _validar_no_graph(canon, g)
        if not pasta:
            raise IntegracaoErro(f"URL não aceita: {det}.", "bloqueado" if situacao == "fora_do_permitido" else "entrada")
    finally:
        if graph is None:
            g.fechar()
    dados = manuais()
    dados[pid] = {"url": canon, "canonica": canon, "pasta": pasta, "usuario": usuario,
                  "registrado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  "situacao_jira_no_registro": atual["situacao"], "origem": "manual"}
    _gravar_manuais(dados)
    limpar_cache()
    auditoria.registrar("sharepoint", "vinculo_manual", usuario=usuario, alvo=f"projeto {pid}",
                        modo=configuracao.modo("sharepoint"),
                        detalhes={"projeto_id": pid, "pasta": pasta.get("caminho"), "biblioteca": biblioteca,
                                  "situacao_jira": atual["situacao"], "jira_alterado": False})
    return resolver(pid, cliente=cliente, graph=graph, usuario=usuario, fresco=True)


def remover_manual(projeto_id: str, *, usuario: str) -> bool:
    pid = escopo.projeto_autorizado(projeto_id)
    dados = manuais()
    if pid not in dados:
        return False
    anterior = dados.pop(pid)
    _gravar_manuais(dados)
    limpar_cache()
    auditoria.registrar("sharepoint", "vinculo_manual_removido", usuario=usuario, alvo=f"projeto {pid}",
                        modo=configuracao.modo("sharepoint"), detalhes={"pasta": (anterior.get("pasta") or {}).get("caminho")})
    return True


# ------------------------------------------------------------------ revalidação na confirmação
def revalidar(projeto_id: str, assinatura_esperada: str, *, usuario: str = "", cliente=None, graph=None) -> str | None:
    """Relê o projeto no JIRA e o vínculo (sem cache). Devolve o motivo da recusa, ou ``None`` se nada mudou."""
    try:
        atual = resolver(projeto_id, cliente=cliente, graph=graph, usuario=usuario, fresco=True, auditar=False)
    except IntegracaoErro as e:
        if e.codigo in ("bloqueado", "sem_permissao", "nao_encontrado"):
            return f"projeto JIRA {projeto_id}: {e}"
        raise
    if atual["situacao"] != "vinculado":
        return f"vínculo SharePoint do projeto {atual['projeto_chave']} passou a “{atual['situacao_texto']}”"
    if atual["assinatura"] != assinatura_esperada:
        return f"o vínculo SharePoint do projeto {atual['projeto_chave']} mudou desde a descoberta (outra pasta ou outra fonte)"
    return None


# ------------------------------------------------------------------ vínculo por pasta ESCOLHIDA (sugestão por nome ou pesquisa manual)
def registrar_escolha(projeto_id: str, drive_id: str, item_id: str, *, usuario: str, origem: str = "sugestao",
                      similaridade_pct: int | None = None, cliente=None, graph=None) -> dict:
    """Registra como vínculo do projeto JIRA a pasta que a pessoa ESCOLHEU e confirmou — sugerida pelo nome do projeto ou
    achada na pesquisa manual. A pasta chega pelos identificadores estáveis (``driveId`` e ``itemId``), é relida e
    reconferida na origem e passa por TODAS as validações do vínculo manual (biblioteca autorizada, pasta abaixo da raiz,
    não usada por outro projeto aprovado, acessível). Nunca substitui vínculo existente e nunca grava no JIRA."""
    from ..sharepoint import navegacao
    if origem not in ORIGENS_ESCOLHA:
        raise IntegracaoErro("Origem da escolha inválida.", "entrada")
    if not (usuario or "").strip():
        raise IntegracaoErro("Usuário não identificado: o vínculo precisa de quem o confirmou.", "entrada")
    atual = resolver(projeto_id, cliente=cliente, graph=graph, usuario=usuario, fresco=True, auditar=False)
    pid = atual["projeto_id"]
    if atual["situacao"] == "ambiguo":
        raise IntegracaoErro("O vínculo deste projeto está ambíguo no JIRA: corrija o cadastro no JIRA antes de prosseguir.", "bloqueado")
    if atual["situacao"] == "vinculado":
        raise IntegracaoErro("O projeto já tem uma pasta vinculada (" + (atual.get("fonte_texto") or "vínculo existente")
                             + "). Vínculos existentes não são substituídos automaticamente.", "entrada", 409)
    if manuais().get(pid):
        raise IntegracaoErro("Já há um vínculo registrado na plataforma para este projeto. Ele precisa ser removido pelo Administrador "
                             "antes de registrar outro.", "entrada", 409)
    g = graph or _graph()
    try:
        escolhida = navegacao.validar_pasta(drive_id, item_id, cliente=g)       # relida na origem; fora do autorizado → bloqueado
        if escolhida["e_raiz_autorizada"]:
            raise IntegracaoErro("Escolha a pasta do projeto, não a biblioteca inteira.", "entrada")
        try:
            canon = normalizar(escolhida["web_url"])
        except ValueError as e:
            raise IntegracaoErro(f"A origem devolveu um endereço de pasta não aceito: {e}.", "bloqueado") from e
        res = registrar_manual(pid, canon, usuario=usuario, cliente=cliente, graph=g)
    finally:
        if graph is None:
            g.fechar()
    gravada = (res.get("pasta") or {})
    if gravada.get("drive_id") != escolhida["drive_id"] or gravada.get("item_id") != escolhida["item_id"]:
        raise IntegracaoErro("A pasta registrada não é a pasta escolhida; nada mais foi alterado. Avise o Administrador.", "bloqueado")
    dados = manuais()
    dados[pid].update({"origem": origem, "similaridade_pct": similaridade_pct if origem == "sugestao" else None,
                       "identificador": f"{escolhida['drive_id']}:{escolhida['item_id']}"})
    _gravar_manuais(dados)
    limpar_cache()
    auditoria.registrar("sharepoint", "vinculo_por_escolha", usuario=usuario, alvo=f"projeto {pid}", modo=configuracao.modo("sharepoint"),
                        detalhes={"projeto_id": pid, "origem": origem, "similaridade_pct": similaridade_pct, "pasta": escolhida.get("caminho"),
                                  "identificador": f"{escolhida['drive_id']}:{escolhida['item_id']}", "jira_alterado": False})
    return resolver(pid, cliente=cliente, graph=graph, usuario=usuario, fresco=True)
