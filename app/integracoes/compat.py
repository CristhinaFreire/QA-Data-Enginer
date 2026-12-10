"""Compatibilidade do esquema do banco com as funções que leem tabelas da migração 0060.

A análise enriquecida e a interpretação por IA leem ``artefato_origens`` (criada pela 0060) só para rastrear a
ORIGEM dos artefatos (JIRA, SharePoint, pacote local). Antes de acessar essa tabela, ``situacao_origens`` confere:

* **esquema >= 60 e tabela presente** → leitura normal;
* **esquema < 60 e tabela ausente** (banco nunca migrado) → comportamento alternativo SEGURO: sem tabela de origem,
  a importação assistida é indisponível (``importacao.servico.disponivel``) e a reversão da 0060 é recusada quando
  há origem registrada; portanto, neste banco, TODO artefato veio por envio direto (Upload). Nada é omitido: a
  análise registra a limitação ``origem_rastreavel = False`` e o relatório a mostra;
* **qualquer outra combinação** (esquema declara 60 sem a tabela, ou tabela sem versão registrada) → banco
  inconsistente: ``IntegracaoErro`` código ``esquema`` (HTTP 503) pedindo verificação/atualização, ANTES de qualquer
  etapa da análise — nenhum resultado parcial é gravado.
"""
from __future__ import annotations

from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from .contratos import IntegracaoErro

ESQUEMA_ORIGENS = 60
TABELA_ORIGENS = "artefato_origens"
LIMITACAO_ESQUEMA_0 = ("Banco no esquema {v} (migração 0060 não aplicada): não há registro de origem dos artefatos. "
                       "Neste banco a importação assistida é indisponível, portanto todos os artefatos vieram por envio "
                       "direto (Upload); a rastreabilidade JIRA/SharePoint/pacote local não se aplica.")
ACAO = "Execute 'python tools/migrar_banco.py' (com o servidor parado) para verificar e atualizar o banco."


def versao_esquema(db: Session) -> int:
    if db.get_bind().dialect.name != "sqlite":
        return 0
    return int(db.execute(text("PRAGMA user_version")).scalar() or 0)


def situacao_origens(db: Session, consequencia: str = "A análise não foi executada.") -> dict:
    """Situação da tabela de origens. Levanta ``IntegracaoErro('esquema')`` se o banco estiver inconsistente.

    ``consequencia`` descreve, na mensagem de diagnóstico, o que deixou de ser feito (análise, listagem…)."""
    v = versao_esquema(db)
    tabela = inspect(db.get_bind()).has_table(TABELA_ORIGENS)
    if v >= ESQUEMA_ORIGENS and tabela:
        return {"esquema": v, "origem_rastreavel": True, "limitacao": None}
    if v < ESQUEMA_ORIGENS and not tabela:
        return {"esquema": v, "origem_rastreavel": False, "limitacao": LIMITACAO_ESQUEMA_0.format(v=v)}
    if v >= ESQUEMA_ORIGENS:
        motivo = f"O banco declara o esquema {v}, mas a tabela {TABELA_ORIGENS} (migração 0060) não existe."
    else:
        motivo = f"A tabela {TABELA_ORIGENS} existe, mas o banco não registra a migração 0060 (esquema {v})."
    raise IntegracaoErro(f"Banco de dados inconsistente: {motivo} {consequencia} {ACAO}", "esquema")
