"""Dicionário de dados SIMULADO (sintético) para o esquema DW_DEMO dos exemplos.

Divergências propositais em relação aos artefatos de ``samples/`` (para exercitar as validações):
  * ODS_MATRICULA.VL_MENSALIDADE é NUMBER(14,2) no banco (documento: NUMBER(12,2));
  * FAT_MATRICULA.SK_UNIDADE é NUMBER(10) no banco (documento: VARCHAR2(10));
  * FAT_MATRICULA.DS_OBSERVACAO não existe no banco; CD_SITUACAO existe e não está documentada;
  * VW_MATRICULA_CURSO depende também de DIM_SITUACAO_MATRICULA (não documentado);
  * ODS_UNIDADE (referenciada pela procedure) não existe; existe ODS_UNIDADES (nome semelhante).
"""
from __future__ import annotations

V, N, D, C = "VARCHAR2", "NUMBER", "DATE", "CHAR"

# coluna: (nome, tipo, char_length, precision, scale, nullable)
CATALOGO: dict[str, dict[str, dict]] = {
    "DW_DEMO": {
        "ODS_MATRICULA": {"tipo": "TABLE", "colunas": [
            ("NR_MATRICULA", V, 20, None, None, "N"), ("CD_CURSO", V, 20, None, None, "N"), ("CD_UNIDADE", V, 10, None, None, "N"),
            ("DT_MATRICULA", D, 0, None, None, "Y"), ("VL_MENSALIDADE", N, 0, 14, 2, "Y"), ("DT_CARGA", D, 0, None, None, "N")],
            "restricoes": [("PK_ODS_MATRICULA", "P", ["NR_MATRICULA"])]},
        "DIM_CURSO": {"tipo": "TABLE", "colunas": [
            ("SK_CURSO", N, 0, 10, 0, "N"), ("CD_CURSO", V, 20, None, None, "N"), ("NM_CURSO", V, 200, None, None, "Y"),
            ("CD_MODALIDADE", C, 3, None, None, "Y"), ("DT_CARGA", D, 0, None, None, "N")],
            "restricoes": [("PK_DIM_CURSO", "P", ["SK_CURSO"]), ("UK_DIM_CURSO_CD", "U", ["CD_CURSO"])]},
        "DIM_UNIDADE": {"tipo": "TABLE", "colunas": [
            ("SK_UNIDADE", N, 0, 10, 0, "N"), ("CD_UNIDADE", V, 10, None, None, "N"), ("NM_UNIDADE", V, 150, None, None, "Y"),
            ("DT_CARGA", D, 0, None, None, "N")], "restricoes": []},
        "FAT_MATRICULA": {"tipo": "TABLE", "colunas": [
            ("SK_CURSO", N, 0, 10, 0, "N"), ("SK_UNIDADE", N, 0, 10, 0, "N"), ("NR_MATRICULA", V, 20, None, None, "N"),
            ("DT_MATRICULA", D, 0, None, None, "Y"), ("VL_MENSALIDADE", N, 0, 12, 2, "Y"), ("QT_HORAS", N, 0, None, None, "Y"),
            ("CD_SITUACAO", C, 1, None, None, "Y"), ("DT_CARGA", D, 0, None, None, "N"), ("DT_ATUALIZACAO", D, 0, None, None, "Y")],
            "restricoes": [("PK_FAT_MATRICULA", "P", ["NR_MATRICULA"]), ("FK_FAT_MAT_CURSO", "R", ["SK_CURSO"], "PK_DIM_CURSO")]},
        "DIM_SITUACAO_MATRICULA": {"tipo": "TABLE", "colunas": [("CD_SITUACAO", C, 1, None, None, "N"),
                                                                ("DS_SITUACAO", V, 60, None, None, "Y")],
                                   "restricoes": [("PK_DIM_SITUACAO_MATRICULA", "P", ["CD_SITUACAO"])]},
        "ODS_UNIDADES": {"tipo": "TABLE", "colunas": [("CD_UNIDADE", V, 10, None, None, "N"), ("NM_UNIDADE", V, 150, None, None, "Y")],
                         "restricoes": []},
        "VW_MATRICULA_CURSO": {"tipo": "VIEW", "colunas": [("NR_MATRICULA", V, 20, None, None, "N"), ("NM_CURSO", V, 200, None, None, "Y")],
                               "dependencias": [("DW_DEMO", "FAT_MATRICULA", "TABLE"), ("DW_DEMO", "DIM_CURSO", "TABLE"),
                                                ("DW_DEMO", "DIM_SITUACAO_MATRICULA", "TABLE")],
                               "texto": "SELECT f.NR_MATRICULA, c.NM_CURSO FROM DW_DEMO.FAT_MATRICULA f JOIN DW_DEMO.DIM_CURSO c "
                                        "ON c.SK_CURSO = f.SK_CURSO JOIN DW_DEMO.DIM_SITUACAO_MATRICULA s ON s.CD_SITUACAO = f.CD_SITUACAO"},
        "PRC_CARGA_FAT_MATRICULA": {"tipo": "PROCEDURE", "dependencias": [
            ("DW_DEMO", "FAT_MATRICULA", "TABLE"), ("DW_DEMO", "ODS_MATRICULA", "TABLE"), ("DW_DEMO", "DIM_CURSO", "TABLE")]},
        "PRC_CARGA_DIM_UNIDADE": {"tipo": "PROCEDURE", "status": "INVALID", "dependencias": [("DW_DEMO", "DIM_UNIDADE", "TABLE")]},
        "SEQ_DIM_UNIDADE": {"tipo": "SEQUENCE"},
    },
}

ESQUEMAS = tuple(CATALOGO)
