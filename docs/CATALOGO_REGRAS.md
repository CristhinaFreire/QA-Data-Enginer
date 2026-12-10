# Catálogo de regras

## Como uma regra é definida

Cada regra deve conter código, título, descrição, categoria, severidade, justificativa, aplicabilidade, evidência esperada, exemplo conforme, exemplo não conforme, método de verificação e versão.

## Critério de qualidade

Uma regra só deve ser aprovada localmente quando seu texto for objetivo, o resultado esperado puder ser observado em um artefato e existirem casos positivos e negativos. Regras vagas, dependentes de uma ferramenta específica ou sem evidência devem permanecer pendentes.

## Categorias recomendadas

- modelagem e integridade estrutural;
- qualidade e consistência de dados;
- segurança de cargas e tratamento de falhas;
- documentação e rastreabilidade;
- nomenclatura e organização;
- observabilidade e operação.

## Fluxo de aprovação

1. cadastrar a proposta;
2. verificar duplicidade ou conflito;
3. revisar descrição, severidade e aplicabilidade;
4. executar casos positivos e negativos;
5. registrar a decisão e a versão avaliada;
6. disponibilizar no QA somente quando a validação técnica estiver vigente.

A aprovação é local e declarada. Ela não representa selo, auditoria independente ou certificação de mercado.

## Exemplos de critérios objetivos

Uma tabela persistente deve possuir chave primária ou chave natural documentada. Uma transformação deve declarar suas colunas de saída quando o contrato depender do esquema. Uma carga deve registrar falha de etapa e não ocultar exceções. Uma regra de negócio documentada deve possuir correspondência identificável no artefato técnico ou ser marcada como não verificada.
