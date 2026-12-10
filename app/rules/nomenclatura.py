"""Padrão de Nomenclatura · ODI e Oracle — proposta v0.1 (14/11/2026), Equipe Engenharia de Dados — Local.

Implementa o tipo de verificação `nomenclatura_padrao`: cada regra do catálogo aponta um `criterio`
deste módulo. Princípios (ver ARQUITETURA.md, seção 5):

- A fonte normativa é só o documento acima (FONTE). Exemplos do documento são evidência; nada aqui
  cria convenção nova. Pontos ambíguos ficam em PENDENCIAS, com o texto original, e são avaliados
  apenas parcialmente (estado `indeterminado`), nunca resolvidos por suposição.
- O documento vale para objetos NOVOS no ODI e nos schemas DDA_BI, DDA_BIDW, DDA_IIF e DDA_SSBI.
  A novidade e a função dos objetos vêm de evidência: declaração de escopo (`nomenclatura_qa` em um
  YAML/JSON do projeto), data de criação do ODI com data de corte declarada, ou metadados do DDL/XML.
  Sem evidência, a aplicabilidade é `indeterminado` — nunca divergência presumida.
- Cada objeto avaliado termina em um de quatro estados: conforme, divergente, inaplicavel, indeterminado.
"""
from __future__ import annotations

import re
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import date

import yaml

FONTE = {
    "id": "PNOM-0.1",
    "documento": "Padrão de Nomenclatura · ODI e Oracle — Proposta de padrão de nomes para objetos novos",
    "versao": "0.1 · 14/11/2026",
    "autoria": "Equipe Engenharia de Dados — Local",
    "arquivo": "Padrao_Nomenclatura_Proposta.docx",
    "sha256": "4C5DFE5C05269DF51908F662C23BC8B3E7DE80BC4AEAE09F91EF86BFB71DF448",
}
ESCOPO_SCHEMAS = ("DDA_BI", "DDA_BIDW", "DDA_IIF", "DDA_SSBI")
CHAVE_DECLARACAO = "nomenclatura_qa"

# Pendências: texto original do documento (ou dos exemplos) + decisão necessária. Não são regras.
PENDENCIAS: dict[str, dict] = {
    "PEND-01": {"ref": "Seção 10, item 1", "texto_original": "O que significa o sufixo _S nas tabelas ODS (ex.: ODS_FCFO_S)? São 68 tabelas criadas em nov/2022, com as mesmas colunas da ODS base e sem uso em mapping, procedure ODI ou PL/SQL. Até a confirmação, não criar tabelas novas com _S.",
                "decisao": "Significado do sufixo _S. Até lá vale só a restrição provisória para ODS novas (ORA-NOM-012)."},
    "PEND-02": {"ref": "Seções 4 e 10, item 2", "texto_original": "Tabelas de API externa vão para o ODS (ODS_<SISTEMA>_<NOME>, como proposto) ou para o DDA_IIF? A confirmar com a infraestrutura.",
                "decisao": "Localização (ODS ou DDA_IIF) das tabelas de API externa. O formato ODS_<SISTEMA>_<NOME> é avaliado; o schema não."},
    "PEND-03": {"ref": "Seções 3 e 5", "texto_original": "Dimensão: D<ABREVIAÇÃO> (DCR, DUORG...). Chave estrangeira na fato: D<SIGLA>_ID (DCR_ID, DUORG_ID, DEMP_ID).",
                "decisao": "Em D<SIGLA>_ID, <SIGLA> é a abreviação sem o D? Os exemplos usam DCR_ID, não DDCR_ID."},
    "PEND-04": {"ref": "Seções 3 e 6", "texto_original": "Fato: F<ABREVIAÇÃO> (FRH, FRAZ, FFIN). Foreign key: F<SIGLA FATO>_<SIGLA DIM>_FK (FFIN_DCR_FK).",
                "decisao": "Significado de F<SIGLA FATO> quando a sigla da fato já começa com F."},
    "PEND-05": {"ref": "Seção 6", "texto_original": "Foreign key: F<SIGLA FATO>_<SIGLA DIM>_FK — exemplos FFIN_DCR_FK, FRAZ_DCLIPF_ID_FK.",
                "decisao": "FRAZ_DCLIPF_ID_FK (com _ID) é exceção, erro de exemplo ou alternativa permitida?"},
    "PEND-06": {"ref": "Seção 9", "texto_original": "Mapping de DW: MAP_<DIM ou FAT>_<TABELA DE DESTINO> — exemplo MAP_DIM_GESAD_VEICULO.",
                "decisao": "O padrão é MAP_<NOME COMPLETO DA TABELA> ou outro recorte? A leitura literal duplicaria DIM."},
    "PEND-07": {"ref": "Seção 4", "texto_original": "Integração entre sistemas (DDA_IIF): IIF_<SISTEMA>_<NOME>_IN / _OUT — exemplos IIF_LG_CCT_OUT, IIF_SPESSOA_IN.",
                "decisao": "Algum componente pode ser omitido (IIF_SPESSOA_IN não separa sistema e nome) ou o exemplo está incompleto?"},
    "PEND-08": {"ref": "Seção 8", "texto_original": "Chaves e colunas técnicas ficam com o nome da tabela (ID, DCR_ID, DEMP_ID, DT_ID) / Nenhuma coluna técnica fica sem tradução (DCR_CODIGO_1 → CR Código 1).",
                "decisao": "Quais categorias permanecem técnicas e quais são traduzidas."},
    "PEND-09": {"ref": "Seção 8", "texto_original": "Usar Cód. — não usar Código (como prefixo), Cod., Cod / exemplo DCR_CODIGO_1 → CR Código 1.",
                "decisao": "Hierarquias têm exceção para 'Código' ou o exemplo precisa ser corrigido?"},
    "PEND-10": {"ref": "Seções 2, 7 e 8", "texto_original": "Letras maiúsculas, palavras separadas por _ / Variável PL/SQL v_<NOME> (v_msg), parâmetro p_<NOME> (p_tab) / Atributos: palavras com inicial maiúscula (Data de Lançamento, Descrição do Serviço).",
                "decisao": "Caixa exata do restante do identificador PL/SQL e das partículas/siglas nos nomes de negócio."},
    "PEND-11": {"ref": "Seções 3 e 8", "texto_original": "Siglas DUORG, DCR / Atributo de hierarquia leva a sigla da dimensão na frente: UO Nível 1, CR Cód. Estruturado Nível 2.",
                "decisao": "Cadastro ou mapeamento oficial entre siglas técnicas (DUORG, DCR) e de negócio (UO, CR)."},
    "PEND-12": {"ref": "Seção 8", "texto_original": "Na view de dimensão, a chave é ID (não DCR_ID) / Chaves e colunas técnicas ficam com o nome da tabela.",
                "decisao": "Precedência quando a chave de origem não se chama ID."},
    "PEND-13": {"ref": "Seções 4 e 5", "texto_original": "ODS (cópia da origem): ODS_<TABELA DA ORIGEM> / padrões de colunas da seção 5.",
                "decisao": "Os padrões de coluna valem também para as colunas das ODS (cópia fiel da origem)?"},
    "PEND-14": {"ref": "Seções 4 e 5", "texto_original": "ODS_<TABELA>_M: mesmas colunas da ODS, sem as de vigência / DT_INI_VIG, DT_FIM_VIG: vigência em dimensão com histórico.",
                "decisao": "Quais colunas de vigência saem da ODS delta. A comparação exige declaração das colunas de vigência."},
    "PEND-15": {"ref": "Seção 5", "texto_original": "DT_CARGA, DT_INI_VIG, DT_FIM_VIG, FLAG_ATUAL (uso) / Chave de data na fato: DT_ID; se houver mais de uma, DDT_<NOME>_ID.",
                "decisao": "Colunas de controle são obrigatórias ou só padronizadas quando presentes? Com várias chaves de data, todas viram DDT_<NOME>_ID ou uma permanece DT_ID?"},
    "PEND-16": {"ref": "Seções 3, 6 e 9", "texto_original": "Sigla curta e única / Índice <SIGLA>_<COLUNA>_I / Package ODI PKG_<CAMADA>_<NOME>.",
                "decisao": "Comprimento da sigla, domínio da unicidade, índices multicoluna, várias constraints do mesmo tipo e lista de camadas ODI."},
    "PEND-17": {"ref": "Seção 2", "texto_original": "Sem cópia, backup, teste, data ou nome de pessoa / Objeto temporário de desenvolvimento é apagado ao final.",
                "decisao": "Critério operacional para nomes de pessoa, datas e o 'final' do desenvolvimento; relação entre nomes de teste e temporários."},
    "PEND-18": {"ref": "Escopo (cabeçalho)", "texto_original": "Vale para: objetos novos em ODI e nos schemas DDA_BI, DDA_BIDW, DDA_IIF e DDA_SSBI. Objetos existentes não precisam ser renomeados.",
                "decisao": "Procedimento oficial para determinar que um objeto é novo. A plataforma usa declaração de escopo ou data de criação do ODI."},
}

FUNCOES_TABELA = {"dimensao", "fato", "ods", "ods_delta", "ods_api", "integracao", "temporaria", "auxiliar", "apoio_bi", "log"}
FUNCOES_COLUNA = {
    "chave_dimensao", "chave_estrangeira", "chave_data", "chave_natural", "codigo", "descricao", "nome", "data",
    "valor", "quantidade", "numero", "flag", "indicador", "carga", "vigencia_inicio", "vigencia_fim", "versao_atual",
}
# Seção 5: padrão documentado por função e variantes contrastadas na coluna "Base"
PADRAO_COLUNA = {
    "chave_natural": ("NK_", []), "codigo": ("COD_", ["CODIGO_"]), "descricao": ("DESC_", ["DESCRICAO_"]),
    "nome": ("NOME_", ["NM_"]), "data": ("DT_", ["DATA_"]), "valor": ("VALOR_", ["VL_"]),
    "quantidade": ("QTD_", ["QT_"]), "numero": ("NUM_", ["NR_"]), "flag": ("FLAG_", ["FL_"]), "indicador": ("IDC_", ["IND_"]),
}
CONTROLE = {"carga": ("DT_CARGA", ["DATA_CARGA"]), "vigencia_inicio": ("DT_INI_VIG", []),
            "vigencia_fim": ("DT_FIM_VIG", []), "versao_atual": ("FLAG_ATUAL", ["FL_ATUAL"])}
VOCABULARIO = [  # (usar, [não usar]) — seção 8
    ("Cód.", ["Cod.", "Cod"]), ("Número", ["Núm.", "Num.", "Nº"]), ("Quantidade", ["Qtd.", "Qtd", "Qtde"]),
    ("Descrição", ["Descricao", "Desc."]), ("Data", ["Dt."]), ("Valor", ["Vlr."]),
]
PARTICULAS_DOCUMENTADAS = {"de", "do"}  # presentes nos exemplos da seção 8


# ============================================================ declaração de escopo e metadados
@dataclass
class Declaracao:
    """Evidências fornecidas pelo projeto num YAML/JSON com a chave `nomenclatura_qa`."""
    fontes: list[str] = field(default_factory=list)
    schema_padrao: str = ""
    data_corte: date | None = None
    artefatos_novos: set[str] = field(default_factory=set)
    artefatos_existentes: set[str] = field(default_factory=set)   # arquivos só com alterações de objetos que já existiam
    objetos_novos: set[str] = field(default_factory=set)
    objetos_existentes: set[str] = field(default_factory=set)
    colunas_novas: set[str] = field(default_factory=set)        # TABELA.COLUNA
    colunas_existentes: set[str] = field(default_factory=set)
    objetos: dict[str, dict] = field(default_factory=dict)
    colunas: dict[str, str] = field(default_factory=dict)          # TABELA.COLUNA -> função
    colunas_vigencia: dict[str, list[str]] = field(default_factory=dict)
    siglas_cadastro: dict[str, str] = field(default_factory=dict)  # SIGLA -> TABELA
    cadastro_siglas_completo: bool = False
    ssbi: dict[str, dict] = field(default_factory=dict)
    erros: list[str] = field(default_factory=list)

    @property
    def vazia(self) -> bool:
        return not self.fontes

    def objeto(self, nome: str) -> dict:
        return self.objetos.get(_k(nome), {})

    def novidade(self, nome: str, artefato_nome: str = "") -> bool | None:
        k = _k(nome)
        if k in self.objetos_novos:
            return True
        if k in self.objetos_existentes:
            return False
        if artefato_nome and artefato_nome.lower() in self.artefatos_novos:
            return True
        if artefato_nome and artefato_nome.lower() in self.artefatos_existentes:
            return False
        return None


def _k(nome: str) -> str:
    return (nome or "").split(".")[-1].strip().strip('"').upper()


def _col(chave: str) -> str:
    tab, _, col = chave.rpartition(".")
    return f"{_k(tab)}.{_sem_aspas(col).upper()}"


def _sem_aspas(nome: str) -> str:
    return (nome or "").strip().strip('"')


def ler_declaracao(textos: list[tuple[str, str]]) -> Declaracao:
    """`textos`: [(nome do artefato, conteúdo)]. Junta todas as declarações encontradas."""
    d = Declaracao()
    for nome_art, texto in textos:
        try:
            dado = yaml.safe_load(texto)
        except yaml.YAMLError:
            continue
        if not isinstance(dado, dict) or not isinstance(dado.get(CHAVE_DECLARACAO), dict):
            continue
        n = dado[CHAVE_DECLARACAO]
        d.fontes.append(nome_art)
        esc = n.get("escopo") or {}
        d.schema_padrao = str(esc.get("schema_padrao") or d.schema_padrao or "").upper()
        if esc.get("data_corte_criacao"):
            try:
                v = esc["data_corte_criacao"]
                d.data_corte = v if isinstance(v, date) else date.fromisoformat(str(v)[:10])
            except ValueError:
                d.erros.append(f"{nome_art}: data_corte_criacao inválida ({esc['data_corte_criacao']})")
        d.artefatos_novos |= {str(a).lower() for a in esc.get("artefatos_novos") or []}
        d.artefatos_existentes |= {str(a).lower() for a in esc.get("artefatos_existentes") or []}
        ambos = sorted(d.artefatos_novos & d.artefatos_existentes)
        if ambos:   # declaração contraditória não vira evidência: o arquivo volta a "não declarado"
            d.erros.append(f"{nome_art}: arquivo(s) declarado(s) como novo e como existente ao mesmo tempo: {', '.join(ambos)}")
            d.artefatos_novos -= set(ambos)
            d.artefatos_existentes -= set(ambos)
        d.objetos_novos |= {_k(str(o)) for o in esc.get("objetos_novos") or []}
        d.objetos_existentes |= {_k(str(o)) for o in esc.get("objetos_existentes") or []}
        d.colunas_novas |= {_col(str(c)) for c in esc.get("colunas_novas") or []}
        d.colunas_existentes |= {_col(str(c)) for c in esc.get("colunas_existentes") or []}
        for nome, meta in (n.get("objetos") or {}).items():
            meta = dict(meta or {})
            if meta.get("funcao") and meta["funcao"] not in FUNCOES_TABELA:
                d.erros.append(f"{nome_art}: função de tabela desconhecida '{meta['funcao']}' em {nome}")
            if "novo" in meta:
                (d.objetos_novos if meta["novo"] else d.objetos_existentes).add(_k(str(nome)))
            d.objetos.setdefault(_k(str(nome)), {}).update(meta)
        for chave_col, func in (n.get("colunas") or {}).items():
            if func not in FUNCOES_COLUNA:
                d.erros.append(f"{nome_art}: função de coluna desconhecida '{func}' em {chave_col}")
                continue
            tab, _, col = str(chave_col).partition(".")
            d.colunas[f"{_k(tab)}.{_sem_aspas(col).upper()}"] = func
        for tab, cols in (n.get("colunas_vigencia") or {}).items():
            d.colunas_vigencia[_k(str(tab))] = [str(c).upper() for c in cols or []]
        cad = n.get("cadastro_siglas") or {}
        d.cadastro_siglas_completo = bool(cad.get("completo", d.cadastro_siglas_completo))
        for sig, tab in (cad.get("siglas") or {}).items():
            d.siglas_cadastro[str(sig).upper()] = _k(str(tab))
        for view, meta in (n.get("ssbi") or {}).items():
            d.ssbi[_k(str(view))] = meta or {}
    return d


MODELO_DECLARACAO = """# Declaração de escopo e metadados de nomenclatura — envie junto com o DDL/XML do projeto.
# Tudo é opcional. Sem declaração, as regras do Padrão de Nomenclatura (proposta v0.1) registram
# "aplicabilidade indeterminada" em vez de apontar divergência: o documento vale só para objetos NOVOS.
# Dados abaixo são fictícios.
nomenclatura_qa:
  escopo:
    schema_padrao: DDA_BIDW            # schema dos objetos sem schema no DDL
    data_corte_criacao: "2026-11-14"   # objetos ODI criados a partir desta data são tratados como novos
    artefatos_novos: [ddl_abastecimento.sql]   # todos os objetos destes arquivos são novos
    artefatos_existentes: [ajuste_dim_situacao.sql]   # arquivos só com alterações de objetos que já existiam
    objetos_novos: [FAT_GESAD_ABASTECIMENTO]
    objetos_existentes: [DIM_SITUAÇÃO]          # existentes não precisam ser renomeados
  objetos:
    DIM_GESAD_VEICULO: {funcao: dimensao, sigla: DVEIC}
    FAT_GESAD_ABASTECIMENTO: {funcao: fato, sigla: FABAST}
    ODS_CLIENTES_M: {funcao: ods_delta, base: ODS_CLIENTES}
    ODS_BYSAT_DESLOCAMENTO: {funcao: ods_api, sistema: BYSAT}
    IIF_LG_CCT_OUT: {funcao: integracao, sistema: LG}
    BI_SC7_TMP: {funcao: temporaria}
    DW_DVEIC_SEQ: {tabela: DIM_GESAD_VEICULO}          # tabela da sequence
    MAP_SGE_ALUNOS: {tipo_mapping: integracao, sistema: SGE}
    TB1: {temporario_desenvolvimento: true, desenvolvimento_encerrado: true, presente_no_inventario: true}
    LETICIA_TURMAS: {uso_pessoal: true}
  colunas:                         # função semântica (seção 5)
    FAT_GESAD_ABASTECIMENTO.VALOR_PAGO: valor
    FAT_GESAD_ABASTECIMENTO.QTD_LITROS: quantidade
    DIM_GESAD_VEICULO.NK_PLACA: chave_natural
    DIM_GESAD_VEICULO.DT_CARGA: carga
  colunas_vigencia:                # colunas de vigência da ODS base (comparação com a ODS delta)
    ODS_CLIENTES: [DT_INI_VIG, DT_FIM_VIG]
  cadastro_siglas:                 # siglas já atribuídas (inventário)
    completo: false                # true só se o cadastro cobre todas as tabelas
    siglas: {DCR: DIM_CENTROS_RESP, DUORG: DIM_UNIDADES_ORG}
  ssbi:
    SSBI_DIM_UNIDADES_ORG_VW:
      colunas:
        ID: {categoria: chave}
        "UO Nível 1": {categoria: hierarquia, sigla_negocio: UO}
      colunas_usadas: [ID, "UO Nível 1"]
      colunas_nao_usadas: []
"""


# ============================================================ objetos avaliáveis
@dataclass
class Item:
    tipo: str
    nome: str
    tecnologia: str            # oracle | odi
    artefato_id: int | None = None
    artefato_nome: str = ""
    linha: int | None = None
    esquema: str = ""
    tabela: str = ""           # dona (coluna, constraint, índice)
    dados: dict = field(default_factory=dict)

    @property
    def rotulo(self) -> str:
        return f"{self.tabela}.{self.nome}" if self.tabela and self.tipo in ("COLUMN", "CONSTRAINT", "VIEW_COLUMN") else self.nome


@dataclass
class Resultado:
    item: Item
    estado: str                # conforme | divergente | inaplicavel | indeterminado
    evidencia: str = ""
    motivo: str = ""           # por que inaplicável / indeterminado
    requer: str = ""
    pendencias: list[str] = field(default_factory=list)
    parcial: str = ""          # alcance limitado da conclusão


@dataclass
class Contexto:
    catalogo: object
    declaracao: Declaracao
    documentais: list[Item] = field(default_factory=list)   # nomes citados em documentos (sem DDL/XML)

    def nome_art(self, aid) -> str:
        a = getattr(self.catalogo, "artefatos", {}).get(aid) if aid is not None else None
        return a.nome_original if a else ""


def itens_tecnicos(ctx: Contexto) -> list[Item]:
    cat = ctx.catalogo
    out: list[Item] = []
    if cat is None:
        return out
    for t in cat.tabelas.values():
        base = dict(artefato_id=t["artefato_id"], artefato_nome=ctx.nome_art(t["artefato_id"]), linha=t["linha"], esquema=t.get("esquema") or "")
        out.append(Item("TABLE", t["nome"], "oracle", dados={"colunas": t["colunas"], "constraints": t["constraints"],
                                                               "detalhes": t.get("detalhes", {})}, **base))
        for c in t["colunas"].values():
            out.append(Item("COLUMN", c["nome"], "oracle", tabela=t["nome"], dados={"coluna": c}, **base))
        for c in t["constraints"]:
            b2 = {**base, "artefato_id": c.get("artefato_id", t["artefato_id"]), "linha": c.get("linha", t["linha"])}
            out.append(Item("CONSTRAINT", c.get("nome") or "", "oracle", tabela=t["nome"], dados={"constraint": c}, **b2))
    for col, tipo in ((cat.views, None), (cat.indices, "INDEX"), (cat.sequencias, "SEQUENCE"), (cat.programas, None)):
        for o in col.values():
            if o["tipo"] == "ANONYMOUS BLOCK":
                continue
            base = dict(artefato_id=o["artefato_id"], artefato_nome=ctx.nome_art(o["artefato_id"]), linha=o["linha"], esquema=o.get("esquema") or "")
            out.append(Item(tipo or o["tipo"], o["nome"], "oracle", tabela=(o.get("detalhes") or {}).get("tabela", ""),
                            dados={"detalhes": o.get("detalhes") or {}}, **base))
            for dcl in (o.get("detalhes") or {}).get("declaracoes", []):
                out.append(Item("PLSQL_" + dcl["tipo"].upper(), dcl["nome"], "oracle", artefato_id=o["artefato_id"],
                                artefato_nome=base["artefato_nome"], linha=dcl.get("linha"), esquema=base["esquema"],
                                tabela=o["nome"], dados={"programa": o["nome"]}))
    for tipo, grupo in cat.odi.items():
        for o in grupo.values():
            out.append(Item(tipo, o["nome"], "odi", artefato_id=o["artefato_id"], artefato_nome=ctx.nome_art(o["artefato_id"]),
                            linha=o.get("linha"), dados={"detalhes": o.get("detalhes") or {}}))
    return out


def novidade_item(it: Item, d: Declaracao) -> bool | None:
    """Objeto novo? Coluna, constraint e declarações PL/SQL herdam do objeto dono, salvo declaração própria.
    Alterar um objeto existente não o torna novo: só a declaração explícita da parte nova conta."""
    if it.tipo == "COLUMN":
        k = f"{_k(it.tabela)}.{it.nome.upper()}"
        if k in d.colunas_novas:
            return True
        if k in d.colunas_existentes:
            return False
        return d.novidade(it.tabela, it.artefato_nome)
    if it.tipo in ("CONSTRAINT", "PLSQL_VARIAVEL", "PLSQL_PARAMETRO", "VIEW_COLUMN"):
        proprio = d.novidade(it.nome) if it.tipo == "CONSTRAINT" and it.nome else None
        return proprio if proprio is not None else d.novidade(it.tabela, it.artefato_nome)
    return d.novidade(it.nome, it.artefato_nome)


def aplicabilidade(it: Item, ctx: Contexto) -> tuple[str, str]:
    """('aplicavel' | 'inaplicavel' | 'indeterminado', motivo)."""
    d = ctx.declaracao
    motivos = []
    estado = "aplicavel"
    if it.tecnologia == "oracle":
        dono = d.objeto(it.tabela) if it.tabela else {}
        esq = (it.esquema or d.objeto(it.nome).get("schema") or dono.get("schema") or d.schema_padrao or "").upper()
        if esq and esq not in ESCOPO_SCHEMAS:
            return "inaplicavel", f"schema {esq} fora do escopo do documento ({', '.join(ESCOPO_SCHEMAS)})"
        if not esq:
            estado, motivos = "indeterminado", ["schema não informado no DDL nem declarado (schema_padrao)"]
    novo = novidade_item(it, d)
    if novo is None and it.tecnologia == "odi" and d.data_corte:
        criado = str(it.dados.get("detalhes", {}).get("criado_em") or "")[:10]
        try:
            novo = date.fromisoformat(criado) >= d.data_corte if criado else None
        except ValueError:
            novo = None
    if novo is False:
        return "inaplicavel", "objeto existente: o documento não exige renomear objetos existentes"
    if novo is None:
        estado = "indeterminado"
        motivos.append("sem evidência de que o objeto é novo (declaração de escopo ou data de criação com data de corte)")
    return estado, "; ".join(motivos)


REQUER_ESCOPO = ("declaração de escopo (arquivo YAML/JSON com a chave nomenclatura_qa: escopo.objetos_novos, "
                 "escopo.artefatos_novos ou escopo.data_corte_criacao; schema_padrao para DDL sem schema)")


# ============================================================ critérios
def _r(it, estado, evidencia="", motivo="", requer="", pend=None, parcial=""):
    return Resultado(it, estado, evidencia, motivo, requer, list(pend or []), parcial)


def _funcao_tabela(nome: str, ctx: Contexto) -> str:
    return ctx.declaracao.objeto(nome).get("funcao", "")


def _sigla(nome: str, ctx: Contexto) -> str:
    return str(ctx.declaracao.objeto(nome).get("sigla") or "").upper()


RX_TECNICO = re.compile(r"^[A-Z0-9_]+$")


# KMs (em geral fornecidos pela Oracle) e datastores (espelho de tabelas, avaliadas como TABLE) ficam fora das regras gerais
FORA_REGRAS_GERAIS = {"VIEW_COLUMN", "PLSQL_VARIAVEL", "PLSQL_PARAMETRO", "ODI_KM", "ODI_DATASTORE"}


def c_geral_caixa(it: Item, ctx: Contexto, p: dict) -> Resultado | None:
    if it.tipo in FORA_REGRAS_GERAIS or not it.nome:
        return None  # contextos específicos (seções 7 e 8)
    n = it.nome
    prob = []
    if re.search(r"\s", n):
        prob.append("contém espaço")
    if any(ord(ch) > 127 for ch in n):
        prob.append("contém acento ou caractere não ASCII")
    if re.search(r"[a-z]", n):
        prob.append("contém letras minúsculas")
    if prob:
        return _r(it, "divergente", f"'{n}': " + ", ".join(prob) + ". Esperado: letras maiúsculas, palavras separadas por _, sem acento e sem espaço (seção 2).")
    if not RX_TECNICO.match(n):
        return _r(it, "indeterminado", f"'{n}' contém caractere não tratado pelo documento",
                  motivo="caractere especial não tratado pelo documento")
    return _r(it, "conforme", f"'{n}' em maiúsculas, separado por _")


RX_DATA_COPIA = re.compile(r"_(\d{8})$")


def _data_valida(s: str) -> bool:
    try:
        date(int(s[:4]), int(s[4:6]), int(s[6:]))
        return True
    except ValueError:
        return False


def c_geral_copia(it: Item, ctx: Contexto, p: dict) -> Resultado | None:
    if it.tipo in FORA_REGRAS_GERAIS | {"CONSTRAINT", "COLUMN"} or not it.nome:
        return None
    n = it.nome
    tokens = n.upper().split("_")
    achados = [t for t in tokens if t in ("BKP", "OLD", "TESTE")]
    if re.match(r"^c[óo]pia de\b", n, re.IGNORECASE):
        achados.append("Cópia de")
    m = RX_DATA_COPIA.search(n)
    if m and _data_valida(m.group(1)):
        achados.append(f"data {m.group(1)} no fim do nome")
    if ctx.declaracao.objeto(n).get("uso_pessoal"):
        achados.append("declarado como objeto de uso pessoal")
    if achados:
        return _r(it, "divergente", f"'{n}': " + ", ".join(achados) + " (seção 2: sem cópia, backup, teste, data ou nome de pessoa).")
    return _r(it, "conforme", f"'{n}': nenhuma marca de cópia, backup, teste ou data documentada",
              parcial="nomes de pessoa só são detectados por declaração (uso_pessoal)")


def c_temporario_ciclo(it: Item, ctx: Contexto, p: dict) -> Resultado | None:
    meta = ctx.declaracao.objeto(it.nome)
    if not meta.get("temporario_desenvolvimento"):
        return None
    if meta.get("desenvolvimento_encerrado") and meta.get("presente_no_inventario"):
        return _r(it, "divergente", f"{it.nome}: temporário de desenvolvimento declarado, desenvolvimento encerrado e objeto ainda presente no inventário. A plataforma não exclui objetos.")
    if meta.get("desenvolvimento_encerrado") and meta.get("presente_no_inventario") is False:
        return _r(it, "conforme", f"{it.nome}: desenvolvimento encerrado e objeto ausente do inventário declarado")
    return _r(it, "indeterminado", f"{it.nome}: temporário de desenvolvimento sem evidência de encerramento e de presença no inventário",
              motivo="sem evidência do encerramento do desenvolvimento", requer="desenvolvimento_encerrado e presente_no_inventario na declaração", pend=["PEND-17"])


def c_sigla(it: Item, ctx: Contexto, p: dict) -> Resultado | None:
    if it.tipo != "TABLE":
        return None
    f = _funcao_tabela(it.nome, ctx)
    if f not in ("dimensao", "fato"):
        return None
    s = _sigla(it.nome, ctx)
    if not s:
        return _r(it, "indeterminado", f"{it.nome}: {f} sem sigla declarada", motivo="sigla não informada",
                  requer="objetos.<TABELA>.sigla na declaração")
    letra = "D" if f == "dimensao" else "F"
    if not re.fullmatch(letra + r"[A-Z0-9]+", s):
        return _r(it, "divergente", f"{it.nome}: sigla {s} não segue {letra}<ABREVIAÇÃO> (seção 3)")
    outros = {t for sg, t in ctx.declaracao.siglas_cadastro.items() if sg == s and t != _k(it.nome)}
    outros |= {k for k, m in ctx.declaracao.objetos.items() if str(m.get("sigla") or "").upper() == s and k != _k(it.nome)}
    if outros:
        return _r(it, "divergente", f"{it.nome}: sigla {s} já atribuída a {', '.join(sorted(outros))} (colisão comprovada no cadastro)")
    if ctx.declaracao.cadastro_siglas_completo:
        return _r(it, "conforme", f"{it.nome}: sigla {s} no formato {letra}<ABREVIAÇÃO> e sem colisão no cadastro completo")
    return _r(it, "indeterminado", f"{it.nome}: sigla {s} no formato {letra}<ABREVIAÇÃO>; unicidade não certificada",
              motivo="cadastro de siglas incompleto: unicidade global não certificada", requer="cadastro_siglas completo", pend=["PEND-16"],
              parcial="formato conferido")


def c_tabela_funcao(it: Item, ctx: Contexto, p: dict) -> Resultado | None:
    if it.tipo != "TABLE":
        return None
    n, f = it.nome, _funcao_tabela(it.nome, ctx)
    meta = ctx.declaracao.objeto(n)
    if not f:
        return _r(it, "indeterminado", f"{n}: função da tabela não declarada", motivo="função da tabela não declarada",
                  requer="objetos.<TABELA>.funcao (dimensao, fato, ods, ods_delta, ods_api, integracao, temporaria, auxiliar, apoio_bi, log)")
    pend, parcial = [], ""
    if f == "dimensao":
        ok, esp = re.fullmatch(r"DIM_[A-Z0-9_]+", n), "DIM_<NOME> ou DIM_<ASSUNTO>_<NOME>"
    elif f == "fato":
        ok, esp = re.fullmatch(r"FAT_[A-Z0-9_]+", n), "FAT_<NOME> ou FAT_<ASSUNTO>_<NOME>"
    elif f == "ods":
        ok, esp = re.fullmatch(r"ODS_[A-Z0-9_]+", n), "ODS_<TABELA DA ORIGEM> ou ODS_<SISTEMA>_<TABELA>"
    elif f == "ods_delta":
        return None  # avaliado em ORA-NOM-014 (mesma convenção, sem duplicar)
    elif f == "ods_api":
        sist = str(meta.get("sistema") or "").upper()
        ok = re.fullmatch(rf"ODS_{re.escape(sist)}_[A-Z0-9_]+", n) if sist else re.fullmatch(r"ODS_[A-Z0-9]+_[A-Z0-9_]+", n)
        esp, pend = "ODS_<SISTEMA>_<NOME>", ["PEND-02"]
        if ok and not sist:
            return _r(it, "indeterminado", f"{n}: formato ODS_<SISTEMA>_<NOME> sem sistema declarado", motivo="sistema não declarado",
                      requer="objetos.<TABELA>.sistema", pend=pend, parcial="estrutura conferida; localização ODS/DDA_IIF pendente")
        parcial = "localização ODS ou DDA_IIF pendente de confirmação"
    elif f == "integracao":
        esp, pend = "IIF_<SISTEMA>_<NOME>_IN / _OUT", ["PEND-07"]
        if not re.fullmatch(r"IIF_[A-Z0-9_]+_(IN|OUT)", n):
            return _r(it, "divergente", f"{n}: integração deve seguir {esp}", pend=pend)
        sist = str(meta.get("sistema") or "").upper()
        miolo = n[4:].rsplit("_", 1)[0]
        if sist and not miolo.startswith(sist + "_"):
            if miolo == sist:
                return _r(it, "indeterminado", f"{n}: sem componente <NOME> após o sistema {sist}", motivo="omissão de componente pendente", pend=pend)
            return _r(it, "divergente", f"{n}: sistema declarado {sist} não aparece em IIF_<SISTEMA>_...", pend=pend)
        if "_" not in miolo:
            return _r(it, "indeterminado", f"{n}: não separa <SISTEMA> e <NOME> (como o exemplo IIF_SPESSOA_IN)",
                      motivo="obrigatoriedade dos componentes pendente", pend=pend, parcial="prefixo e sufixo conferidos")
        if it.esquema and it.esquema.upper() != "DDA_IIF":
            return _r(it, "divergente", f"{n}: integração entre sistemas fora do DDA_IIF (schema {it.esquema})", pend=pend)
        ok = True
    elif f == "temporaria":
        ok, esp = re.fullmatch(r"[A-Z0-9_]+_TMP", n), "<NOME>_TMP"
    elif f == "auxiliar":
        ok, esp = re.fullmatch(r"BI_[A-Z0-9_]+_AUX", n), "BI_<NOME>_AUX"
    elif f == "apoio_bi":
        ok, esp = re.fullmatch(r"BI_[A-Z0-9_]+", n), "BI_<NOME>"
    elif f == "log":
        ok, esp = re.fullmatch(r"LOG_[A-Z0-9_]+", n), "LOG_<NOME>"
    else:
        return _r(it, "indeterminado", f"{n}: função '{f}' não coberta pelo documento", motivo="função não coberta")
    if ok:
        return _r(it, "conforme", f"{n}: {f} segue {esp}", pend=pend, parcial=parcial)
    return _r(it, "divergente", f"{n}: {f} deveria seguir {esp} (seção 4)", pend=pend)


def c_ods_sufixo_s(it: Item, ctx: Contexto, p: dict) -> Resultado | None:
    if it.tipo != "TABLE":
        return None
    f = _funcao_tabela(it.nome, ctx)
    if not (f.startswith("ods") or (not f and it.nome.upper().startswith("ODS_"))):
        return None
    if it.nome.upper().endswith("_S"):
        return _r(it, "divergente", f"{it.nome}: ODS nova com sufixo _S. Orientação provisória: não criar até a confirmação do significado.", pend=["PEND-01"])
    return _r(it, "conforme", f"{it.nome}: ODS sem sufixo _S", pend=["PEND-01"])


def c_ods_delta(it: Item, ctx: Contexto, p: dict) -> Resultado | None:
    if it.tipo != "TABLE" or _funcao_tabela(it.nome, ctx) != "ods_delta":
        return None
    cat = ctx.catalogo
    n = it.nome.upper()
    meta = ctx.declaracao.objeto(n)
    base = _k(meta.get("base") or (n[:-2] if n.endswith("_M") else ""))
    partes, estado, motivos, requer = [], "conforme", [], []
    if not re.fullmatch(r"ODS_[A-Z0-9_]+_M", n) or (meta.get("base") and n != f"{base}_M"):
        return _r(it, "divergente", f"{n}: delta MINUS deve ser ODS_<TABELA>_M" + (f" (base declarada {base})" if meta.get("base") else "") + " (seção 4)")
    partes.append("nome ODS_<TABELA>_M conferido")
    # colunas
    tb = cat.tabelas.get(base) if cat else None
    if tb is None:
        estado, motivos, requer = "indeterminado", ["ODS base não enviada"], [f"DDL de {base}"]
    else:
        cols_m = set(it.dados["colunas"]); cols_b = set(tb["colunas"])
        sobra = sorted(cols_m - cols_b)
        if sobra:
            return _r(it, "divergente", f"{n}: colunas que não existem na ODS base {base}: {', '.join(sobra)}")
        faltam = sorted(cols_b - cols_m)
        vig = ctx.declaracao.colunas_vigencia.get(base)
        if faltam and vig is None:
            estado, motivos, requer = "indeterminado", [f"faltam {', '.join(faltam)} e não há declaração das colunas de vigência de {base}"], [f"colunas_vigencia.{base}"]
        elif faltam:
            nao_vig = [c for c in faltam if c not in vig]
            if nao_vig:
                return _r(it, "divergente", f"{n}: sem colunas da ODS base que não são de vigência: {', '.join(nao_vig)}", pend=["PEND-14"])
        if vig:
            presentes = [c for c in vig if c in cols_m]
            if presentes:
                return _r(it, "divergente", f"{n}: mantém colunas de vigência declaradas: {', '.join(presentes)}", pend=["PEND-14"])
        if estado == "conforme":
            partes.append(f"colunas iguais às de {base} sem as de vigência")
    # mapping
    maps = [m for m in (cat.odi.get("ODI_MAPPING", {}).values() if cat else []) if _k(m["detalhes"].get("alvo", "")) == n]
    if not (cat and cat.todos_odi()):
        estado = "indeterminado" if estado == "conforme" else estado
        motivos.append("export ODI não enviado"); requer.append(f"XML ODI com o mapping MAP_ODS_{base[4:]}_MINUS")
    elif not maps:
        estado = "indeterminado" if estado == "conforme" else estado
        motivos.append("nenhum mapping do export carrega a tabela")
    else:
        esperado = f"MAP_{base}_MINUS"
        errados = [m["nome"] for m in maps if m["nome"].upper() != esperado]
        if errados:
            return _r(it, "divergente", f"{n}: carregada por {', '.join(errados)}; esperado {esperado} (seções 4 e 9)")
        partes.append(f"carregada por {esperado}")
    if estado == "conforme":
        return _r(it, "conforme", f"{n}: " + "; ".join(partes))
    return _r(it, "indeterminado", f"{n}: " + "; ".join(partes), motivo="; ".join(motivos), requer="; ".join(requer),
              pend=["PEND-14"], parcial="; ".join(partes))


def _funcao_coluna(it: Item, ctx: Contexto) -> str:
    return ctx.declaracao.colunas.get(f"{_k(it.tabela)}.{it.nome.upper()}", "")


def _funcao_por_metadado(it: Item, ctx: Contexto) -> str:
    """Função comprovada por metadado do DDL (não pelo nome): FK -> chave_estrangeira; PK da dimensão -> chave_dimensao."""
    t = ctx.catalogo.tabelas.get(_k(it.tabela)) if ctx.catalogo else None
    if not t:
        return ""
    for c in t["constraints"]:
        if c["tipo"] == "FK" and c.get("colunas") == [it.nome]:
            return "chave_estrangeira"
        if c["tipo"] == "PK" and c.get("colunas") == [it.nome] and _funcao_tabela(it.tabela, ctx) == "dimensao":
            return "chave_dimensao"
    return ""


def c_coluna_funcao(it: Item, ctx: Contexto, p: dict) -> Resultado | None:
    if it.tipo != "COLUMN":
        return None
    f = _funcao_coluna(it, ctx)
    if f not in PADRAO_COLUNA:
        if f:
            return None  # chaves e controle: outras regras
        ft = _funcao_tabela(it.tabela, ctx)
        if ft.startswith("ods"):
            return _r(it, "indeterminado", f"{it.rotulo}: coluna de ODS", motivo="alcance dos padrões de coluna na ODS pendente", pend=["PEND-13"])
        return _r(it, "indeterminado", f"{it.rotulo}: função da coluna não declarada", motivo="função semântica da coluna não declarada",
                  requer="colunas.<TABELA>.<COLUNA> na declaração")
    if _funcao_tabela(it.tabela, ctx).startswith("ods"):
        return _r(it, "indeterminado", f"{it.rotulo}: {f} em ODS", motivo="alcance dos padrões de coluna na ODS pendente", pend=["PEND-13"])
    pref, variantes = PADRAO_COLUNA[f]
    n = it.nome.upper()
    if n.startswith(pref) and len(n) > len(pref):
        return _r(it, "conforme", f"{it.rotulo}: {f} com {pref}<NOME>")
    usada = next((v for v in variantes if n.startswith(v)), "")
    return _r(it, "divergente", f"{it.rotulo}: {f} deveria usar {pref}<NOME>" + (f" (usa a variante {usada})" if usada else "") + " (seção 5)")


def c_coluna_controle(it: Item, ctx: Contexto, p: dict) -> Resultado | None:
    if it.tipo != "COLUMN":
        return None
    f = _funcao_coluna(it, ctx)
    if f not in CONTROLE:
        return None
    nome, variantes = CONTROLE[f]
    if it.nome.upper() == nome:
        return _r(it, "conforme", f"{it.rotulo}: {nome}", parcial="obrigatoriedade de existência pendente", pend=["PEND-15"])
    return _r(it, "divergente", f"{it.rotulo}: coluna de controle '{f}' deveria se chamar {nome} (seção 5)", pend=["PEND-15"])


def c_chave_dimensao(it: Item, ctx: Contexto, p: dict) -> Resultado | None:
    if it.tipo != "TABLE" or _funcao_tabela(it.nome, ctx) != "dimensao":
        return None
    pk = [c for c in it.dados["constraints"] if c["tipo"] == "PK"]
    declaradas = [c for c, fn in ctx.declaracao.colunas.items() if fn == "chave_dimensao" and c.startswith(_k(it.nome) + ".")]
    cols = pk[0]["colunas"] if pk else [d.split(".", 1)[1] for d in declaradas]
    if not cols:
        return _r(it, "indeterminado", f"{it.nome}: chave da dimensão não identificada", motivo="sem PK no DDL nem coluna declarada como chave_dimensao")
    if cols == ["ID"]:
        return _r(it, "conforme", f"{it.nome}: chave ID")
    return _r(it, "divergente", f"{it.nome}: chave {', '.join(cols)}; o documento define ID (seção 5)")


def c_chave_fato(it: Item, ctx: Contexto, p: dict) -> Resultado | None:
    if it.tipo != "COLUMN" or _funcao_tabela(it.tabela, ctx) != "fato":
        return None
    f = _funcao_coluna(it, ctx) or _funcao_por_metadado(it, ctx)
    n = it.nome.upper()
    if f == "chave_estrangeira":
        t = ctx.catalogo.tabelas.get(_k(it.tabela)) if ctx.catalogo else None
        ref = next((c.get("ref_tabela", "") for c in (t["constraints"] if t else []) if c["tipo"] == "FK" and c.get("colunas") == [it.nome]), "")
        sigla = _sigla(ref, ctx) if ref else ""
        if not re.fullmatch(r"D[A-Z0-9]+_ID", n):
            return _r(it, "divergente", f"{it.rotulo}: chave estrangeira deveria seguir D<SIGLA>_ID (seção 5)", pend=["PEND-03"])
        if sigla and n == f"{sigla}_ID":
            return _r(it, "conforme", f"{it.rotulo}: igual a <sigla da dimensão>_ID ({sigla}), como nos exemplos DCR_ID e DUORG_ID",
                      pend=["PEND-03"], parcial="leitura literal de D<SIGLA> pendente")
        if sigla and n == f"D{sigla}_ID":
            return _r(it, "indeterminado", f"{it.rotulo}: duplica o D da sigla {sigla}", motivo="significado de <SIGLA> em D<SIGLA>_ID pendente", pend=["PEND-03"])
        if sigla:
            return _r(it, "divergente", f"{it.rotulo}: referencia {ref} (sigla {sigla}); esperado {sigla}_ID", pend=["PEND-03"])
        return _r(it, "indeterminado", f"{it.rotulo}: formato D<SIGLA>_ID conferido; sigla de {ref or 'dimensão referenciada'} não declarada",
                  motivo="sigla da dimensão referenciada não declarada", pend=["PEND-03"], parcial="formato conferido")
    if f == "chave_data":
        datas = [c for c, fn in ctx.declaracao.colunas.items() if fn == "chave_data" and c.startswith(_k(it.tabela) + ".")]
        if len(datas) <= 1:
            return (_r(it, "conforme", f"{it.rotulo}: chave de data única DT_ID") if n == "DT_ID"
                    else _r(it, "divergente", f"{it.rotulo}: chave de data única deveria ser DT_ID (seção 5)"))
        if n == "DT_ID" or re.fullmatch(r"DDT_[A-Z0-9_]+_ID", n):
            return _r(it, "indeterminado", f"{it.rotulo}: uma de {len(datas)} chaves de data", motivo="composição com várias chaves de data pendente",
                      pend=["PEND-15"], parcial="nome é DT_ID ou DDT_<NOME>_ID")
        return _r(it, "divergente", f"{it.rotulo}: com várias chaves de data, nem DT_ID nem DDT_<NOME>_ID (seção 5)", pend=["PEND-15"])
    return None


def _siglas_tabela(nome_tabela: str, ctx: Contexto) -> str:
    return _sigla(nome_tabela, ctx)


def c_constraint_nome(it: Item, ctx: Contexto, p: dict) -> Resultado | None:
    if it.tipo != "CONSTRAINT" or not it.nome:
        return None
    c = it.dados["constraint"]
    tipo = {"CHECK": "CK"}.get(c["tipo"], c["tipo"])
    if tipo == "FK":
        return None  # ORA-NOM-006
    n = it.nome.upper()
    suf = f"_{tipo}"
    if not n.endswith(suf):
        return _r(it, "divergente", f"{it.rotulo}: {tipo} deveria terminar em {suf} (seção 6)")
    sigla = _siglas_tabela(it.tabela, ctx)
    if tipo == "UK":
        t = ctx.catalogo.tabelas.get(_k(it.tabela)) if ctx.catalogo else None
        if t and sum(1 for x in t["constraints"] if x["tipo"] == "UK") > 1:
            return _r(it, "indeterminado", f"{it.rotulo}: sufixo _UK conferido", motivo="várias UKs na mesma tabela: caso não coberto", pend=["PEND-16"], parcial="sufixo conferido")
    if not sigla:
        return _r(it, "indeterminado", f"{it.rotulo}: sufixo {suf} conferido; sigla de {it.tabela} não declarada", motivo="sigla da tabela não declarada",
                  requer="objetos.<TABELA>.sigla", parcial="sufixo conferido")
    if tipo in ("PK", "UK"):
        esp = f"{sigla}{suf}"
    else:
        t = ctx.catalogo.tabelas.get(_k(it.tabela)) if ctx.catalogo else None
        cols = [cn for cn in (t["colunas"] if t else {}) if re.search(rf"\b{re.escape(cn)}\b", c.get("expressao", ""), re.IGNORECASE)]
        if len(cols) != 1:
            return _r(it, "indeterminado", f"{it.rotulo}: sufixo _CK conferido; coluna do check não identificada", motivo="coluna do CHECK não identificada", parcial="sufixo conferido")
        esp = f"{sigla}_{cols[0]}_CK"
    if n == esp:
        return _r(it, "conforme", f"{it.rotulo}: {esp}")
    return _r(it, "divergente", f"{it.rotulo}: esperado {esp} (seção 6)")


def c_fk_nome(it: Item, ctx: Contexto, p: dict) -> Resultado | None:
    if it.tipo != "CONSTRAINT" or not it.nome or it.dados["constraint"]["tipo"] != "FK":
        return None
    n = it.nome.upper()
    if not n.endswith("_FK"):
        return _r(it, "divergente", f"{it.rotulo}: foreign key deveria terminar em _FK (seção 6)", pend=["PEND-04", "PEND-05"])
    return _r(it, "indeterminado", f"{it.rotulo}: sufixo _FK conferido", motivo="composição F<SIGLA FATO>_<SIGLA DIM>_FK pendente (F duplicado e variante _ID)",
              pend=["PEND-04", "PEND-05"], parcial="sufixo conferido")


def c_constraint_explicita(it: Item, ctx: Contexto, p: dict) -> Resultado | None:
    if it.tipo != "CONSTRAINT":
        return None
    c = it.dados["constraint"]
    tipo = {"CHECK": "CK"}.get(c["tipo"], c["tipo"])
    if not it.nome:
        cols = ", ".join(c.get("colunas", [])) or c.get("expressao", "")[:40]
        return _r(it, "divergente", f"{it.tabela}: {tipo}({cols}) sem nome no DDL — o Oracle gera SYS_C... (seção 6)")
    if it.nome.upper().startswith("SYS_C"):
        return _r(it, "divergente", f"{it.rotulo}: nome no formato gerado pelo Oracle (SYS_C...), registrado no DDL/inventário")
    return _r(it, "conforme", f"{it.rotulo}: nome explícito")


def c_indice_nome(it: Item, ctx: Contexto, p: dict) -> Resultado | None:
    if it.tipo != "INDEX":
        return None
    n, det = it.nome.upper(), it.dados["detalhes"]
    if not n.endswith("_I"):
        return _r(it, "divergente", f"{n}: índice deveria terminar em _I (<SIGLA>_<COLUNA>_I, seção 6)")
    cols, tab = det.get("colunas", []), det.get("tabela", "")
    if len(cols) != 1:
        return _r(it, "indeterminado", f"{n}: sufixo _I conferido", motivo="índice multicoluna: composição não definida no documento", pend=["PEND-16"], parcial="sufixo conferido")
    sigla = _sigla(tab, ctx)
    if not sigla:
        return _r(it, "indeterminado", f"{n}: sufixo _I conferido; sigla de {tab or 'tabela'} não declarada", motivo="sigla da tabela não declarada",
                  requer="objetos.<TABELA>.sigla", parcial="sufixo conferido")
    esp = f"{sigla}_{cols[0]}_I"
    return _r(it, "conforme", f"{n}: {esp}") if n == esp else _r(it, "divergente", f"{n}: esperado {esp} (seção 6)")


def c_sequence_nome(it: Item, ctx: Contexto, p: dict) -> Resultado | None:
    if it.tipo != "SEQUENCE":
        return None
    n = it.nome.upper()
    tab = _k(ctx.declaracao.objeto(n).get("tabela", ""))
    if not tab:
        return _r(it, "indeterminado", f"{n}: tabela da sequence não informada", motivo="tabela da sequence não declarada",
                  requer="objetos.<SEQUENCE>.tabela na declaração")
    f = _funcao_tabela(tab, ctx)
    if f == "dimensao":
        sigla = _sigla(tab, ctx)
        if sigla:
            esp = f"DW_{sigla}_SEQ"
            return _r(it, "conforme", f"{n}: {esp}") if n == esp else _r(it, "divergente", f"{n}: esperado {esp} (seção 6)")
        if re.fullmatch(r"DW_[A-Z0-9_]+_SEQ", n):
            return _r(it, "indeterminado", f"{n}: formato DW_..._SEQ conferido; sigla de {tab} não declarada", motivo="sigla da tabela não declarada", parcial="formato conferido")
        return _r(it, "divergente", f"{n}: sequence de dimensão deveria seguir DW_<SIGLA>_SEQ (seção 6)")
    if f.startswith("ods"):
        esp = f"{tab}_SEQ"
        return _r(it, "conforme", f"{n}: {esp}") if n == esp else _r(it, "divergente", f"{n}: esperado {esp} (ODS_<TABELA>_SEQ, seção 6)")
    return _r(it, "inaplicavel", f"{n}: sequence de {f or 'tabela sem função declarada'}", motivo="o documento só define sequences de dimensão e de ODS")


def c_view_nome(it: Item, ctx: Contexto, p: dict) -> Resultado | None:
    if it.tipo != "VIEW":
        return None
    esq = (it.esquema or ctx.declaracao.objeto(it.nome).get("schema") or ctx.declaracao.schema_padrao).upper()
    if esq == "DDA_SSBI":
        return None  # ORA-NOM-013
    if not esq:
        return _r(it, "indeterminado", f"{it.nome}: schema da view não informado", motivo="schema não informado")
    n = it.nome.upper()
    return (_r(it, "conforme", f"{n}: <NOME>_VW") if re.fullmatch(r"[A-Z0-9_]+_VW", n)
            else _r(it, "divergente", f"{n}: views do {esq} terminam em _VW (seção 7)"))


def c_view_ssbi_nome(it: Item, ctx: Contexto, p: dict) -> Resultado | None:
    if it.tipo != "VIEW":
        return None
    esq = (it.esquema or ctx.declaracao.objeto(it.nome).get("schema") or ctx.declaracao.schema_padrao).upper()
    if esq != "DDA_SSBI":
        return None
    n = it.nome.upper()
    if "CLEANED" in n.split("_"):
        return _r(it, "divergente", f"{n}: view nova não leva CLEANED no nome (seção 8); as *_CLEANED_VW existentes são só referência para as colunas")
    if re.fullmatch(r"SSBI_(DIM|FAT)_[A-Z0-9_]+_VW", n):
        return _r(it, "conforme", f"{n}: SSBI_<DIM ou FAT>_<NOME>_VW")
    if re.fullmatch(r"SSBI_[A-Z0-9_]+_VW", n):
        return _r(it, "indeterminado", f"{n}: view de consumo que não é DIM nem FAT", motivo="caso sem enquadramento no documento")
    return _r(it, "divergente", f"{n}: views de consumo do DDA_SSBI seguem SSBI_<DIM ou FAT>_<NOME>_VW (seção 7)")


PROGRAMAS = {"PACKAGE": (r"BI_[A-Z0-9_]+_PCK", "BI_<ASSUNTO>_PCK"), "PACKAGE BODY": (r"BI_[A-Z0-9_]+_PCK", "BI_<ASSUNTO>_PCK"),
             "PROCEDURE": (r"[A-Z0-9_]+_PRC", "<NOME>_PRC"), "FUNCTION": (r"[A-Z0-9_]+_FNC", "<NOME>_FNC"),
             "TRIGGER": (r"[A-Z0-9_]+_TRG", "<NOME>_TRG")}


def c_programa_oracle(it: Item, ctx: Contexto, p: dict) -> Resultado | None:
    alvos = p.get("tipos") or list(PROGRAMAS)
    if it.tecnologia != "oracle" or it.tipo not in alvos:
        return None
    rx, esp = PROGRAMAS[it.tipo]
    n = it.nome.upper()
    return (_r(it, "conforme", f"{it.tipo} {n}: {esp}") if re.fullmatch(rx, n)
            else _r(it, "divergente", f"{it.tipo} {n}: no Oracle deveria seguir {esp} (seção 7)"))


def c_plsql_identificador(it: Item, ctx: Contexto, p: dict) -> Resultado | None:
    if it.tipo not in ("PLSQL_VARIAVEL", "PLSQL_PARAMETRO"):
        return None
    pref = "v_" if it.tipo == "PLSQL_VARIAVEL" else "p_"
    rot = f"{it.tabela}: {'variável' if pref == 'v_' else 'parâmetro'} {it.nome}"
    n = it.nome
    if not n.lower().startswith(pref):
        return _r(it, "divergente", f"{rot} deveria seguir {pref}<NOME> (seção 7)", pend=["PEND-10"])
    if n.startswith(pref) and n == n.lower():
        return _r(it, "conforme", f"{rot}: {pref}<NOME>, mesma grafia dos exemplos v_msg / p_tab", pend=["PEND-10"])
    return _r(it, "indeterminado", f"{rot}: prefixo {pref} conferido", motivo="caixa do identificador PL/SQL pendente", pend=["PEND-10"], parcial="prefixo conferido")


# ---------------------------------------------------------------- DDA_SSBI · colunas das views
def colunas_expostas(sql: str, declaradas: list[str] | None = None) -> list[dict]:
    """Colunas expostas por uma view: [{nome (grafia original, sem aspas), origem (coluna simples ou ''), expressao}]."""
    if declaradas:
        return [{"nome": _sem_aspas(c), "origem": "", "expressao": ""} for c in declaradas]
    s = re.sub(r"--[^\n]*", " ", sql or "")
    s = re.sub(r"/\*.*?\*/", " ", s, flags=re.S)
    m = re.search(r"\bSELECT\b", s, re.IGNORECASE)
    if not m:
        return []
    i, nivel, quote, ini, itens = m.end(), 0, "", m.end(), []
    while i < len(s):
        ch = s[i]
        if quote:
            if ch == quote:
                quote = ""
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "(":
            nivel += 1
        elif ch == ")":
            nivel -= 1
        elif nivel == 0 and ch == ",":
            itens.append(s[ini:i]); ini = i + 1
        elif nivel == 0 and re.match(r"FROM\b", s[i:i + 5], re.IGNORECASE) and (i == 0 or not (s[i - 1].isalnum() or s[i - 1] == "_")):
            break
        i += 1
    itens.append(s[ini:i])
    out = []
    for raw in itens:
        e = raw.strip()
        e = re.sub(r"^DISTINCT\s+", "", e, flags=re.IGNORECASE)
        if not e:
            continue
        ma = re.search(r'(?:\bAS\s+)?("[^"]+"|[A-Za-z][\w$#]*)\s*$', e, re.IGNORECASE)
        simples = re.fullmatch(r'(?:[A-Za-z][\w$#]*\.)?("[^"]+"|[A-Za-z][\w$#]*)', e)
        if simples:
            nome = simples.group(1)
            out.append({"nome": _sem_aspas(nome) if nome.startswith('"') else nome.upper(), "origem": _sem_aspas(nome).upper(), "expressao": e})
        elif ma and ma.start() > 0:
            nome = ma.group(1)
            expr = e[:ma.start()].strip()
            orig = re.fullmatch(r'(?:[A-Za-z][\w$#]*\.)?("[^"]+"|[A-Za-z][\w$#]*)', expr)
            out.append({"nome": _sem_aspas(nome) if nome.startswith('"') else nome.upper(),
                        "origem": _sem_aspas(orig.group(1)).upper() if orig else "", "expressao": expr})
        else:
            out.append({"nome": "", "origem": "", "expressao": e})
    return out


LIMITE_SQL_NO_CATALOGO = 4000   # analysis/sql_parser.py guarda, no catálogo de objetos, só o início do comando da view
MOTIVO_VIEW_INCOMPLETA = ("o código da view está disponível só em parte (o catálogo guarda os primeiros 4.000 caracteres e o texto integral "
                          "do arquivo não pôde ser lido): as colunas além desse trecho não foram avaliadas")
REQUER_VIEW_INTEGRAL = "arquivo SQL da view com o texto integral (reenviar o arquivo)"


def sql_integral_da_view(it: Item, ctx: Contexto) -> tuple[str, bool]:
    """(comando da view, está completo?). Quando o trecho guardado no catálogo bate no limite, o comando INTEGRAL é relido do
    texto do arquivo já guardado na ingestão, com o mesmo divisor de comandos da análise. Sem o texto, devolve o trecho e False —
    e nenhum critério de coluna pode concluir "conforme" sobre conteúdo incompleto."""
    sql = (it.dados.get("detalhes") or {}).get("sql", "") or ""
    if len(sql) < LIMITE_SQL_NO_CATALOGO:
        return sql, True
    art = getattr(ctx.catalogo, "artefatos", {}).get(it.artefato_id) if it.artefato_id is not None else None
    texto = (getattr(art, "texto_extraido", "") or "") if art is not None else ""
    if texto:
        from ..analysis.sql_lexer import dividir_comandos, limpar
        comandos = dividir_comandos(limpar(texto))
        pos = next((i for i, c in enumerate(comandos) if c.linha == it.linha), None)
        if pos is not None:
            completo = comandos[pos].original
            ultimo = pos == len(comandos) - 1
            # o texto guardado pode ter sido cortado no limite de ingestão: o último comando só vale se termina de fato
            if len(completo) >= len(sql) and (not ultimo or texto.rstrip().endswith((";", "/"))):
                return completo, True
    return sql, False


def itens_ssbi(ctx: Contexto) -> list[Item]:
    out = []
    for it in itens_tecnicos(ctx):
        if it.tipo != "VIEW":
            continue
        esq = (it.esquema or ctx.declaracao.objeto(it.nome).get("schema") or ctx.declaracao.schema_padrao).upper()
        if esq != "DDA_SSBI":
            continue
        det = it.dados["detalhes"]
        declaradas = det.get("colunas_declaradas")
        sql, completo = sql_integral_da_view(it, ctx)
        incompleta = not completo and not declaradas          # com a lista de colunas declarada no CREATE VIEW, nada falta
        base = dict(artefato_id=it.artefato_id, artefato_nome=it.artefato_nome, linha=it.linha, esquema=esq, tabela=it.nome)
        colunas = colunas_expostas(sql, declaradas)
        if incompleta and colunas:
            colunas = colunas[:-1]                            # a última coluna lida de um texto cortado pode estar truncada
        for col in colunas:
            out.append(Item("VIEW_COLUMN", col["nome"] or f"(expressão sem alias: {col['expressao'][:40]})", "oracle",
                            dados={"coluna": col, "view": it.nome, "view_incompleta": incompleta}, **base))
        if incompleta:                                        # registro explícito do que NÃO foi avaliado
            out.append(Item("VIEW_COLUMN", "(colunas além do trecho disponível)", "oracle",
                            dados={"coluna": {"nome": "", "origem": "", "expressao": ""}, "view": it.nome, "view_incompleta": True,
                                   "marcador_incompleto": True}, **base))
    return out


def _meta_ssbi_col(it: Item, ctx: Contexto) -> dict:
    v = ctx.declaracao.ssbi.get(_k(it.tabela), {})
    cols = v.get("colunas") or {}
    return dict(cols.get(it.nome) or cols.get(it.nome.upper()) or {})


def c_ssbi_colunas(it: Item, ctx: Contexto, p: dict) -> Resultado | None:
    if it.tipo != "VIEW_COLUMN":
        return None
    col, n = it.dados["coluna"], it.nome
    if not col["nome"]:
        return _r(it, "indeterminado", f"{it.tabela}: coluna exposta sem alias ({col['expressao'][:60]})", motivo="nome exposto pela view não identificável no SQL")
    meta = _meta_ssbi_col(it, ctx)
    cat_ = meta.get("categoria", "")
    dim_view = it.tabela.upper().startswith("SSBI_DIM_")
    if cat_ == "chave":
        origem = col.get("origem") or ""
        if dim_view and meta.get("chave_dimensao"):
            if n == "ID":
                return _r(it, "conforme", f"{it.rotulo}: chave da view de dimensão é ID")
            if origem and origem != "ID":
                return _r(it, "indeterminado", f"{it.rotulo}: chave de origem {origem} ≠ ID", motivo="precedência entre 'chave é ID' e 'mantém o nome da tabela' pendente", pend=["PEND-12"])
            return _r(it, "divergente", f"{it.rotulo}: na view de dimensão, a chave é ID (seção 8)", pend=["PEND-12"])
        if not origem:
            return _r(it, "indeterminado", f"{it.rotulo}: chave sem linhagem identificada", motivo="linhagem da coluna não identificada")
        return (_r(it, "conforme", f"{it.rotulo}: chave mantém o nome da tabela ({origem})") if n.upper() == origem
                else _r(it, "divergente", f"{it.rotulo}: chave deveria manter o nome da tabela ({origem}) (seção 8)"))
    if cat_ == "tecnica":
        return _r(it, "indeterminado", f"{it.rotulo}: coluna técnica", motivo="conflito entre manter o nome técnico e traduzir toda coluna técnica", pend=["PEND-08"])
    if not cat_ and RX_TECNICO.match(n):
        return _r(it, "indeterminado", f"{it.rotulo}: nome técnico sem categoria declarada", motivo="categoria da coluna (chave, técnica, atributo, medida) não declarada",
                  requer=f"ssbi.{it.tabela}.colunas.{n}.categoria")
    # atributo, medida, hierarquia ou nome de negócio sem categoria declarada
    probs, pend = [], []
    if "_" in n:
        probs.append("usa _ em vez de espaço")
    if re.search(r"\s{2,}", n) or n != n.strip():
        probs.append("espaços duplicados ou nas pontas")
    palavras = n.split()
    for i, w in enumerate(palavras):
        if w[0].isupper() or w[0].isdigit():
            continue
        if w in PARTICULAS_DOCUMENTADAS and i > 0:
            continue
        if w[0].islower() and i > 0 and len(w) <= 3:
            pend.append("PEND-10")  # partícula não documentada
            continue
        probs.append(f"'{w}' sem inicial maiúscula")
    if cat_ == "hierarquia":
        sb = str(meta.get("sigla_negocio") or "")
        if not sb:
            return _r(it, "indeterminado", f"{it.rotulo}: hierarquia sem sigla de negócio declarada", motivo="sigla de negócio da dimensão não declarada", pend=["PEND-11"])
        if not palavras or palavras[0] != sb:
            probs.append(f"atributo de hierarquia deveria começar pela sigla {sb}")
    if probs:
        return _r(it, "divergente", f"{it.rotulo}: " + "; ".join(probs) + " (seção 8)", pend=pend)
    if pend:
        return _r(it, "indeterminado", f"{it.rotulo}: partícula em minúscula não presente nos exemplos", motivo="caixa de partículas pendente", pend=pend)
    return _r(it, "conforme", f"{it.rotulo}: nome de negócio com iniciais maiúsculas separadas por espaço",
              parcial="acentuação correta não é verificável sem dicionário" if not cat_ else "")


def c_ssbi_vocabulario(it: Item, ctx: Contexto, p: dict) -> Resultado | None:
    if it.tipo != "VIEW_COLUMN" or not it.dados["coluna"]["nome"] or RX_TECNICO.match(it.nome):
        return None
    palavras = it.nome.split()
    for usar, proibidos in VOCABULARIO:
        for w in palavras:
            if w in proibidos or w.lower() in {x.lower() for x in proibidos}:
                return _r(it, "divergente", f"{it.rotulo}: '{w}' → usar '{usar}' (vocabulário, seção 8)")
    if palavras and palavras[0] == "Código":
        return _r(it, "divergente", f"{it.rotulo}: 'Código' como prefixo → usar 'Cód.' (seção 8)", pend=["PEND-09"])
    if "Código" in palavras[1:]:
        return _r(it, "indeterminado", f"{it.rotulo}: 'Código' depois da sigla (como no exemplo CR Código 1)", motivo="'Código' fora do início: exceção ou erro de exemplo pendente", pend=["PEND-09"])
    return _r(it, "conforme", f"{it.rotulo}: sem termos da lista 'não usar'")


def c_ssbi_uso(it: Item, ctx: Contexto, p: dict) -> Resultado | None:
    if it.tipo != "VIEW_COLUMN" or not it.dados["coluna"]["nome"]:
        return None
    v = ctx.declaracao.ssbi.get(_k(it.tabela), {})
    usadas = {str(x) for x in v.get("colunas_usadas") or []}
    nao = {str(x) for x in v.get("colunas_nao_usadas") or []}
    if it.nome in usadas:
        return _r(it, "conforme", f"{it.rotulo}: usada no relatório (evidência declarada)")
    if it.nome in nao:
        return _r(it, "divergente", f"{it.rotulo}: declarada como não usada no relatório (seção 8). A plataforma não remove colunas.")
    return _r(it, "indeterminado", f"{it.rotulo}: uso no relatório desconhecido", motivo="sem evidência de uso/linhagem do relatório",
              requer=f"ssbi.{it.tabela}.colunas_usadas / colunas_nao_usadas")


# ---------------------------------------------------------------- ODI
def c_odi_projeto(it, ctx, p):
    if it.tipo != "ODI_PROJECT":
        return None
    n = it.nome
    if re.fullmatch(r"PRJ_(BI|INTEGRACAO|REPLICACAO)_[A-Z0-9_]+", n):
        return _r(it, "conforme", f"{n}: PRJ_<BI, INTEGRACAO ou REPLICACAO>_<ASSUNTO>")
    m = re.fullmatch(r"PRJ_([A-Z0-9]+)(_[A-Z0-9_]+)?", n)
    if m and m.group(1) in ("BI", "INTEGRACAO", "REPLICACAO"):
        return _r(it, "divergente", f"{n}: falta <ASSUNTO> (seção 9)")
    return _r(it, "divergente", f"{n}: projeto deveria seguir PRJ_<BI, INTEGRACAO ou REPLICACAO>_<ASSUNTO> (seção 9)")


def c_odi_mapping(it, ctx, p):
    if it.tipo not in ("ODI_MAPPING", "ODI_INTERFACE"):
        return None
    n = it.nome
    meta = ctx.declaracao.objeto(n)
    alvo = _k(it.dados.get("detalhes", {}).get("alvo", ""))
    falvo = _funcao_tabela(alvo, ctx) if alvo else ""
    tipo = meta.get("tipo_mapping") or {"dimensao": "dw", "fato": "dw", "ods_delta": "delta", "integracao": "integracao"}.get(falvo, "")
    if not tipo and alvo and re.match(r"(DIM|FAT)_", alvo):
        tipo = "dw"  # camada do destino (metadado do mapping)
    if not tipo and alvo.endswith("_M") and alvo.startswith("ODS_"):
        tipo = "delta"
    if not n.startswith("MAP_"):
        return _r(it, "divergente", f"{n}: mappings documentados começam com MAP_ (seção 9)")
    if tipo == "delta":
        return _r(it, "inaplicavel", f"{n}: mapping do delta MINUS", motivo="avaliado em ORA-NOM-014 (mesma convenção, sem duplicar)")
    if tipo == "dw":
        camada = alvo.split("_", 1)[0] if alvo else ""
        if not camada:
            return _r(it, "indeterminado", f"{n}: mapping de DW sem destino identificado", motivo="destino do mapping não identificado", pend=["PEND-06"])
        if not n.startswith(f"MAP_{camada}_"):
            return _r(it, "divergente", f"{n}: destino {alvo}; esperado MAP_{camada}_... (seção 9)", pend=["PEND-06"])
        return _r(it, "indeterminado", f"{n}: MAP_{camada}_ conferido para o destino {alvo}", motivo="composição de <TABELA DE DESTINO> pendente (duplicaria DIM/FAT)",
                  pend=["PEND-06"], parcial="prefixo e camada conferidos")
    if tipo == "integracao":
        sist = str(meta.get("sistema") or "").upper()
        if sist:
            ok = re.fullmatch(rf"MAP_{re.escape(sist)}_[A-Z0-9_]+", n)
            return (_r(it, "conforme", f"{n}: MAP_<SISTEMA>_<NOME> com sistema {sist}") if ok
                    else _r(it, "divergente", f"{n}: integração com {sist} deveria seguir MAP_{sist}_<NOME> (seção 9)"))
        return _r(it, "indeterminado", f"{n}: integração sem sistema declarado", motivo="sistema não declarado", parcial="prefixo MAP_ conferido")
    return _r(it, "indeterminado", f"{n}: prefixo MAP_ conferido; tipo do mapping não identificado", motivo="tipo do mapping (DW, integração, delta) não identificado",
              requer="objetos.<MAPPING>.tipo_mapping ou destino no export", parcial="prefixo conferido")


def _odi_simples(tipo, rx, esp, sec="9"):
    def f(it, ctx, p):
        if it.tipo != tipo:
            return None
        return (_r(it, "conforme", f"{it.nome}: {esp}") if re.fullmatch(rx, it.nome)
                else _r(it, "divergente", f"{it.nome}: deveria seguir {esp} (seção {sec})"))
    return f


def c_odi_package(it, ctx, p):
    if it.tipo != "ODI_PACKAGE":
        return None
    n = it.nome
    if re.fullmatch(r"PKG_[A-Z0-9]+_[A-Z0-9_]+", n):
        return _r(it, "conforme", f"{n}: PKG_<CAMADA>_<NOME>", parcial="valores de <CAMADA> não listados no documento", pend=["PEND-16"])
    return _r(it, "divergente", f"{n}: package ODI deveria seguir PKG_<CAMADA>_<NOME> (seção 9)")


def c_odi_modelo(it, ctx, p):
    if it.tipo != "ODI_MODEL":
        return None
    n = it.nome
    esq = str(it.dados.get("detalhes", {}).get("campos", {}).get("LschemaName") or "").upper()
    if not n.startswith("MOD_"):
        return _r(it, "divergente", f"{n}: modelo deveria seguir MOD_<SCHEMA> (seção 9)")
    if esq:
        return (_r(it, "conforme", f"{n}: MOD_{esq}") if n == f"MOD_{esq}"
                else _r(it, "divergente", f"{n}: schema do modelo é {esq}; esperado MOD_{esq} (seção 9)"))
    return _r(it, "indeterminado", f"{n}: prefixo MOD_ conferido", motivo="schema do modelo não informado no export", parcial="prefixo conferido")


def c_odi_pasta(it, ctx, p):
    if it.tipo != "ODI_FOLDER":
        return None
    if it.nome.strip().lower() in ("primeira pasta", "first folder"):
        return _r(it, "divergente", f"{it.nome}: pasta deve ter o nome do assunto, sem 'Primeira Pasta' (seção 9)")
    return _r(it, "conforme", f"{it.nome}: nome diferente de 'Primeira Pasta'", parcial="adequação ao assunto não verificável")


CRITERIOS = {
    "geral_caixa": c_geral_caixa, "geral_copia": c_geral_copia, "temporario_ciclo": c_temporario_ciclo, "sigla": c_sigla,
    "tabela_funcao": c_tabela_funcao, "ods_sufixo_s": c_ods_sufixo_s, "ods_delta": c_ods_delta,
    "coluna_funcao": c_coluna_funcao, "coluna_controle": c_coluna_controle, "chave_dimensao": c_chave_dimensao, "chave_fato": c_chave_fato,
    "constraint_nome": c_constraint_nome, "fk_nome": c_fk_nome, "constraint_explicita": c_constraint_explicita,
    "indice_nome": c_indice_nome, "sequence_nome": c_sequence_nome,
    "view_nome": c_view_nome, "view_ssbi_nome": c_view_ssbi_nome, "programa_oracle": c_programa_oracle,
    "plsql_identificador": c_plsql_identificador,
    "ssbi_colunas": c_ssbi_colunas, "ssbi_vocabulario": c_ssbi_vocabulario, "ssbi_uso": c_ssbi_uso,
    "odi_projeto": c_odi_projeto, "odi_mapping": c_odi_mapping,
    "odi_variavel": _odi_simples("ODI_VARIABLE", r"V_[A-Z0-9_]+", "V_<NOME>, tudo maiúsculo"),
    "odi_procedure": _odi_simples("ODI_PROCEDURE", r"PRC_[A-Z0-9_]+", "PRC_<NOME>"),
    "odi_package": c_odi_package,
    "odi_loadplan": _odi_simples("ODI_LOADPLAN", r"LP_[A-Z0-9_]+", "LP_<NOME>"),
    "odi_modelo": c_odi_modelo, "odi_pasta": c_odi_pasta,
}
CRITERIOS_SSBI = {"ssbi_colunas", "ssbi_vocabulario", "ssbi_uso"}


def avaliar_criterio(criterio: str, params: dict, ctx: Contexto, documental: bool = False) -> list[Resultado]:
    fn = CRITERIOS[criterio]
    itens = ctx.documentais if documental else (itens_ssbi(ctx) if criterio in CRITERIOS_SSBI else itens_tecnicos(ctx))
    out, vistos = [], set()
    for it in itens:
        if documental and criterio not in ("geral_caixa", "geral_copia", "tabela_funcao", "ods_sufixo_s", "view_nome",
                                           "view_ssbi_nome", "odi_variavel", "odi_projeto", "odi_modelo", "odi_pasta"):
            continue
        if it.dados.get("marcador_incompleto"):     # view SSBI com código parcial: o que não foi lido fica registrado, sem conclusão
            out.append(_r(it, "indeterminado", f"{it.tabela}: avaliação incompleta das colunas", motivo=MOTIVO_VIEW_INCOMPLETA,
                          requer=REQUER_VIEW_INTEGRAL))
            continue
        res = fn(it, ctx, params)
        if res is None:
            continue
        if it.dados.get("view_incompleta") and res.estado == "conforme":
            # sem o código integral não se declara conformidade: a coluna pode ser redefinida ou a view ter mais colunas adiante
            res = _r(it, "indeterminado", res.evidencia, motivo=MOTIVO_VIEW_INCOMPLETA, requer=REQUER_VIEW_INTEGRAL,
                     pend=res.pendencias, parcial=f"resultado sobre o trecho disponível: {res.estado}")
        estado, motivo = aplicabilidade(it, ctx)
        if estado == "inaplicavel":
            res = _r(it, "inaplicavel", res.evidencia, motivo=motivo)
        elif estado == "indeterminado":
            # o critério foi exercitado, mas sem evidência de aplicabilidade não há conclusão
            res = _r(it, "indeterminado", res.evidencia, motivo=motivo, requer=REQUER_ESCOPO,
                     pend=res.pendencias + ["PEND-18"], parcial=f"resultado do critério sem escopo comprovado: {res.estado}")
        chave = (it.rotulo, res.estado, res.evidencia)
        if chave in vistos:
            continue
        vistos.add(chave)
        out.append(res)
    return out


# Declaração de escopo feita por quem executa a análise, na própria execução (mesmo formato do arquivo ``nomenclatura_qa``).
# É definida pelo orquestrador só durante a execução; fora dela vale ``None``. Os agentes não mudam: leem pelo ``contexto_de``.
DECLARACAO_DA_EXECUCAO: ContextVar[tuple[str, str] | None] = ContextVar("declaracao_da_execucao", default=None)


def contexto_de(catalogo, artefatos, documental: dict | None = None) -> Contexto:
    textos = [(a.nome_original, a.texto_extraido or "") for a in artefatos
              if a.tipo_detectado in ("yaml", "json") and CHAVE_DECLARACAO in (a.texto_extraido or "")]
    na_execucao = DECLARACAO_DA_EXECUCAO.get()
    if na_execucao:
        textos.append(na_execucao)
    ctx = Contexto(catalogo, ler_declaracao(textos))
    if documental:
        tecnicos = {_k(i.nome) for i in itens_tecnicos(ctx)}
        mapa = {"TABELA": ("TABLE", "oracle"), "VIEW": ("VIEW", "oracle"), "MAPPING_ODI": ("ODI_MAPPING", "odi"),
                "VARIAVEL_ODI": ("ODI_VARIABLE", "odi")}
        for o in documental.get("objetos", []):
            if o.get("tipo") not in mapa or o.get("confianca") not in ("prefixo", "contexto") or _k(o["nome"]) in tecnicos:
                continue
            tipo, tec = mapa[o["tipo"]]
            fonte = (o.get("fontes") or [""])[0]
            arq, _, ln = fonte.partition(":")
            aid = next((a.id for a in artefatos if a.nome_original == arq), None)
            ctx.documentais.append(Item(tipo, o["nome"], tec, artefato_id=aid, artefato_nome=arq,
                                        linha=int(ln) if ln.isdigit() else None, esquema=o.get("esquema", ""), dados={"detalhes": {}}))
    return ctx
