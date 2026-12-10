"""Índice de PASTAS das bibliotecas autorizadas, para a pesquisa pelo nome em qualquer nível (MVP 1.1, 30/11/2026).

Por que um índice e não uma varredura por pesquisa: na biblioteca corporativa as pastas de projeto ficam abaixo de
entidade e área (3º nível). Percorrer a biblioteca a cada pesquisa custaria dezenas de chamadas ao Graph por tecla.
Aqui a biblioteca é lida UMA vez, só em pastas e só até ``SHAREPOINT_PESQUISA_NIVEIS`` (padrão 3), e o resultado fica
em memória por ``SHAREPOINT_PESQUISA_CACHE_S`` (padrão 900 s). As pesquisas seguintes não fazem nenhuma chamada.

Custo da montagem: 1 chamada pela raiz + 1 por pasta dos níveis 1 a N-1 que tenha filhos (para N=3: raiz, entidades e
áreas). Limites duros: ``MAX_CHAMADAS`` e ``MAX_PASTAS``; ao atingi-los o índice fica marcado como parcial.

Controles: parte somente das entradas autorizadas (``navegacao._raizes``); só usa ``children`` (GET); ignora qualquer
item de outra biblioteca (``driveId``); guarda apenas metadados de PASTAS (nome, ids, caminho) — nunca arquivos nem
conteúdo; nada é gravado em disco. O índice serve para ENCONTRAR: toda seleção é relida e reconferida na origem pelos
identificadores estáveis (``navegacao.validar_pasta``) antes de qualquer vínculo ou listagem.

Alternativas avaliadas para a integração real (não usadas aqui): a busca do Graph por biblioteca
(``/drives/{id}/root/search``) faz 1 chamada por pesquisa, mas devolve arquivos junto, casa por palavra inteira do índice
de busca e demora a enxergar pastas novas; e ``/drives/{id}/root/delta``, que manteria o índice por diferenças, exige
guardar o marcador entre execuções. Ambas dependem de validação com a fonte real.
"""
from __future__ import annotations

import os
import threading
import time

from ..contratos import IntegracaoErro, normalizar_nome
from . import simulado as sim

MAX_CHAMADAS = 500
MAX_PASTAS = 5000
MAX_FILHOS = 2000
INTERVALO_MINIMO_S = 30          # "atualizar" não remonta um índice montado há menos que isso
_indices: dict[tuple, dict] = {}
_trava = threading.Lock()


def _int(nome: str, padrao: int, minimo: int, maximo: int) -> int:
    try:
        return max(minimo, min(int(os.getenv(nome, str(padrao))), maximo))
    except ValueError:
        return padrao


def niveis() -> int:
    return _int("SHAREPOINT_PESQUISA_NIVEIS", 3, 1, 6)


def validade_s() -> int:
    return _int("SHAREPOINT_PESQUISA_CACHE_S", 900, 0, 86400)


def limpar() -> None:
    with _trava:
        _indices.clear()


def _chave(cli) -> tuple:
    extra = (sim.revisao(), sim.cenario()) if cli.simulado else ()
    return (cli.simulado, tuple(cli.sites), niveis(), *extra)


def _montar(cli, raizes: list[dict]) -> dict:
    n_max = niveis()
    pastas, falhas, chamadas, parcial = [], [], 0, False
    for r in raizes:
        base = {"drive_id": r["drive_id"], "item_id": r["item_id"], "nome": r["nome"]}
        fila = [(r["item_id"], [], [base])]          # (pasta a listar, nomes dos pais, trilha de ids)
        while fila:
            item_id, pais, trilha = fila.pop(0)
            if chamadas >= MAX_CHAMADAS or len(pastas) >= MAX_PASTAS:
                parcial = True
                break
            chamadas += 1
            try:
                filhos = cli.filhos(r["drive_id"], item_id, MAX_FILHOS + 1)
            except IntegracaoErro as e:
                if e.codigo not in ("sem_permissao", "nao_encontrado"):
                    raise
                falhas.append({"entrada": "/".join(pais) or r["nome"], "codigo": e.codigo,
                               "mensagem": "pasta não listada (sem permissão ou removida)"})
                continue
            parcial = parcial or len(filhos) > MAX_FILHOS
            for f in filhos[:MAX_FILHOS]:
                if "folder" not in f or not f.get("id"):
                    continue
                if ((f.get("parentReference") or {}).get("driveId") or r["drive_id"]) != r["drive_id"]:
                    continue                                    # defesa: nada de outra biblioteca entra no índice
                nome = str(f.get("name") or "")
                itens = (f.get("folder") or {}).get("childCount")
                pastas.append({"drive_id": r["drive_id"], "item_id": f["id"], "nome": nome, "pais": list(pais),
                               "trilha": list(trilha), "biblioteca": r["nome"], "nivel": len(pais) + 1,
                               "web_url": f.get("webUrl"), "modificado_em": f.get("lastModifiedDateTime"), "itens": itens,
                               "_nome": normalizar_nome(nome), "_caminho": normalizar_nome(" ".join([*pais, nome]))})
                if len(pais) + 1 < n_max and itens != 0:
                    fila.append((f["id"], [*pais, nome], [*trilha, {"drive_id": r["drive_id"], "item_id": f["id"], "nome": nome}]))
    return {"montado_em": time.time(), "pastas": pastas, "falhas": falhas, "chamadas": chamadas, "parcial": parcial, "niveis": n_max}


def obter(cli, raizes: list[dict], *, atualizar: bool = False) -> tuple[dict, bool]:
    """(índice, veio_do_cache). Monta quando não existe, quando venceu ou quando ``atualizar`` (respeitado o intervalo mínimo)."""
    chave, agora = _chave(cli), time.time()
    with _trava:
        atual = _indices.get(chave)
        idade = agora - atual["montado_em"] if atual else None
        if atual and idade < validade_s() and not (atualizar and idade >= INTERVALO_MINIMO_S):
            return atual, True
        novo = _montar(cli, raizes)
        if validade_s() > 0:
            _indices[chave] = novo
        return novo, False


def pesquisar(indice: dict, palavras: list[str]) -> list[dict]:
    """Sem palavras: as pastas do 1º nível. Com palavras: pastas de qualquer nível cujo NOME contém todas (grupo 0) ou
    cujo caminho completo contém todas, com ao menos uma no nome (grupo 1). Sem acento, sem diferenciar maiúsculas."""
    achadas = []
    for p in indice["pastas"]:
        if not palavras:
            if p["nivel"] == 1:
                achadas.append((0, p))
        elif all(w in p["_nome"] for w in palavras):
            achadas.append((0, p))
        elif all(w in p["_caminho"] for w in palavras) and any(w in p["_nome"] for w in palavras):
            achadas.append((1, p))
    achadas.sort(key=lambda x: (x[0], x[1]["_nome"], x[1]["_caminho"]))
    return [p for _, p in achadas]
