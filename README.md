# QA Local de Engenharia de Dados

Aplicação local de portfólio para demonstrar análise determinística de qualidade em artefatos de Engenharia de Dados.

![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi&logoColor=white)
![SQLite](https://img.shields.io/badge/Storage-SQLite-003B57?logo=sqlite&logoColor=white)

## O que demonstra

- pipeline com sete agentes de análise e histórico local;
- validações de qualidade, severidade, evidência e rastreabilidade;
- leitura de scripts SQL, documentação, planilhas, XML e artefatos de ETL;
- busca local somente-leitura em diretórios escolhidos pela pessoa usuária;
- catálogo de regras com testes e aprovação operacional local;
- relatórios Markdown, Word, PDF e Excel;
- execução restrita a `127.0.0.1`, sem credenciais externas.

Aplicação independente para executar QA de Engenharia de Dados localmente no Windows. O escopo desta versão é análise de artefatos de DW, scripts SQL, documentos e fluxos ETL, busca local somente-leitura, histórico SQLite e relatórios. Nenhum serviço externo é necessário.

## Iniciar

1. Instale Python 3.13 de 64 bits.
2. Execute `INSTALAR.bat` nesta pasta e defina uma senha local.
3. Execute `INICIAR.bat`. O endereço fica restrito a `127.0.0.1`.
4. Use **Enviar arquivos** para criar uma análise avulsa e **Quality Assurance** para executar os sete agentes.
5. Use **Busca local** para cadastrar diretórios e pesquisar documentos. A busca não altera os arquivos.
6. Para encerrar, execute `PARAR.bat`.

## Escopo e limites

O banco é SQLite local e os relatórios são gerados na própria máquina. A aplicação não envia arquivos para a internet e a IA permanece desabilitada por padrão. As regras do catálogo são referências técnicas locais; sua aprovação na aplicação é uma aprovação operacional local, não uma certificação externa.

O projeto é executado localmente e não envia arquivos para serviços externos. Não inclua credenciais, dados de produção ou arquivos privados no repositório. Bibliotecas de terceiros permanecem sujeitas às suas respectivas licenças.

## Diagnóstico

Se a aplicação não abrir, confira `logs\aplicacao.log`. Para trocar a senha local, execute `.venv\Scripts\python.exe -B portatil\preparar.py --redefinir-senha`. A aplicação deve permanecer acessível somente nesta máquina.
