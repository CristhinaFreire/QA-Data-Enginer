# Segurança, privacidade e limites

## Proteções da edição local

O servidor é limitado a `127.0.0.1`. A busca em diretórios selecionados é somente-leitura. O armazenamento de execução, banco e logs fica na máquina local. O repositório não deve conter dados reais, segredos, tokens, backups ou arquivos privados.

## O que não é feito

O fluxo principal não consulta bancos, plataformas de ETL, diretórios corporativos ou serviços de colaboração. Também não altera arquivos encontrados na busca local.

## Limites do resultado

Um resultado “conforme” significa que a verificação implementada não encontrou evidência de violação nos artefatos analisados. Não significa que todo o ambiente esteja correto. “Não verificado” é um resultado válido quando faltam artefatos, contexto ou dados suficientes.

## Publicação

Antes de publicar uma alteração, revise o diff, execute uma busca por segredos e confirme que somente amostras sintéticas estão presentes. Dependências de terceiros mantêm suas próprias licenças.
