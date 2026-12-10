# Testes e critérios de prontidão

## O que já é validado

O repositório possui testes automatizados para o parser SQL, o parser XML de ETL e a leitura segura de pacotes ZIP. Os casos cobrem objetos e comandos básicos, rejeição de declarações XML perigosas, traversal de caminho e limites de tamanho. A compilação de `app/`, `portatil/` e `tools/` também faz parte da validação.

O workflow `.github/workflows/ci.yml` executa essas verificações em cada *push* e *pull request*. O arquivo `requirements-travado.txt` é a referência de versões reproduzíveis para instalações controladas; `requirements.txt` permanece como especificação de instalação por faixas compatíveis.

## O que ainda deve crescer

Os parsers são heurísticos e precisam de uma matriz de regressão maior, com SQL dialetal, XMLs reais anonimizados, arquivos truncados, codificações diferentes e casos-limite de estruturas aninhadas. As APIs também devem ganhar testes de contrato para upload, análise, catálogo, exportação e busca local.

Antes de uma adoção automatizada, recomenda-se acrescentar cobertura mínima por módulo, testes de migração em banco vazio e banco existente, teste de segurança com `ACESSO_MODO=ligado` e execução do mesmo comando em ambiente limpo. A camada ASGI de acesso agora é aplicada ao objeto exportado por `app.main:app` quando o modo está ligado; ainda assim, a publicação corporativa deve validar proxy, cabeçalhos, segredo, identidade e proteção CSRF em um ambiente controlado.
