# Arquitetura

```text
Arquivos locais
      |
      v
Ingestão e extração -> Catálogo técnico -> Sete agentes -> Achados e evidências
                                                        |
                                                        v
                                      Governança de regras e relatórios
```

**Ingestão** recebe arquivos ou pacotes e preserva identidade, hash, tamanho, extensão e status de extração.

**Catálogo técnico** organiza objetos, relações, colunas, programas, fluxos e referências encontradas nos artefatos.

**Agentes** executam etapas independentes de contexto, análise de DW, análise de ETL, QA, documentação e revisão. O orquestrador registra cada etapa e não transforma erro em aprovação.

**Governança** mantém regras, versões, severidade, aplicabilidade, evidências, testes e histórico de decisões.

**Persistência** usa SQLite local e diretórios locais de armazenamento. A interface é servida pelo FastAPI e por arquivos estáticos.

## Princípios

- local-first e somente-leitura para busca em diretórios;
- resultados determinísticos quando houver evidência suficiente;
- separação entre achado, regra, decisão e aplicação no QA;
- rastreabilidade por artefato, hash, execução e versão;
- falha explícita quando uma pré-condição não pode ser verificada;
- nenhuma conexão externa necessária para o fluxo principal.
