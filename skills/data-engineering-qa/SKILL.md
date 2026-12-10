---
name: qa_local-oracle-odi
description: Padrão de nomes da Equipe Engenharia de Dados (Local / Sistema QA Local) para objetos Oracle 19c e ODI, proposta v0.1. Use ao interpretar documentos, DDL, PL/SQL e exports ODI de projetos de carga e ao apontar divergências de nomenclatura.
versao_padrao: "0.1 · 14/11/2026 (proposta)"
---

# Padrão QA Local — nomes de objetos Oracle e ODI (proposta v0.1)

Fonte única: **Padrão de Nomenclatura · ODI e Oracle — Proposta de padrão de nomes para objetos novos**,
versão 0.1 de 14/11/2026, Equipe Engenharia de Dados — Local (arquivo `Padrao_Nomenclatura_Proposta.docx`,
SHA-256 `4C5DFE5C05269DF51908F662C23BC8B3E7DE80BC4AEAE09F91EF86BFB71DF448`).
Não use práticas de mercado, memória ou sugestões próprias como convenção. Esta skill só repete o documento;
as verificações automáticas estão no catálogo de regras da plataforma (tipo `nomenclatura_padrao`).

## Situação e escopo

- É uma **proposta**. Nenhuma regra dela é padrão oficial até ser aprovada por uma pessoa em Gestão de Padrões.
  Escreva "segue / diverge da proposta de nomenclatura v0.1", nunca "conforme o padrão oficial".
- Vale para **objetos novos** no ODI e nos schemas `DDA_BI`, `DDA_BIDW`, `DDA_IIF` e `DDA_SSBI`.
  **Objetos existentes não precisam ser renomeados.** Schema fora dos quatro: a proposta não se aplica.
- Ler ou importar um arquivo pela primeira vez **não prova** que o objeto é novo; nem `CREATE`, nem ano no nome,
  nem data de upload. Alterar um objeto existente não o torna novo.
- Evidência de que é novo: declaração de escopo do projeto (YAML/JSON com a chave `nomenclatura_qa`) ou data de
  criação do ODI com data de corte declarada. Sem evidência: **aplicabilidade indeterminada**, nunca divergência.
- As contagens da coluna "Base" do documento justificam a escolha; não são inventário atual, meta nem peso.

## Como responder

Cada objeto termina em um de quatro estados: **conforme**, **divergente**, **inaplicável** (existente ou fora
do escopo) ou **indeterminado** (falta evidência ou o ponto está pendente). Sempre informe objeto, local no
artefato, evidência, seção do documento e, quando houver, a pendência (PEND-xx). Ambiguidade nunca vira
conformidade nem falha. Função de tabela ou de coluna vem de metadado ou declaração, não do próprio nome que
está sendo verificado.

## Seção 2 · Regras gerais

| Regra | Exemplo correto | Evitar |
|---|---|---|
| Letras maiúsculas, palavras separadas por `_` | `FAT_GESAD_ABASTECIMENTO` | `Fat_Gesad`, `fatGesad` |
| Sem acento e sem espaço (exceção: colunas das views do `DDA_SSBI`) | `DIM_SITUACAO_ALUNO` | `DIM_SITUAÇÃO`, `LP_ CAMPANHA` |
| Sem cópia, backup, teste, data ou nome de pessoa | — | `Cópia de ...`, `_BKP`, `_OLD`, `_TESTE`, `_20261029`, `LETICIA_TURMAS` |
| Objeto temporário de desenvolvimento é apagado ao final | — | `TB1`, `TESTE_EDUC` |

Cuidados: `DT`, `DATA`, números de nível e códigos não são data de cópia. Nome de pessoa só com declaração.
Temporário: só diverge com evidência de que o desenvolvimento terminou e o objeto continua existindo; a
plataforma nunca exclui objetos; staging de carga não é temporário de desenvolvimento.

## Seção 3 · Sigla da tabela

Toda dimensão e toda fato tem uma sigla curta e única, usada na chave estrangeira, na PK, nos índices, nas FKs e
na sequence. Dimensão `D<ABREVIAÇÃO>` (`DCR`, `DUORG`, `DEMP`, `DCTA`, `DPRO`); fato `F<ABREVIAÇÃO>` (`FRH`,
`FRAZ`, `FFIN`). Antes de criar uma sigla nova, confira se ela já existe. O documento não define comprimento,
algoritmo de abreviação nem domínio da unicidade: sem cadastro completo, não certifique unicidade.

## Seção 4 · Oracle, tabelas

| Camada | Padrão | Exemplo |
|---|---|---|
| ODS (cópia da origem) | `ODS_<TABELA DA ORIGEM>` ou `ODS_<SISTEMA>_<TABELA>` | `ODS_SLOGPLETIVO`, `ODS_BAW_PCN_ATIVIDADE` |
| ODS · delta da carga (MINUS) | `ODS_<TABELA>_M`: mesmas colunas da ODS, sem as de vigência; carregada pelo mapping `MAP_ODS_<TABELA>_MINUS` | `ODS_CLIENTES_M` |
| ODS de API (dados novos de API externa) | `ODS_<SISTEMA>_<NOME>` | `ODS_BYSAT_DESLOCAMENTO`, `ODS_TICKET_TRANSACAO` |
| Integração entre sistemas (`DDA_IIF`) | `IIF_<SISTEMA>_<NOME>_IN` / `_OUT` | `IIF_LG_CCT_OUT`, `IIF_SPESSOA_IN` |
| Dimensão | `DIM_<NOME>` (ou `DIM_<ASSUNTO>_<NOME>`) | `DIM_UNIDADES_ORG`, `DIM_GESAD_VEICULO` |
| Fato | `FAT_<NOME>` (ou `FAT_<ASSUNTO>_<NOME>`) | `FAT_RAZAO`, `FAT_GESAD_ABASTECIMENTO` |
| Temporária / staging | `<NOME>_TMP` | `BI_SC7_TMP`, `ODS_SPREDIO_TMP` |
| Auxiliar de carga | `BI_<NOME>_AUX` | `BI_CONTRATO_AUX` |
| Apoio do BI (parâmetro, de-para, controle) | `BI_<NOME>` | `BI_PARAMETROS_REGRA_PROCESSO`, `BI_DEPARA_UO_EDU_DN` |
| Log | `LOG_<NOME>` | `LOG_EXEC_BI_COMPRAS` |

Assunto (DIM/FAT) e sistema (ODS) são alternativas, não componentes obrigatórios.

## Seção 5 · Oracle, colunas das tabelas

| Tipo de coluna | Padrão | Exemplo |
|---|---|---|
| Chave da dimensão | `ID` | `ID` |
| Chave estrangeira na fato | `D<SIGLA>_ID` | `DCR_ID`, `DUORG_ID`, `DEMP_ID` |
| Chave de data na fato | `DT_ID`; se houver mais de uma, `DDT_<NOME>_ID` | `DT_ID`, `DDT_SC_LIB_ID` |
| Chave natural (da origem) | `NK_<NOME>` | `NK_PLACA` |
| Código | `COD_<NOME>` | `COD_MUNICIPIO` |
| Descrição | `DESC_<NOME>` | `DESC_CURSO` |
| Nome | `NOME_<NOME>` | `NOME_ALUNO` |
| Data | `DT_<NOME>` | `DT_EMISSAO` |
| Valor | `VALOR_<NOME>` | `VALOR_PAGO` |
| Quantidade | `QTD_<NOME>` | `QTD_ITENS` |
| Número | `NUM_<NOME>` | `NUM_CONTRATO` |
| Flag (S/N) | `FLAG_<NOME>` | `FLAG_ATIVO` |
| Indicador | `IDC_<NOME>` | `IDC_INDUSTRIA` |

Variantes contrastadas pelo documento (não satisfazem a proposta em objeto novo, quando a função da coluna é
conhecida): `CODIGO_`, `DESCRICAO_`, `NM_`, `DATA_`, `VL_`, `QT_`, `NR_`, `FL_`, `IND_`.
Colunas de controle: `DT_CARGA` (data/hora da carga), `DT_INI_VIG` e `DT_FIM_VIG` (vigência em dimensão com
histórico), `FLAG_ATUAL` (versão atual em dimensão com histórico). O documento padroniza os nomes; não diz que
são obrigatórias (PEND-15).

## Seção 6 · Oracle, chaves, índices e sequences

| Objeto | Padrão | Exemplo |
|---|---|---|
| Primary key | `<SIGLA>_PK` | `DGEST_PK`, `DMODELOSSOL_PK` |
| Foreign key | `F<SIGLA FATO>_<SIGLA DIM>_FK` | `FFIN_DCR_FK`, `FRAZ_DCLIPF_ID_FK` |
| Unique key | `<SIGLA>_UK` | `DFIL_UK` |
| Check | `<SIGLA>_<COLUNA>_CK` | `DCUR_STATUS_CK` |
| Índice | `<SIGLA>_<COLUNA>_I` | `DUORG_COD_MASCARA_6_I`, `FAT_MC_DT_COMP_I` |
| Sequence de dimensão | `DW_<SIGLA>_SEQ` | `DW_DPREDIOS_SEQ` |
| Sequence de ODS | `ODS_<TABELA>_SEQ` | `ODS_SFREQUENCIA_SEQ` |

Toda constraint recebe nome; nenhuma fica com o nome gerado pelo Oracle (`SYS_C...`). Constraint sem nome no
DDL é evidência; documentação parcial sem o nome não é. O documento não define índice multicoluna, várias
constraints do mesmo tipo, sufixos sequenciais nem sequence de fato.

## Seção 7 · Oracle, views e programas

| Objeto | Padrão | Exemplo |
|---|---|---|
| View (`DDA_BI`, `DDA_BIDW`, `DDA_IIF`) | `<NOME>_VW` | `BPD_PRODUCAO_EMPRESAS_VW` |
| View de consumo (`DDA_SSBI`) | `SSBI_<DIM ou FAT>_<NOME>_VW` | `SSBI_DIM_UNIDADES_ORG_VW` |
| Package | `BI_<ASSUNTO>_PCK` | `BI_COMPRAS_SUP_PCK` |
| Procedure | `<NOME>_PRC` | `BI_POPULA_FATO_PRC` |
| Function | `<NOME>_FNC` | `GET_NOTA_FNC` |
| Trigger | `<NOME>_TRG` | (sem exemplo no documento) |
| Variável PL/SQL | `v_<NOME>` | `v_msg` |
| Parâmetro PL/SQL | `p_<NOME>` | `p_tab` |

No Oracle, sufixo (`_PRC`, `_FNC`, `_PCK`, `_VW`); no ODI, prefixo (`PRC_`, `PKG_`, `MAP_`, `V_`). Avalie pela
tecnologia e pelo tipo do objeto, nunca só por conter `PRC`.

## Seção 8 · DDA_SSBI, colunas das views de consumo

As views do `DDA_SSBI` são lidas pelo Power BI; atributos e medidas usam nome de negócio, com acento e espaço.
As `*_CLEANED_VW` existentes são o modelo das colunas; views novas não levam `CLEANED` no nome.

| Regra | Exemplo |
|---|---|
| Chaves e colunas técnicas ficam com o nome da tabela | `ID`, `DCR_ID`, `DEMP_ID`, `DT_ID` |
| Na view de dimensão, a chave é `ID` | `ID` (não `DCR_ID`) |
| Atributos e medidas: inicial maiúscula, com acento, separados por espaço | `Data de Lançamento`, `Valor Crédito`, `Situação Empresa` |
| Atributo de hierarquia corporativa leva a sigla da dimensão na frente | `UO Nível 1`, `CR Cód. Estruturado Nível 2` |
| Nenhuma coluna técnica fica sem tradução | `DCR_CODIGO_1` → `CR Código 1` |
| Só entram as colunas usadas no relatório | — |

Vocabulário: usar `Cód.` (não `Código` como prefixo, `Cod.`, `Cod`); `Número` (não `Núm.`, `Num.`, `Nº`);
`Quantidade` (não `Qtd.`, `Qtd`, `Qtde`); `Descrição` (não `Descricao`, `Desc.`); `Data` (não `Dt.`);
`Valor` (não `Vlr.`). Compare palavra a palavra, preserve siglas (`UO`, `CR`, `CNAE`) e as partículas dos
exemplos (`de`, `do`); não aplique title case genérico. Uso no relatório exige evidência de linhagem.

## Seção 9 · ODI

| Objeto | Padrão | Exemplo |
|---|---|---|
| Projeto | `PRJ_<BI, INTEGRACAO ou REPLICACAO>_<ASSUNTO>` | `PRJ_BI_TRANSPORTE` |
| Mapping de DW | `MAP_<DIM ou FAT>_<TABELA DE DESTINO>` | `MAP_DIM_GESAD_VEICULO` |
| Mapping de integração | `MAP_<SISTEMA>_<NOME>` | `MAP_SGE_ALUNOS` |
| Variável | `V_<NOME>`, tudo maiúsculo | `V_DT_CORTE` |
| Procedure | `PRC_<NOME>` | `PRC_TRUNCATE_FATO` |
| Package | `PKG_<CAMADA>_<NOME>` | `PKG_FAT_GESAD` |
| Load Plan | `LP_<NOME>` | `LP_ODS_DIARIA` |
| Modelo | `MOD_<SCHEMA>` | `MOD_DDA_BIDW` |
| Pasta | nome do assunto, sem Primeira Pasta | `DIMENSOES`, `FATOS` |

## Pendências (não decida por conta própria)

Os pontos 1 e 2 estão na seção 10 do documento; os demais vêm da própria redação e dos exemplos. O texto
original e a decisão necessária de cada um ficam em `app/rules/nomenclatura.py` (`PENDENCIAS`) e em
`GET /api/nomenclatura/fonte`.

| Código | Ponto | Até a decisão |
|---|---|---|
| PEND-01 | Significado do sufixo `_S` nas ODS (ex.: `ODS_FCFO_S`) | Não criar ODS nova com `_S`; não presumir o significado; não cobrar objetos antigos |
| PEND-02 | API externa vai para ODS ou para `DDA_IIF`? | Formato `ODS_<SISTEMA>_<NOME>` avaliado; schema não |
| PEND-03 | `D<SIGLA>_ID`: a sigla já tem D (exemplo `DCR_ID`, não `DDCR_ID`) | Não concatenar o D |
| PEND-04 / 05 | FK `F<SIGLA FATO>_...` com sigla que já tem F; `FRAZ_DCLIPF_ID_FK` com `_ID` | Só o sufixo `_FK` é conferido |
| PEND-06 | `MAP_<DIM ou FAT>_<TABELA DE DESTINO>` duplicaria `DIM` | Camada conferida; composição pendente |
| PEND-07 | `IIF_SPESSOA_IN` não separa sistema e nome | Não reprovar o exemplo |
| PEND-08 / 12 | Colunas técnicas: manter nome × traduzir; chave da view de dimensão quando a origem não se chama `ID` | Indeterminado |
| PEND-09 | `Código` só não pode ser prefixo, mas há `CR Código 1` | Indeterminado fora do início |
| PEND-10 | Maiúsculas gerais × `v_msg`, `p_tab` e nomes de negócio | Exemplos aceitos; outras caixas indeterminadas |
| PEND-11 | Siglas técnicas (`DUORG`, `DCR`) × de negócio (`UO`, `CR`) | Exige mapeamento declarado |
| PEND-13 / 14 | Padrões de coluna valem para ODS? Quais colunas de vigência saem da ODS delta? | Indeterminado sem declaração |
| PEND-15 | Colunas de controle obrigatórias? Várias chaves de data: todas `DDT_`? | Não exigir presença nem escolher composição |
| PEND-16 | Comprimento de sigla, unicidade, índice multicoluna, várias constraints, camadas ODI | Não inventar limites |
| PEND-17 | Nomes de pessoa, datas, "final" do desenvolvimento | Só evidência explícita |
| PEND-18 | Como provar que um objeto é novo | Declaração de escopo ou data de criação ODI |

Fora do documento (não cobre e não sugira como padrão): tamanho máximo de identificador, tipos Oracle,
tamanho de coluna, SCD, índices obrigatórios, estrutura física, novas camadas, regra de bloqueio de schema.
