"""Regras aprovadas que vão à análise contextual (métodos "Contextual com IA" e "Híbrida") — só leitura.

Fica fora de ``app/integracoes`` e de ``app/governanca`` de propósito: as integrações não conhecem a governança, e a
governança não conhece a IA. As rotas leem aqui a seleção (a mesma fonte que o QA usa: versão aprovada e verificada,
``governanca.elegibilidade``) e a entregam pronta a ``integracoes.ia.contextual``.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from .governanca import elegibilidade
from .integracoes.ia.contextual import ROTULO_METODO, destinos
from .rules.engine import PARAMETRO_HIBRIDO, metodo_verificacao


def disponiveis(db: Session) -> list[dict]:
    """Regras aprovadas e verificadas dos métodos contextual e híbrido, com o conteúdo da versão aprovada."""
    out = []
    for r in elegibilidade.regras_em_conformidade(db):
        metodo = metodo_verificacao(r.verificacao)
        if metodo == "deterministica":
            continue
        v = r.verificacao
        out.append({"id": r.id, "codigo": r.codigo, "titulo": r.titulo, "versao": r.versao, "metodo": metodo,
                    "metodo_rotulo": ROTULO_METODO[metodo], "hash_conteudo": (r.evidencia or {}).get("hash_conteudo"),
                    "orientacao": str(v.get("orientacao") if metodo == "contextual" else v.get(PARAMETRO_HIBRIDO) or "").strip(),
                    "destinos": destinos(v)})
    return out
