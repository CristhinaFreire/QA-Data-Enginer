"""Hash canônico de regras e do histórico (somente cálculo; nada é gravado).

Dois hashes, com finalidades diferentes:

* ``hash_conteudo`` — identifica O TEXTO da regra (código + campos de conteúdo). Duas versões com o mesmo
  conteúdo têm o mesmo hash, quaisquer que sejam status, ativação, autor ou data. É o que uma aprovação futura
  referenciará ("foi este texto que se aprovou").
* ``hash_evento`` — identifica UM REGISTRO do histórico (``regras_versoes``) por inteiro. Guardado à parte,
  permite detectar alteração posterior do registro original.

A forma canônica é JSON com chaves ordenadas, sem espaços e em UTF-8. Mudar esta definição muda todos os
hashes: por isso ela tem nome (``ALGORITMO``) e teste próprio.
"""
from __future__ import annotations

import hashlib
import json

ALGORITMO = "sha256-json-canonico-v1"

# Código + os campos que rules.service trata como conteúdo (um teste confere a equivalência).
CAMPOS_HASH = ("codigo", "titulo", "descricao", "categoria", "severidade", "justificativa", "evidencias",
               "exemplo_conforme", "exemplo_nao_conforme", "verificacao")
CAMPOS_EVENTO = ("regra_id", "versao", "evento", "snapshot", "alterado_por", "motivo", "criado_em")


def canonico(obj) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def _sha(obj) -> str:
    return hashlib.sha256(canonico(obj).encode("utf-8")).hexdigest()


def tem_conteudo(dados: dict | None) -> bool:
    """Verdadeiro quando o dicionário traz o conteúdo completo de uma regra (e não só um vínculo ou revisão)."""
    return isinstance(dados, dict) and all(k in dados for k in ("codigo", "titulo", "verificacao"))


def hash_conteudo(dados: dict) -> str:
    """Hash do conteúdo de uma regra. Campos ausentes entram como texto vazio (igual ao padrão do cadastro)."""
    if not tem_conteudo(dados):
        raise ValueError("Conteúdo de regra incompleto: faltam código, título ou verificação.")
    return _sha({k: ("" if dados.get(k) is None else dados.get(k)) for k in CAMPOS_HASH})


def hash_evento(evento: dict) -> str:
    """Hash de um registro de ``regras_versoes``. ``snapshot`` deve ser o objeto já lido do JSON."""
    faltam = [k for k in CAMPOS_EVENTO if k not in evento]
    if faltam:
        raise ValueError("Evento incompleto: " + ", ".join(faltam))
    return _sha({k: evento[k] for k in CAMPOS_EVENTO})


def hash_conjunto(itens: list) -> str:
    """Hash de uma lista já ordenada de itens (plano de carga, futuro catálogo publicado)."""
    return _sha(itens)
