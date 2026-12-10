# Guia de demonstração

## Objetivo

Apresentar o QA Local como uma solução de QA técnico para Engenharia de Dados, destacando análise reproduzível, evidência verificável e decisão humana explícita.

## Roteiro

### 1. Apresentação

Explique que a aplicação é local, não envia os artefatos para serviços externos e revisa pacotes de DW e ETL antes da homologação.

### 2. Ingestão

Na tela **Enviar arquivos**, carregue os arquivos de `samples/`. O conjunto contém DDL, rotina de carga, fluxo ETL, regras de negócio e amostra de dados.

### 3. Execução

Execute o QA e mostre a separação entre achados comprovados, recomendações e itens indeterminados. Abra um achado e destaque artefato, evidência e recomendação.

### 4. Governança

Abra **Visão Geral** e **Catálogo de Regras**. Mostre o ciclo de proposta, revisão, validação técnica, aprovação local e disponibilidade no QA.

### 5. Relatório

Exporte um relatório e mostre que a documentação conserva contexto da execução, regras utilizadas, limitações e histórico.

## Mensagem comercial

“A proposta não é substituir o engenheiro de dados. É reduzir o trabalho repetitivo de conferência, tornar os critérios explícitos e produzir evidências que ajudem o time a decidir com mais segurança.”

## Perguntas respondidas

- Que artefatos foram analisados?
- Qual regra gerou cada achado?
- O resultado é comprovado, recomendado ou indeterminado?
- O critério foi aprovado e em qual versão?
- O que precisa de revisão humana?
- É possível repetir a análise e comparar o histórico?
