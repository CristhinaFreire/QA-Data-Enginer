# QA Local de Engenharia de Dados

## Qualidade técnica para artefatos de DW e ETL, com evidência e rastreabilidade

O QA Local é uma aplicação independente para revisar artefatos de Engenharia de Dados antes que problemas de modelagem, carga, documentação e consistência cheguem a ambientes compartilhados.

Ele transforma arquivos técnicos em uma avaliação explicável: identifica o que foi analisado, quais regras foram aplicadas, quais evidências sustentam cada achado e quais pontos ainda precisam de validação humana.

![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi&logoColor=white)
![SQLite](https://img.shields.io/badge/Storage-SQLite-003B57?logo=sqlite&logoColor=white)
![Execução local](https://img.shields.io/badge/execução-local-4C1D95)

## Por que este produto existe

Em muitos times, a revisão de cargas e modelos depende de conferências manuais espalhadas em planilhas, mensagens e documentos. O resultado costuma ser pouco reproduzível: duas pessoas analisam o mesmo pacote e chegam a conclusões diferentes, sem um histórico claro do critério utilizado.

O QA Local organiza esse trabalho em um fluxo único, local e auditável. A pessoa envia os artefatos, executa a análise, revisa os achados, consulta as regras e exporta uma documentação técnica que pode ser discutida com Engenharia, Dados, Produto e Governança.

## O que uma demonstração mostra

1. iniciar a aplicação em `127.0.0.1`;
2. carregar o pacote sintético em `samples/`;
3. executar uma análise de SQL/DDL, documentação, amostra de dados e fluxo ETL;
4. visualizar achados classificados por severidade, evidência e status;
5. consultar o histórico e o catálogo de regras;
6. aprovar localmente uma regra com justificativa, exemplos positivo/negativo e versão;
7. exportar a documentação em Markdown, Word, PDF ou Excel.

O roteiro completo está em [docs/GUIA_DEMO.md](docs/GUIA_DEMO.md).

## Capacidades principais

O produto oferece análise determinística de scripts SQL/DDL, documentação, planilhas, CSV, JSON, YAML, PDF, DOCX e XML de fluxos ETL. Mantém histórico local em SQLite, registra evidências, diferencia conformidade, recomendação e indeterminação, e permite busca somente-leitura em diretórios escolhidos pela pessoa usuária.

A arquitetura organiza o processamento em sete agentes: ingestão, contexto, DW, ETL, QA, documentação e revisão. Cada etapa é observável e uma falha parcial nunca é apresentada como aprovação.

O catálogo de regras suporta situação, severidade, aplicabilidade, versão, evidências, casos positivos e negativos, validação técnica e aprovação operacional local. “Aprovada” significa aprovada dentro desta instalação; não significa certificação externa, conformidade regulatória ou garantia de produção.

## Segurança e privacidade por desenho

Esta edição é local-first. O servidor escuta somente em `127.0.0.1`, o armazenamento é SQLite local, a busca em diretórios é somente-leitura e não há necessidade de credenciais de serviços externos. Arquivos de dados, logs, banco local e ambiente virtual ficam fora do versionamento pelo `.gitignore`.

Não coloque no repositório dados de produção, segredos, credenciais, dumps ou documentos privados. O projeto demonstra uma arquitetura de QA; não substitui avaliação de segurança, revisão jurídica ou homologação de infraestrutura.

## Como executar no Windows

Pré-requisito: Python 3.13 de 64 bits.

```text
INSTALAR.bat
INICIAR.bat
```

Abra o endereço exibido no navegador. Para encerrar, execute `PARAR.bat`.

Para desenvolvimento:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8765
```

## Estrutura do repositório

| Diretório | Finalidade |
|---|---|
| `app/` | API, agentes, ingestão, análise, governança e relatórios |
| `web/` | Interface web local |
| `samples/` | Pacote sintético para demonstração |
| `config/` | Configurações locais sintéticas |
| `portatil/` | Instalação, inicialização e encerramento no Windows |
| `docs/` | Arquitetura, roteiro de demonstração e catálogo de regras |

## O que este projeto demonstra profissionalmente

Este portfólio evidencia modelagem de fluxo de qualidade, Engenharia de Dados, análise estática, ingestão segura, rastreabilidade de evidências, governança de regras, geração de documentação e preocupação com limites de escopo. O foco não é apenas “encontrar erros”, mas explicar por que um achado existe, qual é a evidência e qual decisão ainda precisa de uma pessoa.

## Limites honestos

O produto analisa artefatos fornecidos e não acompanha automaticamente a execução de uma plataforma de dados. Indicadores baseados em amostras são indicadores de qualidade da amostra, não prova de qualidade de todo o ambiente. A aprovação local das regras não é certificação externa. A IA permanece desabilitada por padrão nesta edição; o resultado principal é determinístico e reproduzível.

## Documentação

- [Guia de demonstração](docs/GUIA_DEMO.md)
- [Arquitetura e fluxo técnico](docs/ARQUITETURA.md)
- [Catálogo de regras e aprovação](docs/CATALOGO_REGRAS.md)
- [Segurança, privacidade e limites](docs/SEGURANCA.md)

## Licença e uso

Este repositório é uma demonstração de portfólio. Antes de reutilizar código em outro produto, revise as licenças das dependências e defina a licença do próprio projeto. Não publique dados ou ativos de terceiros.
