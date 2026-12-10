"""Contexto para IA e pastas do projeto (skill ``po-estrutura-projetos-dados`` seção 6; ``po-registro-contexto-projetos``).

Somente LEITURA, sob demanda e DENTRO da pasta vinculada ao projeto JIRA (nunca busca, nunca sobe acima da pasta):
pasta do projeto → "NN Gestão do Projeto" → "Contexto para IA" → os 8 arquivos de referência. Nada é criado, alterado ou
importado: o texto lido fica só em memória para exibição e para o resumo; a importação de artefatos continua separada.
"""
from __future__ import annotations

import re
import unicodedata

from ..contratos import IntegracaoErro
from ..jira import estrutura
from .cliente import ClienteGraph, dentro_da_pasta

ARQUIVOS = (
    ("00_LEIA-ME.md", "leia_me", "Índice e onde está cada informação oficial"),
    ("01_Contexto.md", "contexto", "Contexto e escopo"),
    ("02_Decisoes.md", "decisoes", "Decisões"),
    ("03_Pendencias.md", "pendencias", "Pendências"),
    ("04_Riscos.md", "riscos", "Riscos"),
    ("05_Fontes_e_Qualidade.md", "fontes", "Fontes e qualidade"),
    ("06_Linha_do_Tempo.md", "linha_do_tempo", "Linha do tempo"),
    ("99_Resumo_Executivo.md", "resumo_executivo", "Resumo executivo"),
)
POR_NOME = {a[0].casefold(): a for a in ARQUIVOS}
MAX_BYTES = 256 * 1024
_ATUALIZADO = re.compile(r"atualizado em\s*:?\s*(\d{2}/\d{2}/\d{4})", re.I)
_IDS = {"decisoes": re.compile(r"\bDEC-\d{3,}\b"), "pendencias": re.compile(r"\bPEN-\d{3,}\b"), "riscos": re.compile(r"\bR-\d{3,}\b")}
SITUACOES = {"pendencias": ("Aberto", "Em andamento", "Concluído", "Cancelado"), "riscos": ("Ativo", "Mitigado", "Encerrado")}


def _norm(s: str) -> str:
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().casefold().strip()


def _pastas(cli: ClienteGraph, drive: str, item_id: str) -> list[dict]:
    return [f for f in cli.filhos(drive, item_id, 300) if "folder" in f]


def estrutura_pastas(pasta: dict, cli: ClienteGraph) -> list[dict]:
    """Pastas de primeiro nível da pasta vinculada, com a etapa correspondente (nome e numeração reais preservados)."""
    saida = []
    for f in sorted(_pastas(cli, pasta["drive_id"], pasta["item_id"]), key=lambda x: x.get("name", "")):
        saida.append({**estrutura.pasta_etapa(f["name"]), "itens": (f.get("folder") or {}).get("childCount"),
                      "web_url": f.get("webUrl")})
    return saida


def localizar(pasta: dict, cli: ClienteGraph) -> dict:
    """Situação do Contexto para IA dentro da pasta vinculada: quais dos 8 arquivos existem (sem ler conteúdo)."""
    gestao = next((f for f in _pastas(cli, pasta["drive_id"], pasta["item_id"]) if estrutura.classificar_nome(f["name"]) == "gestao"),
                  None)
    base = {"pasta_gestao": gestao.get("name") if gestao else None, "pasta_contexto": None, "arquivos": [], "extras": []}
    if not gestao:
        return {**base, "situacao": "ausente", "motivo": "A pasta “NN Gestão do Projeto” não foi encontrada na pasta do projeto."}
    ctx = next((f for f in _pastas(cli, pasta["drive_id"], gestao["id"]) if _norm(f["name"]) == "contexto para ia"), None)
    if not ctx:
        return {**base, "situacao": "ausente", "motivo": f"A pasta “{gestao['name']}/Contexto para IA” não existe."}
    arquivos = [f for f in cli.filhos(pasta["drive_id"], ctx["id"], 300) if "file" in f]
    por_nome = {f["name"].casefold(): f for f in arquivos}
    lista = []
    for nome, chave, titulo in ARQUIVOS:
        f = por_nome.get(nome.casefold())
        lista.append({"arquivo": nome, "secao": chave, "titulo": titulo, "presente": bool(f),
                      "tamanho": f.get("size") if f else None, "modificado_em": f.get("lastModifiedDateTime") if f else None,
                      "web_url": f.get("webUrl") if f else None,
                      "caminho": f"{gestao['name']}/{ctx['name']}/{nome}"})
    presentes = sum(1 for x in lista if x["presente"])
    return {**base, "pasta_contexto": f"{gestao['name']}/{ctx['name']}", "arquivos": lista,
            "extras": sorted(f["name"] for f in arquivos if f["name"].casefold() not in POR_NOME),
            "situacao": "completo" if presentes == len(ARQUIVOS) else ("incompleto" if presentes else "vazio"),
            "ausentes": [x["arquivo"] for x in lista if not x["presente"]],
            "_ids": {x["arquivo"]: por_nome[x["arquivo"].casefold()]["id"] for x in lista if x["presente"]}}


def ler(pasta: dict, arquivo: str, cli: ClienteGraph) -> dict:
    """Lê UM dos 8 arquivos (relocalizado agora, conferido dentro da pasta vinculada). Só memória; nada é gravado."""
    if arquivo.casefold() not in POR_NOME:
        raise IntegracaoErro("Arquivo fora do Contexto para IA (use um dos 8 nomes de referência).", "entrada")
    loc = localizar(pasta, cli)
    item_id = (loc.get("_ids") or {}).get(POR_NOME[arquivo.casefold()][0])
    if not item_id:
        raise IntegracaoErro(f"“{arquivo}” não existe no Contexto para IA deste projeto.", "nao_encontrado")
    item = cli.item(pasta["drive_id"], item_id)
    if not dentro_da_pasta(item, pasta):
        raise IntegracaoErro("O arquivo não está dentro da pasta vinculada ao projeto.", "bloqueado")
    if (item.get("size") or 0) > MAX_BYTES:
        raise IntegracaoErro(f"“{arquivo}” excede {MAX_BYTES // 1024} KB para leitura sob demanda.", "acima_do_limite")
    texto = cli.baixar(pasta["drive_id"], item_id, MAX_BYTES).decode("utf-8", errors="replace")
    return {"arquivo": POR_NOME[arquivo.casefold()][0], "secao": POR_NOME[arquivo.casefold()][1], "texto": texto,
            "web_url": item.get("webUrl"), "caminho": f"{loc['pasta_contexto']}/{POR_NOME[arquivo.casefold()][0]}",
            "versao": item.get("eTag"), **analisar(POR_NOME[arquivo.casefold()][1], texto), "persistido": False}


def analisar(secao: str, texto: str) -> dict:
    """Leitura estrutural mínima (sem interpretar): data de atualização, identificadores e situações citadas."""
    m = _ATUALIZADO.search(texto or "")
    d = {"atualizado_em": m.group(1) if m else None}
    if secao in _IDS:
        d["identificadores"] = sorted(set(_IDS[secao].findall(texto or "")))
        itens, bloco = [], None
        for linha in (texto or "").splitlines():
            ids = _IDS[secao].findall(linha)
            if ids and linha.lstrip().startswith("#"):          # formato em blocos: "## PEN-001 — ..." + campos abaixo
                bloco = {"id": ids[0], "linha": re.sub(r"[#|*]+", " ", linha).strip()[:300], "_texto": linha}
                itens.append(bloco)
            elif ids:                                          # formato em tabela ou lista: uma linha por item
                bloco = None
                itens.append({"id": ids[0], "linha": re.sub(r"[#|*]+", " ", linha).strip()[:300], "_texto": linha})
            elif bloco is not None:
                if linha.lstrip().startswith("#"):
                    bloco = None
                else:
                    bloco["_texto"] += "\n" + linha
        for it in itens:
            bruto = it.pop("_texto")
            it["situacao"] = next((s for s in SITUACOES.get(secao, ()) if re.search(rf"\b{s}\b", bruto)), None)
        d["itens"] = itens
        if secao in SITUACOES:
            d["por_situacao"] = {s: sum(1 for i in itens if i["situacao"] == s) for s in SITUACOES[secao]}
    return d
