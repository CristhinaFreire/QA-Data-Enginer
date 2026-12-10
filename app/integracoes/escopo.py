"""Escopo funcional das integrações — decisão do usuário em 17/11/2026.

O Oracle (consulta a metadados de DBGER, DBPROD, DBGED) está TEMPORARIAMENTE fora do escopo funcional:
a plataforma será usada em ambiente corporativo e não deve depender de credenciais pessoais. Só será
reconsiderado quando houver mecanismo institucional de autenticação e autorização (conta de serviço).

Efeito (independente de ``.env``):
  * ``configuracao.oracle()`` sempre devolve modo ``desabilitado`` (ORACLE_* no ambiente é ignorado);
  * a central de integrações não lista o Oracle; teste de conexão e endpoints antigos respondem 503 controlado;
  * a análise enriquecida recusa ``oracle=true`` antes de executar qualquer coisa;
  * nenhum transporte real (oracledb/MCP) pode ser criado; o pacote ``app.integracoes.oracle`` não é importado
    na inicialização nem no fluxo normal.
O código Oracle fica preservado e isolado em ``app/integracoes/oracle/`` (com testes da lógica em modo simulado).
Reativar exige mudar ``ORACLE_NO_ESCOPO`` aqui (alteração de código revisada), não apenas o ``.env``.
Evidências Oracle já gravadas em análises antigas continuam legíveis (somente leitura).
"""
from __future__ import annotations

from .contratos import IntegracaoErro

ORACLE_NO_ESCOPO = False
MODULOS_DISPONIVEIS = ("jira", "sharepoint", "ia")
MOTIVO_ORACLE = ("Integração Oracle temporariamente indisponível: fora do escopo funcional da plataforma até existir "
                 "mecanismo institucional de autenticação e autorização. Nenhuma consulta Oracle é realizada.")


def oracle_disponivel() -> bool:
    return ORACLE_NO_ESCOPO


def exigir_oracle() -> None:
    if not ORACLE_NO_ESCOPO:
        raise IntegracaoErro(MOTIVO_ORACLE, "fora_do_escopo")
