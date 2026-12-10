"""Qualidade e Conformidade Técnica (MVP 1.1, doc 51 e decisões de 30/11/2026).

Camada que roda DEPOIS dos sete agentes e lê o que eles produziram. Não é um agente, não altera achados, nota nem a
documentação em Word. Produz, para cada análise em modo Conformidade, uma avaliação imutável com:

  * unidades de avaliação (regra aprovada e habilitada × versão × artefato × objeto) em seis estados — ``motor``;
  * verificações complementares acionadas por gatilhos, com veredito confirmada | refutada | inconclusiva — ``complementares``;
  * ICT e ICV — ``indicadores``;
  * classificação consultiva pela política vigente — ``gate`` e ``politica``;
  * Parecer (PDF) e Matriz (Excel) a partir do MESMO snapshot — ``parecer_pdf`` e ``matriz_xlsx``.

Nada aqui consulta rede, banco corporativo ou IA. O Quality Gate é consultivo: não autoriza implantação e não altera
situação no origem externa.
"""
from __future__ import annotations

MOTOR_VERSAO = "1.0.0"
ESQUEMA_MINIMO = 63
ESTADOS = ("conforme", "nao_conforme", "nao_aplicavel", "nao_avaliado", "parcialmente_avaliado", "erro_execucao")
ROTULO_ESTADO = {"conforme": "Conforme", "nao_conforme": "Não conforme", "nao_aplicavel": "Não aplicável",
                 "nao_avaliado": "Não avaliado", "parcialmente_avaliado": "Parcialmente avaliado", "erro_execucao": "Erro de execução"}
ROTULO_RESULTADO = {"apto": "Apto", "apto_com_ressalvas": "Apto com ressalvas", "nao_apto": "Não apto", "inconclusivo": "Inconclusivo",
                    "sem_gate": "Sem classificação (não há política aprovada)", "falha": "Falha na avaliação de qualidade"}
ROTULO_SEVERIDADE = {"critica": "Crítica", "alta": "Alta", "media": "Média", "baixa": "Baixa", "info": "Informativa"}
ROTULO_VEREDITO = {"confirmada": "Confirmada", "refutada": "Refutada", "inconclusiva": "Inconclusiva"}
AVISO_CONSULTIVO = ("O Quality Gate é consultivo: subsidia a decisão de avanço de etapa. Não constitui autorização de implantação "
                    "e não altera a situação de demandas no origem externa.")
INDISPONIVEL = ("Qualidade e Conformidade indisponível: o banco está no esquema {v} (migração 0063 não aplicada). "
                "Execute 'python tools/migrar_banco.py --aplicar' com o servidor parado.")


def versao_esquema(db) -> int:
    from sqlalchemy import text
    try:
        return int(db.execute(text("PRAGMA user_version")).scalar() or 0)
    except Exception:
        return 0


def disponivel(db) -> bool:
    return versao_esquema(db) >= ESQUEMA_MINIMO


def motivo_indisponivel(db) -> str:
    return "" if disponivel(db) else INDISPONIVEL.format(v=versao_esquema(db))
