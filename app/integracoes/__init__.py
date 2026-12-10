"""Camada de integrações da 0.7.0: JIRA, SharePoint, IA e Oracle (somente leitura).

Cada módulo é independente: tem configuração própria (variáveis de ambiente), estado, teste de conexão,
limites, auditoria e modo simulado. A falha de um não afeta os demais.

Esta camada NÃO altera ``app/integrations`` (0.5.0): reutiliza ``validar_somente_leitura`` e os
provedores de IA de lá. Os sete agentes, o motor de QA e o catálogo de regras não são modificados.
"""
