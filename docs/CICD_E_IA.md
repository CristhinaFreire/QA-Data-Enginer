# CI/CD e evolução com IA

Este documento descreve como o QA Local pode sair de uma execução manual e participar de uma esteira de entrega contínua, sem confundir a arquitetura atual com funcionalidades já implantadas.

## Estado atual

O produto roda localmente, recebe artefatos, executa verificações, grava o histórico em SQLite e gera relatórios. A interface é adequada para revisão humana e demonstração. Não há, nesta edição, um executor nativo de pipeline, um serviço remoto de artefatos nem uma integração obrigatória com GitHub Actions, GitLab CI, Azure Pipelines ou Jenkins.

## Arquitetura alvo de CI/CD

O primeiro passo é extrair uma operação não interativa do mesmo motor usado pela interface. Essa operação deve receber um diretório ou pacote, uma versão do catálogo e um modo de execução; ao final, deve devolver um código de saída, um relatório estruturado e os arquivos de evidência.

```text
Repositório → testes e lint → pacote de artefatos → QA Local
                                              ↓
                         JSON/HTML/PDF + código de saída
                                              ↓
             comentário no PR / artefato do pipeline / promoção
```

Uma política objetiva pode considerar erro crítico como bloqueante, recomendação como não bloqueante e “não verificado” como condição que exige revisão quando a regra for mandatória. Essa política deve ser versionada junto ao catálogo e revisada por responsáveis do time.

## Adoção gradual

Times que ainda não usam CI/CD podem começar com uma rotina manual repetível: uma pasta de entrada, um comando, um relatório e uma lista de critérios. Depois, o comando pode ser executado em um agente de CI em cada *pull request*. Quando o resultado estiver estável, o time pode adicionar aprovação obrigatória, retenção de evidências, comparação com a linha de base e métricas de qualidade.

O ponto de controle não deve ser “ter uma ferramenta”, mas tornar a entrega repetível. Se as regras mudam sem versão, os artefatos não têm hash ou o time não sabe o que bloqueia uma publicação, a esteira apenas automatiza a falta de governança.

## IA como camada opcional

A IA pode apoiar a leitura de documentação, sugerir regras e explicar achados, mas não deve ser o único mecanismo de decisão. O pipeline deve continuar capaz de executar o conjunto determinístico quando a IA estiver indisponível. Toda sugestão deve ser registrada como proposta, com evidência e revisão humana antes de virar regra aprovada.

Uma implementação segura pode usar um adaptador de provedor, permitir modelo local ou serviço externo configurável, aplicar anonimização e impor limites de custo. O relatório deve separar claramente resultado comprovado, recomendação gerada por IA e item não verificado.

## Critérios de prontidão para escalar

Antes de operar em escala, o projeto deve ter testes automatizados para regras críticas, catálogo versionado, contratos de saída estáveis, logs sem segredos, política de retenção, controle de permissões no agente de CI e uma forma de reproduzir uma execução a partir do commit e do pacote originais.
