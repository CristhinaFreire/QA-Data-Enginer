"""Pastas sugeridas no SharePoint pelo NOME do projeto (MVP 1.1, 30/11/2026). Só sugere: nenhum vínculo é criado aqui.

Reaproveita o que já existe: as entradas autorizadas (``navegacao._raizes``), o índice em memória só de pastas
(``indice_pastas``) e, para o número, ``similaridade`` (determinística, sem IA). Não baixa documento, não usa a busca do
Graph e não percorre a biblioteca a cada pedido. A pasta escolhida é sempre relida e reconferida na origem, pelos
identificadores estáveis, antes de qualquer vínculo (``navegacao.validar_pasta``).
"""
from __future__ import annotations

from .. import auditoria, configuracao
from . import indice_pastas, similaridade
from .cliente import ClienteGraph
from .navegacao import _raizes

CRITERIOS = {
    "minimo_pct": round(similaridade.MINIMO * 100), "alta_pct": round(similaridade.ALTA * 100), "melhor_pct": round(similaridade.MELHOR * 100),
    "folga_pct": round(similaridade.FOLGA * 100), "maximo_de_sugestoes": similaridade.MAX_SUGESTOES,
    "o_que_e_o_percentual": "Similaridade textual entre o nome do projeto e o nome da pasta. Não é a probabilidade de a pasta pertencer ao projeto.",
    "confirmacao": "Nenhuma pasta é vinculada sem a confirmação de uma pessoa, mesmo com correspondência exata.",
}


def _publica(x: dict) -> dict:
    return {"drive_id": x["drive_id"], "item_id": x["item_id"], "nome": x["nome"], "biblioteca": x["biblioteca"], "pais": x["pais"],
            "caminho": " / ".join([x["biblioteca"], *x["pais"]]), "trilha": x["trilha"], "nivel": x["nivel"], "web_url": x.get("web_url"),
            "itens": x.get("itens"), "similaridade": x["similaridade"], "similaridade_pct": x["similaridade_pct"], "exata": x["exata"],
            "alta": x["alta"], "melhor": x["melhor"], "nome_comparado": x["nome_comparado"], "contexto": x["contexto"]}


def sugerir(nomes: list[str], *, entidade: str = "", usuario: str = "", cliente: ClienteGraph | None = None, atualizar: bool = False) -> dict:
    """Até cinco pastas das bibliotecas autorizadas com nome parecido com um dos ``nomes`` do projeto."""
    cli = cliente or ClienteGraph()
    try:
        raizes, falhas = _raizes(cli)
        indice, do_cache = indice_pastas.obter(cli, raizes, atualizar=atualizar)
        r = similaridade.ordenar(nomes, indice["pastas"], entidade)
        sugestoes = [_publica(x) for x in r["sugestoes"]]
        nomes_iguais = {}
        for s in sugestoes:
            nomes_iguais.setdefault(similaridade._sem_acento(s["nome"]).lower(), []).append(s)
        for grupo in nomes_iguais.values():
            for s in grupo:
                s["nome_repetido"] = len(grupo) > 1
        mais_fundo = sum(1 for p in indice["pastas"] if p["nivel"] == indice["niveis"] and p.get("itens"))
        limitacoes = []
        if indice["parcial"]:
            limitacoes.append("A lista de pastas ficou incompleta: o limite de chamadas ou de pastas foi atingido. Pode haver pastas que não foram comparadas.")
        sem_boa = not sugestoes or not (sugestoes[0]["exata"] or sugestoes[0]["alta"])
        if mais_fundo and sem_boa:               # só é limitação quando pode explicar a falta de uma boa correspondência
            limitacoes.append(f"A pesquisa compara as pastas até o {indice['niveis']}º nível da biblioteca. Há {mais_fundo} pasta(s) desse nível com conteúdo "
                              "abaixo, que não foi comparado: se a pasta do projeto estiver mais fundo, use a pesquisa manual, a navegação ou o endereço.")
        for f in indice["falhas"]:
            limitacoes.append(f"{f['entrada']}: {f['mensagem']}.")
        auditoria.registrar("sharepoint", "pastas_sugeridas", usuario=usuario, modo=configuracao.modo("sharepoint"), alvo=f"{len(raizes)} biblioteca(s)",
                            detalhes={"nomes": len(nomes), "comparadas": len(indice["pastas"]), "sugeridas": len(sugestoes), "melhor": r["melhor"] is not None,
                                      "indice_do_cache": do_cache, "chamadas": 0 if do_cache else indice["chamadas"], "baixado": False})
        return {"sugestoes": sugestoes, "melhor": r["melhor"], "proximas": r["proximas"], "motivo": r["motivo"],
                "nomes_comparados": [n for n in dict.fromkeys(nomes) if n], "pastas_comparadas": len(indice["pastas"]),
                "pesquisa_incompleta": bool(limitacoes), "limitacoes": limitacoes,
                "alcance": f"{len(indice['pastas'])} pasta(s) comparada(s), até o {indice['niveis']}º nível da biblioteca autorizada", "falhas": falhas, "simulado": cli.simulado, "copia_local": getattr(cli, "copia_local", False), "criterios": CRITERIOS,
                "indice": {"niveis": indice["niveis"], "do_cache": do_cache, "montado_em": indice["montado_em"], "parcial": indice["parcial"]}}
    finally:
        if cliente is None:
            cli.fechar()
