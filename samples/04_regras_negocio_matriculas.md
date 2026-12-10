# Carga de Matrículas — Regras de Negócio (SINTÉTICO)

> Documento fictício para demonstração da plataforma.

## Objetivo
Disponibilizar a fato FAT_MATRICULA com as matrículas ativas por curso e unidade,
alimentada diariamente a partir do ODS_MATRICULA.

## Regras de negócio
- RN01: Considerar apenas matrículas com DT_MATRICULA a partir de 01/01/2020.
- RN02: A unidade deve ser obtida da dimensão DIM_UNIDADE pelo código CD_UNIDADE.
- RN03: Matrículas canceladas devem ser excluídas da fato (status na DIM_SITUACAO_MATRICULA).
- RN04: A carga é incremental com base em DT_CARGA e na variável VAR_DT_REFERENCIA.

## Requisitos não funcionais
- RNF01: A carga diária deve terminar antes das 06h.
- RNF02: Falhas devem ser notificadas à equipe de sustentação.

## Objetos envolvidos
ODS_MATRICULA, DIM_CURSO, DIM_UNIDADE, FAT_MATRICULA, VW_MATRICULA_CURSO, PKG_CARGA_MATRICULA.
