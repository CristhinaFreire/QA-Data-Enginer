"""SharePoint/Graph SIMULADO — estrutura de pastas da Equipe com arquivos SINTÉTICOS.

Servido por ``httpx.MockTransport`` (hosts ``*.simulado.invalid``, que nunca resolvem na internet).
Cenário original (0.7.0): pasta do projeto com Markdown, SQL, XML ODI e CSV; um SQL idêntico ao anexo do JIRA simulado
(duplicidade entre fontes); um formato não suportado; um arquivo acima do limite; uma subpasta sem permissão (403);
paginação por @odata.nextLink; redirecionamento do download para outro host.
``SHAREPOINT_SIMULADO_REVISAO=2`` altera um documento (novo eTag/conteúdo) para exercitar versões.

v0.8.0 (vínculo projeto JIRA → pasta): duas bibliotecas do site local-documentacao — *BI Documentacao Projetos* (drive
``b!drive-simulado``) e *BI Documentacao Processos* (drive ``b!drive-processos``) — com várias pastas de projeto:
a pasta do SINT (vinculada), uma pasta compartilhada por dois projetos (ambígua), uma pasta para vínculo informado
manualmente (com Word, PDF e documentos com macro), uma pasta restrita (403 ao resolver) e uma pasta de Processos.
Os itens trazem ``parentReference.path`` (como no Graph), usado para conferir se o arquivo continua na pasta vinculada.
Word e PDF são gerados aqui mesmo (bytes sintéticos), sem tocar em ``samples/``.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import zipfile
from urllib.parse import quote, unquote, urlsplit

import httpx

from ...config import BASE_DIR

HOST_GRAPH = "graph.simulado.invalid"
HOST_SITE = "qa_local.simulado.invalid"
SUFIXO_DOWNLOAD = HOST_SITE
SITE = f"https://{HOST_SITE}/sites/local-documentacao"
# MVP 1.1: a biblioteca principal do simulador REPRESENTA a biblioteca central dos projetos de Engenharia de Dados
# (mesmo nome da real, com os dois espaços; o host continua fictício e todo o conteúdo é sintético).
BIBLIOTECA = f"{SITE}/BI  Documentao ProjetosDemandas"
BIBLIOTECA_PROCESSOS = f"{SITE}/BI Documentacao Processos"
BIBLIOTECAS = (BIBLIOTECA, BIBLIOTECA_PROCESSOS)


def bibliotecas_ativas() -> tuple[str, ...]:
    """Entradas autorizadas no modo simulado. ``SHAREPOINT_SIMULADO_BIBLIOTECAS=central`` deixa só a biblioteca central
    (como na configuração pretendida para a integração real); sem a variável, as duas bibliotecas do simulador."""
    return (BIBLIOTECA,) if os.getenv("SHAREPOINT_SIMULADO_BIBLIOTECAS", "").strip().lower() == "central" else BIBLIOTECAS


def representada() -> str:
    """``SHAREPOINT_SIMULADO_REPRESENTA``: endereço da biblioteca corporativa que a biblioteca principal do simulador
    REPRESENTA. Com ela, um endereço dessa biblioteca (copiado do SharePoint real) é lido no simulador como o endereço
    equivalente — só o TEXTO é convertido; o host real nunca é contatado (o transporte do simulador não tem rede).
    Sem a variável (padrão e testes), endereços de outro host continuam fora dos autorizados."""
    return os.getenv("SHAREPOINT_SIMULADO_REPRESENTA", "").strip().rstrip("/")


PASTA_PROJETO = f"{BIBLIOTECA}/SENAI - SINT Carga de Matriculas"
PASTA_AMBIGUA = f"{BIBLIOTECA}/QA Local - Indicadores OKR (sintetico)"
PASTA_MANUAL = f"{BIBLIOTECA}/SESI - Projeto sem vinculo (sintetico)"
PASTA_OUTRA = f"{BIBLIOTECA}/SENAI - Outra pasta (sintetica)"
PASTA_RESTRITA = f"{BIBLIOTECA}/SENAI - Pasta restrita (sintetica)"
PASTA_PROCESSOS = f"{BIBLIOTECA_PROCESSOS}/Governanca/Power BI (sintetico)"
PASTA_MATRICULAS = f"{BIBLIOTECA}/SESI - Matriculas Fase 2 (ficticio)"
DRIVE = "b!drive-simulado"
DRIVE_PROCESSOS = "b!drive-processos"
DRIVES = {DRIVE: BIBLIOTECA, DRIVE_PROCESSOS: BIBLIOTECA_PROCESSOS}
SAMPLES = BASE_DIR / "samples"
GRAPH_RECEBIDAS: list[tuple[str, str]] = []           # (método, caminho) — inspeção nos testes (somente GET)


def _ler(nome: str) -> bytes:
    p = SAMPLES / nome
    return p.read_bytes() if p.is_file() else b""


def revisao() -> int:
    try:
        return int(os.getenv("SHAREPOINT_SIMULADO_REVISAO", "1"))
    except ValueError:
        return 1


def _contexto() -> bytes:
    base = ("# Contexto do projeto (SINTÉTICO)\n\nCarga diária de matrículas para o DW_DEMO.\n\n"
            "## Objetos\n- Tabela DW_DEMO.FAT_MATRICULA (fato)\n- Tabela DW_DEMO.ODS_MATRICULA (origem)\n"
            "- View DW_DEMO.VW_MATRICULA_CURSO\n")
    if revisao() >= 2:
        base += "\n## Revisão 2\n- Incluída a regra RN05: excluir matrículas de teste (NR_MATRICULA iniciando por 'T').\n"
    return base.encode()


# ------------------------------------------------------------------ documentos sintéticos (Word e PDF)
def docx_sintetico(paragrafos: list[str], *, macro: bool = False) -> bytes:
    """DOCX mínimo (OOXML) com parágrafos de texto; ``macro=True`` inclui ``word/vbaProject.bin`` (conteúdo ativo)."""
    corpo = "".join(f'<w:p><w:r><w:t xml:space="preserve">{p.replace("&", "&amp;").replace("<", "&lt;")}</w:t></w:r></w:p>'
                    for p in paragrafos)
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           f"<w:body>{corpo}</w:body></w:document>")
    tipos = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="xml" ContentType="application/xml"/>'
             + ('<Default Extension="bin" ContentType="application/vnd.ms-office.vbaProject"/>' if macro else "")
             + '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
               'wordprocessingml.document.main+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/></Relationships>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", tipos)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", doc)
        if macro:
            z.writestr("word/vbaProject.bin", b"\xd0\xcf\x11\xe0MACRO-SINTETICA-NAO-EXECUTAVEL")
    return buf.getvalue()


def pdf_sintetico(linhas: list[str]) -> bytes:
    """PDF 1.4 mínimo, uma página, fonte Helvetica, texto extraível."""
    def esc(s: str) -> str:
        return s.encode("latin-1", "replace").decode("latin-1").replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    fluxo = "BT /F1 11 Tf 72 760 Td 14 TL " + " ".join(f"({esc(t)}) Tj T*" for t in linhas) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
            f"<< /Length {len(fluxo.encode('latin-1'))} >>\nstream\n{fluxo}\nendstream",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    saida = bytearray(b"%PDF-1.4\n")
    pos = []
    for n, o in enumerate(objs, start=1):
        pos.append(len(saida))
        saida += f"{n} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(saida)
    saida += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    saida += "".join(f"{p:010d} 00000 n \n" for p in pos).encode()
    saida += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(saida)


# ------------------------------------------------------------------ árvore (id → item)
def arvore() -> dict:
    """id -> item. Pastas têm 'filhos' (None = 403 ao listar); arquivos têm 'conteudo' ou 'tamanho' declarado.
    'pai' é o id da pasta-mãe ('' = raiz da biblioteca); 'drive' identifica a biblioteca."""
    r = revisao()

    def pasta(i, nome, pai, filhos, drive=DRIVE, **k):
        return {"id": i, "name": nome, "pai": pai, "filhos": filhos, "drive": drive, **k}

    def arq(i, nome, dados, pai, etag=1, tamanho=None, drive=DRIVE):
        return {"id": i, "name": nome, "conteudo": dados, "tamanho": tamanho, "pai": pai, "etag": etag, "drive": drive}

    itens = {
        # --- pasta do projeto SINT (cenário 0.7.0, inalterado)
        "raiz": pasta("raiz", "SENAI - SINT Carga de Matriculas", "", ["f01", "f03", "f04", "f05", "f06", "a07", "a08"]),
        "f01": pasta("f01", "01 Gestao do Projeto", "raiz", ["a01"]),
        "f03": pasta("f03", "03 Requisitos", "raiz", ["a02"]),
        "f04": pasta("f04", "04 Desenvolvimento", "raiz", ["f04s", "f04o"]),
        "f04s": pasta("f04s", "sql", "f04", ["a03", "a04"]),
        "f04o": pasta("f04o", "odi", "f04", ["a05"]),
        "f05": pasta("f05", "05 Homologacao", "raiz", ["a06"]),
        "f06": pasta("f06", "06 Restrito", "raiz", None),          # 403 ao listar
        "a01": arq("a01", "Contexto.md", _contexto(), "f01", etag=r),
        "a02": arq("a02", "regras_negocio.md", _ler("04_regras_negocio_matriculas.md"), "f03"),
        "a03": arq("a03", "ddl_dw_demo.sql", _ler("01_ddl_dw_demo.sql"), "f04s"),   # = anexo JIRA 10005
        "a04": arq("a04", "prc_carga_dim_unidade.sql", _ler("02_prc_carga_matricula.sql"), "f04s"),
        "a05": arq("a05", "export_odi_dw_demo.xml", _ler("03_export_odi_dw_demo.xml"), "f04o"),
        "a06": arq("a06", "evidencias.csv", _ler("05_amostra_ods_matricula.csv"), "f05"),
        "a07": arq("a07", "modelo.pbix", b"\x00\x01binario-sintetico", "raiz"),
        "a08": arq("a08", "backup_completo.zip", b"", "raiz", tamanho=900 * 1024 * 1024),
        # --- pasta citada por DOIS projetos aprovados (vínculo ambíguo)
        "okr": pasta("okr", "QA Local - Indicadores OKR (sintetico)", "", ["k01"]),
        "k01": arq("k01", "Painel_OKR.md", b"# Painel OKR (sintetico)\n\nIndicadores compartilhados.\n", "okr"),
        # --- pasta para vínculo informado manualmente (projeto sem link no JIRA)
        "man": pasta("man", "SESI - Projeto sem vinculo (sintetico)", "", ["m01", "m02", "m03", "m04", "m05"]),
        "m01": arq("m01", "Requisitos.docx", docx_sintetico([
            "Requisitos do projeto (SINTETICO)", "RN01: Considerar apenas registros ativos da DW_DEMO.DIM_UNIDADE.",
            "RN02: A carga deve terminar antes das 06h."]), "man"),
        "m02": arq("m02", "Especificacao.pdf", pdf_sintetico([
            "Especificacao tecnica (SINTETICA)", "Tabela de destino: DW_DEMO.FAT_MATRICULA", "Periodicidade: diaria"]), "man"),
        "m03": arq("m03", "Planilha_com_macro.docm", docx_sintetico(["Documento com macro (sintetico)"], macro=True), "man"),
        "m04": arq("m04", "Contrato_macro_disfarcada.docx", docx_sintetico(["DOCX com vbaProject.bin (sintetico)"], macro=True),
                   "man"),
        "m05": arq("m05", "consulta_validacao.sql", b"SELECT COUNT(*) FROM DW_DEMO.FAT_MATRICULA;\n", "man"),
        # --- pasta fictícia do id 18574
        **_pasta_matriculas(pasta, arq),
        # --- outra pasta da mesma biblioteca (destino de arquivo "movido" nos testes)
        "out": pasta("out", "SENAI - Outra pasta (sintetica)", "", ["o01"]),
        "o01": arq("o01", "nao_pertence.md", b"# Fora da pasta vinculada (sintetico)\n", "out"),
        # --- pasta sem permissão para a identidade do aplicativo (403 ao resolver)
        "rst": pasta("rst", "SENAI - Pasta restrita (sintetica)", "", None, negar_resolucao=True),
        # --- biblioteca de Processos
        "gov": pasta("gov", "Governanca", "", ["pbi"], drive=DRIVE_PROCESSOS),
        "pbi": pasta("pbi", "Power BI (sintetico)", "gov", ["p01", "p02"], drive=DRIVE_PROCESSOS),
        "p01": arq("p01", "Padrao_PowerBI.md", b"# Padrao de paineis Power BI (sintetico)\n\n- Medidas em DAX documentadas.\n",
                   "pbi", drive=DRIVE_PROCESSOS),
        "p02": arq("p02", "Checklist_publicacao.pdf", pdf_sintetico(["Checklist de publicacao (SINTETICO)",
                                                                     "1. Revisar medidas", "2. Validar RLS"]),
                   "pbi", drive=DRIVE_PROCESSOS),
    }
    if cenario() == "biblioteca_central":
        itens.update(_biblioteca_central(pasta, arq, r))
    return itens


def cenario() -> str:
    """``SHAREPOINT_SIMULADO_CENARIO=biblioteca_central`` acrescenta à biblioteca principal um conjunto maior de pastas de
    projeto FICTÍCIAS, no formato da biblioteca central (entidade - nome; pastas numeradas por etapa; Word, PDF, Markdown,
    SQL, XML do ODI, CSV e formatos não suportados). Sem a variável, o simulador fica como sempre foi (testes existentes)."""
    return os.getenv("SHAREPOINT_SIMULADO_CENARIO", "").strip().lower()


ETAPAS_PADRAO = ("01 Gestão do Projeto", "02 Estruturação do Projeto", "03 Carga e Cubo de Dados", "04 Modelo Semântico em Power BI",
                 "05 Produto de Dados em Power BI", "06 Homologação", "07 Qualidade e Segurança dos Dados", "08 Implantação em Produção",
                 "09 Governança")


def _biblioteca_central(pasta, arq, r: int) -> dict:
    """Pastas de projeto FICTÍCIAS (nenhum nome, pessoa ou conteúdo real). ``r`` é a revisão do simulador: a partir da 3,
    alguns documentos mudam de conteúdo (nova versão na origem) e surge um arquivo novo — para exercitar o retorno às
    fontes vinculadas."""
    t: dict = {}
    rev = f"\n\n## Revisão {r}\n- Ajuste fictício registrado na revisão {r} do simulador.\n" if r >= 3 else ""

    def projeto(pid: str, nome: str, conteudo: dict[str, dict], pai: str = "") -> None:
        """conteudo: etapa -> {subpasta ou '': [(nome do arquivo, bytes, etag, tamanho declarado)]}"""
        filhos = []
        for n, etapa in enumerate(ETAPAS_PADRAO, start=1):
            eid = f"{pid}e{n}"
            filhos.append(eid)
            sub_ids = []
            for s, (subpasta, arquivos) in enumerate((conteudo.get(etapa) or {}).items(), start=1):
                alvo = eid
                if subpasta:
                    alvo = f"{eid}s{s}"
                    sub_ids.append(alvo)
                ids = []
                for k, (nome_arq, dados, etag, tam) in enumerate(arquivos, start=1):
                    aid = f"{alvo}a{k}"
                    ids.append(aid)
                    t[aid] = arq(aid, nome_arq, dados, alvo, etag=etag, tamanho=tam)
                if subpasta:
                    t[alvo] = pasta(alvo, subpasta, eid, ids)
                else:
                    sub_ids += ids
            t[eid] = pasta(eid, etapa, pid, sub_ids)
        t[pid] = pasta(pid, nome, pai, filhos)

    md = lambda titulo, corpo: (f"# {titulo} (FICTÍCIO)\n\n{corpo}\n").encode("utf-8")   # noqa: E731
    sql = lambda tabela: (f"-- Script FICTICIO de carga\nCREATE OR REPLACE VIEW DW_DEMO.VW_{tabela} AS\nSELECT T.ID_{tabela}, T.DT_CARGA\n"   # noqa: E731
                          f"  FROM DW_DEMO.FAT_{tabela} T\n WHERE T.FL_ATIVO = 'S';\n").encode("utf-8")

    projeto("bcev", "SENAI - Painel de Evasao Escolar (ficticio)", {
        "01 Gestão do Projeto": {"": [("Cronograma.md", md("Cronograma", "Marcos fictícios do projeto de evasão escolar." + rev), r if r >= 3 else 1, None)],
                                 "Aprovações e Decisões": [("Ata_de_abertura.pdf", pdf_sintetico(["Ata de abertura (FICTICIA)", "Projeto: evasao escolar"]), 1, None)]},
        "02 Estruturação do Projeto": {"Artefatos de Governança": [
            ("Documento_de_Escopo.docx", docx_sintetico(["Documento de escopo (FICTICIO) - evasao escolar", "RN01: considerar matriculas ativas no periodo.",
                                                         "RN02: evasao = matricula sem frequencia por 30 dias."] + ([f"Revisao {r}: RN03 incluida."] if r >= 3 else [])),
             r if r >= 3 else 1, None),
            ("Matriz_de_Requisitos.md", md("Matriz de requisitos", "| ID | Requisito |\n|---|---|\n| RF01 | Indicador de evasão por curso |\n| RF02 | Filtro por unidade |"), 1, None)]},
        "03 Carga e Cubo de Dados": {"Artefatos de Governança": [("Documentacao_Tecnica_Carga.docx", docx_sintetico(["Documentacao tecnica (FICTICIA)", "Destino: DW_DEMO.FAT_EVASAO"]), 1, None)],
                                     "Trabalho": [("vw_evasao.sql", sql("EVASAO"), 1, None), ("vw_frequencia.sql", sql("FREQUENCIA"), 1, None),
                                                  ("export_odi_evasao.xml", _ler("03_export_odi_dw_demo.xml"), 1, None)]
                                                 + ([("vw_evasao_por_curso.sql", sql("EVASAO_CURSO"), 1, None)] if r >= 3 else [])},
        "06 Homologação": {"": [("Evidencias_de_homologacao.csv", b"caso;resultado\nCT01;aprovado\nCT02;aprovado\n", 1, None),
                               ("Roteiro_de_homologacao.pdf", pdf_sintetico(["Roteiro de homologacao (FICTICIO)", "CT01: total de evadidos por curso"]), 1, None)]},
    })
    projeto("bcss", "SESI - Indicadores de Saude e Seguranca (ficticio)", {
        "01 Gestão do Projeto": {"": [("Contexto.md", md("Contexto", "Painel fictício de indicadores de saúde e segurança do trabalho."), 1, None),
                                     ("Apresentacao_kickoff.pptx", b"\x00\x01apresentacao-ficticia", 1, None)]},
        "02 Estruturação do Projeto": {"Artefatos de Governança": [("Documento_de_Escopo.pdf", pdf_sintetico(["Documento de escopo (FICTICIO)", "Indicadores: taxa de afastamento"]), 1, None)],
                                       "Trabalho": [("Levantamento_com_macro.docm", docx_sintetico(["Levantamento com macro (ficticio)"], macro=True), 1, None)]},
        "03 Carga e Cubo de Dados": {"Trabalho": [("vw_afastamentos.sql", sql("AFASTAMENTO"), 1, None), ("carga_completa.zip", b"", 1, 400 * 1024 * 1024)]},
        "05 Produto de Dados em Power BI": {"": [("Painel_SST.pbix", b"\x00\x01painel-ficticio", 1, None)]},
    })
    projeto("bcie", "IEL - Estagios e Bolsas (ficticio)", {
        "01 Gestão do Projeto": {"": [("Contexto.md", md("Contexto", "Projeto fictício recém-aberto: ainda sem artefatos técnicos."), 1, None)]},
    })
    projeto("bcfe", "QA Local - Painel Economico Regional (ficticio)", {
        "02 Estruturação do Projeto": {"Artefatos de Governança": [("Documento_de_Escopo.docx", docx_sintetico(["Escopo (FICTICIO) - painel economico", "Fonte: series publicas ficticias."]), 1, None)]},
        "03 Carga e Cubo de Dados": {"Trabalho": [("vw_indice_atividade.sql", sql("INDICE_ATIVIDADE"), 1, None), ("vw_emprego.sql", sql("EMPREGO"), 1, None)]},
        "07 Qualidade e Segurança dos Dados": {"": [("Checklist_QA.md", md("Checklist de QA", "- Conferir totais por município\n- Conferir chaves nulas"), 1, None)]},
    })
    projeto("bcci", "CIERGS - Cadastro de Associados (ficticio)", {
        "03 Carga e Cubo de Dados": {"Trabalho": [("vw_associados.sql", sql("ASSOCIADO"), 1, None)]},
        "09 Governança": {"": [("Dicionario_de_Dados.md", md("Dicionário de dados", "| Coluna | Descrição |\n|---|---|\n| ID_ASSOCIADO | Identificador |"), 1, None)]},
    })
    # --- hierarquia como a da biblioteca corporativa: entidade → área → pasta do projeto (conteúdo FICTÍCIO)
    t["bch5"] = pasta("bch5", "05 - QA Local", "", ["bch5g", "bch5c"])
    t["bch5g"] = pasta("bch5g", "09 - GESAD", "bch5", ["bcgt"])
    t["bch5c"] = pasta("bch5c", "03 - Controladoria (ficticio)", "bch5", ["bcp1"])
    # o mesmo nome de pasta em dois caminhos (a pesquisa precisa diferenciá-las pelo caminho)
    projeto("bcp1", "Painel de Indicadores (ficticio)", {
        "01 Gestão do Projeto": {"": [("Contexto.md", md("Contexto", "Painel fictício de indicadores da controladoria."), 1, None)]}}, pai="bch5c")
    projeto("bcgt", "GESAD - Produto de Dados - Transportes", {
        "01 Gestão do Projeto": {"": [("Contexto.md", md("Contexto", "Conteúdo fictício do simulador para a pasta do produto de dados de transportes."), 1, None)]},
        "02 Estruturação do Projeto": {"Artefatos de Governança": [
            ("Documento_de_Escopo.docx", docx_sintetico(["Documento de escopo (FICTICIO) - produto de dados de transportes",
                                                         "RN01: considerar apenas viagens concluidas.", "RN02: custo por quilometro = custo total / km rodado."]), 1, None)]},
        "03 Carga e Cubo de Dados": {"Trabalho": [("vw_viagens.sql", sql("VIAGEM"), 1, None), ("vw_custos_frota.sql", sql("CUSTO_FROTA"), 1, None)]},
        "06 Homologação": {"": [("Evidencias_de_homologacao.csv", b"caso;resultado\nCT01;aprovado\n", 1, None)]},
    }, pai="bch5g")
    t["bch2"] = pasta("bch2", "02 - SENAI", "", ["bch2e"])
    t["bch2e"] = pasta("bch2e", "04 - Educação Profissional (ficticio)", "bch2", ["bceg", "bcp2"])
    projeto("bcp2", "Painel de Indicadores (ficticio)", {
        "01 Gestão do Projeto": {"": [("Contexto.md", md("Contexto", "Painel fictício de indicadores da educação profissional."), 1, None)]}}, pai="bch2e")
    projeto("bceg", "SENAI - Painel de Egressos (ficticio)", {
        "01 Gestão do Projeto": {"": [("Contexto.md", md("Contexto", "Painel fictício de acompanhamento de egressos."), 1, None)]},
        "03 Carga e Cubo de Dados": {"Trabalho": [("vw_egressos.sql", sql("EGRESSO"), 1, None)]},
    }, pai="bch2e")
    return t


# ------------------------------------------------------------------ pasta FICTÍCIA do id 18574 (estrutura institucional)
CONTEXTO_IA = {   # 6 dos 8 arquivos (04_Riscos e 05_Fontes_e_Qualidade AUSENTES, para exercitar "incompleto")
    "00_LEIA-ME.md": "Atualizado em: 16/11/2026\n\n# Contexto para IA — projeto FICTÍCIO\n\n| Informação | Fonte oficial |\n|---|---|\n"
                     "| Tarefas, responsáveis e datas | JIRA (SINTM) |\n| Escopo e requisitos | 02 Estruturação do Projeto |\n",
    "01_Contexto.md": "Atualizado em: 16/11/2026\n\n## Objetivo\nPainel FICTÍCIO de matrículas para testes da plataforma.\n\n"
                      "## Escopo\n- Carga da fato de matrículas (fictícia)\n- Modelo semântico e painel gerencial\n\n"
                      "## Fora de escopo\n- Informações financeiras detalhadas\n\n## Stakeholders\n| Área | Papel |\n|---|---|\n"
                      "| Área de negócio (fictícia) | Solicitante |\n",
    "02_Decisoes.md": "Atualizado em: 16/11/2026\n\n## DEC-001 — Escopo aprovado\n- Data: 15/09/2026\n"
                      "- Decisão: aprovar o escopo da fase 2 (fictício).\n- Fonte: Ata de 15/09/2026 (fictícia)\n\n"
                      "## DEC-002 — Replanejamento da Carga\n- Data: 10/11/2026\n- Decisão: Data Final Ajustada da Carga para "
                      "30/11/2026 (Motivo do Ajuste: Local).\n- Fonte: Jira SINTM-20\n",
    "03_Pendencias.md": "Atualizado em: 16/11/2026\n\n| ID | Descrição | Responsável | Situação | Card Jira |\n|---|---|---|---|---|\n"
                        "| PEN-001 | Confirmar regra de matrículas EJA (fictício) | Aguardando retorno da área de negócio | Aberto | SINTM-3 |\n"
                        "| PEN-002 | Liberar acesso à origem (fictício) | Local | Concluído | SINTM-21 |\n",
    "06_Linha_do_Tempo.md": "Atualizado em: 16/11/2026\n\n- 15/09/2026 — Escopo aprovado (Fonte: Ata de 15/09/2026, fictícia)\n"
                            "- 10/11/2026 — Prazo da Carga ajustado (Fonte: Jira SINTM-20)\n",
    "99_Resumo_Executivo.md": "Atualizado em: 16/11/2026\n\n# Resumo executivo (FICTÍCIO)\n\nEstruturação concluída; Carga e Cubo "
                              "em execução com prazo ajustado (DEC-002). Pendência crítica: PEN-001 (regra EJA).\n",
}


def _pasta_matriculas(pasta, arq) -> dict:
    t = {"mat": pasta("mat", "SESI - Matriculas Fase 2 (ficticio)", "",
                      ["g01", "g02", "g03", "g04", "g05", "g06", "g07", "g08", "g09"])}
    nomes = {"g01": "01 Gestão do Projeto", "g02": "02 Estruturação do Projeto", "g03": "03 Carga e Cubo de Dados",
             "g04": "04 Modelo Semântico em Power BI", "g05": "05 Produto de Dados em Power BI", "g06": "06 Homologação",
             "g07": "07 Qualidade e Segurança dos Dados", "g08": "08 Implantação em Produção", "g09": "09 Governança"}
    filhos = {"g01": ["g01c", "g01a", "x01"], "g02": ["g02a", "g02t"], "g03": ["g03a", "g03t"]}
    for k, n in nomes.items():
        t[k] = pasta(k, n, "mat", filhos.get(k, []))
    t["g01c"] = pasta("g01c", "Contexto para IA", "g01", [f"c{n:02d}" for n in range(len(CONTEXTO_IA))])
    for n, (nome, texto) in enumerate(CONTEXTO_IA.items()):
        t[f"c{n:02d}"] = arq(f"c{n:02d}", nome, texto.encode("utf-8"), "g01c")
    t["g01a"] = pasta("g01a", "Aprovações e Decisões", "g01", ["x02"])
    t["x01"] = arq("x01", "Cronograma_ficticio.md", b"# Cronograma (FICTICIO)\n\nVer datas no JIRA.\n", "g01")
    t["x02"] = arq("x02", "Ata_aprovacao_escopo.pdf", pdf_sintetico(["Ata de aprovacao do escopo (FICTICIA)", "15/09/2026"]), "g01a")
    t["g02a"] = pasta("g02a", "Artefatos de Governança", "g02", ["x03"])
    t["g02t"] = pasta("g02t", "Trabalho", "g02", ["x04"])
    t["x03"] = arq("x03", "Documento_de_Escopo.docx", docx_sintetico(["Documento de escopo (FICTICIO)",
                                                                     "RN01: considerar apenas matriculas ativas."]), "g02a")
    t["x04"] = arq("x04", "Prototipo_painel.md", b"# Prototipo (FICTICIO)\n", "g02t")
    t["g03a"] = pasta("g03a", "Artefatos de Governança", "g03", ["x05"])
    t["g03t"] = pasta("g03t", "Trabalho", "g03", ["x06"])
    t["x05"] = arq("x05", "Documentacao_Tecnica_Carga.docx", docx_sintetico(["Documentacao tecnica da carga (FICTICIA)",
                                                                            "Destino: DW_DEMO.FAT_MATRICULA"]), "g03a")
    t["x06"] = arq("x06", "prc_carga_fato_matricula.sql", _ler("02_prc_carga_matricula.sql"), "g03t")
    return t


def caminho(itens: dict, item_id: str) -> str:
    """Caminho relativo à biblioteca ('Pasta/Sub/arquivo')."""
    partes, atual = [], itens.get(item_id)
    while atual:
        partes.append(atual["name"])
        atual = itens.get(atual["pai"]) if atual["pai"] else None
    return "/".join(reversed(partes))


def _drive_item(itens: dict, it: dict) -> dict:
    rel = caminho(itens, it["id"])
    pai_rel = rel.rsplit("/", 1)[0] if "/" in rel else ""
    base = {"id": it["id"], "name": it["name"],
            "parentReference": {"driveId": it["drive"], "id": it["pai"] or "root",
                                "path": f"/drives/{it['drive']}/root:" + (f"/{pai_rel}" if pai_rel else "")},
            "webUrl": f"{DRIVES[it['drive']]}/{rel}",
            "lastModifiedDateTime": "2026-11-1%dT10:00:00Z" % (1 + it.get("etag", 1))}
    if "filhos" in it:
        base["folder"] = {"childCount": len(it["filhos"] or [])}
        base["eTag"] = f'"{{{it["id"]}}},1"'
    else:
        tam = it["tamanho"] if it.get("tamanho") else len(it["conteudo"])
        # hash informado pela origem (como o quickXorHash do Graph): aqui, um resumo sintético do conteúdo
        resumo = base64.b64encode(hashlib.sha1(it["conteudo"] or it["name"].encode()).digest()).decode()
        base.update({"file": {"mimeType": "application/octet-stream", "hashes": {"quickXorHash": resumo}}, "size": tam,
                     "eTag": f'"{{{it["id"].upper()}-0000}},{it["etag"]}"', "cTag": f'"c:{{{it["id"].upper()}}},{it["etag"]}"'})
    return base


def _raiz_biblioteca(itens: dict, drive: str) -> dict:
    """Raiz da biblioteca como o Graph a devolve: faceta ``root``, sem ``parentReference.path``."""
    return {"id": "root", "name": DRIVES[drive].rsplit("/", 1)[-1], "root": {},
            "folder": {"childCount": sum(1 for x in itens.values() if not x["pai"] and x["drive"] == drive)},
            "parentReference": {"driveId": drive}, "webUrl": DRIVES[drive]}


def _json(d, status=200):
    return httpx.Response(status, content=json.dumps(d).encode(), headers={"Content-Type": "application/json"})


def _decodificar(share: str) -> str:
    s = share[2:]
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4)).decode()


def _canon(url: str) -> str:
    return unquote(url.split("?", 1)[0]).rstrip("/").casefold()


def url_web(item_id: str) -> str:
    itens = arvore()
    return f"{DRIVES[itens[item_id]['drive']]}/{caminho(itens, item_id)}"


def url_codificada(url: str) -> str:
    """Forma percent-encoded (como o SharePoint exibe) — usada nos links da descrição do JIRA simulado."""
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}{quote(p.path)}"


def _responder(req: httpx.Request) -> httpx.Response:
    GRAPH_RECEBIDAS.append((req.method, req.url.path))
    del GRAPH_RECEBIDAS[:-500]
    if req.method != "GET":
        return httpx.Response(405)
    u = urlsplit(str(req.url))
    partes = [unquote(x) for x in u.path.split("/") if x]
    itens = arvore()
    if u.hostname == HOST_SITE and partes[:1] == ["download"]:
        it = itens.get(partes[1])
        return httpx.Response(200, content=it["conteudo"]) if it else httpx.Response(404)
    if partes[:2] == ["v1.0", "sites"]:
        return _json({"id": "site-simulado", "displayName": "local-documentacao (simulado)", "webUrl": SITE})
    if partes[:2] == ["v1.0", "shares"] and partes[-1] == "driveItem":
        alvo = _canon(_decodificar(partes[2]))
        for d, biblioteca in DRIVES.items():          # raiz da biblioteca: identidade da biblioteca (driveId) no Graph
            if _canon(biblioteca) == alvo:
                return _json(_raiz_biblioteca(itens, d))
        for it in itens.values():
            if _canon(f"{DRIVES[it['drive']]}/{caminho(itens, it['id'])}") == alvo:
                if it.get("negar_resolucao"):
                    return _json({"error": {"code": "accessDenied"}}, 403)
                return _json(_drive_item(itens, it))
        return _json({"error": {"code": "itemNotFound"}}, 404)
    if partes[:2] == ["v1.0", "drives"] and len(partes) >= 5:
        drive, item_id = partes[2], partes[4]
        if item_id == "root" and drive in DRIVES:      # MVP 1.1: raiz da biblioteca (navegação um nível por vez)
            if partes[-1] == "children":
                return _json({"value": [_drive_item(itens, x) for x in itens.values() if not x["pai"] and x["drive"] == drive]})
            if partes[-1] == "content":
                return _json({"error": {"code": "notSupported"}}, 400)
            return _json(_raiz_biblioteca(itens, drive))
        it = itens.get(item_id)
        if not it or it["drive"] != drive:
            return _json({"error": {"code": "itemNotFound"}}, 404)
        if partes[-1] == "children":
            if it.get("filhos") is None:
                return _json({"error": {"code": "accessDenied"}}, 403)
            filhos = [_drive_item(itens, itens[f]) for f in it["filhos"] if f in itens]
            pagina = int(req.url.params.get("pagina", "1"))
            if item_id == "raiz":   # força duas páginas
                if pagina == 1:
                    return _json({"value": filhos[:4], "@odata.nextLink":
                                  f"https://{HOST_GRAPH}/v1.0/drives/{DRIVE}/items/raiz/children?pagina=2"})
                return _json({"value": filhos[4:]})
            return _json({"value": filhos})
        if partes[-1] == "content":
            return httpx.Response(302, headers={"Location": f"https://{HOST_SITE}/download/{item_id}?tempauth=simulado"})
        if it.get("negar_resolucao"):
            return _json({"error": {"code": "accessDenied"}}, 403)
        return _json(_drive_item(itens, it))
    return _json({"error": {"code": "naoSimulado"}}, 404)


def transporte() -> httpx.MockTransport:
    return httpx.MockTransport(_responder)
