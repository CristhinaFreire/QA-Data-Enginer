"""Governança de Regras — entrega E1 (rastreabilidade), parte que NÃO depende de migração.

Situação em 23/11/2026: a migração da E1 está SUSPENSA por decisão da responsável, até definir a ordem das
migrações 0060 e 0070. Por isso este pacote:

* não cria tabela, coluna, índice nem gatilho;
* não grava no banco (as funções recebem uma conexão e só executam SELECT);
* não é importado por ``app.main``, pelas rotas nem pelos agentes — a aplicação se comporta como antes;
* não aprova, não homologa, não publica e não importa regra.

Conteúdo:
  ``integridade``  hash canônico do conteúdo de uma regra e de cada evento do histórico;
  ``validadores``  registro dos validadores existentes no código e vínculo regra → validador;
  ``previa``       plano (somente leitura) do que a carga inicial gravará quando as tabelas existirem.
"""
