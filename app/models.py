"""Modelo de dados persistente."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (JSON, Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, SmallInteger, String, Text,
                        UniqueConstraint, text)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def agora() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ---------------------------------------------------------------- Domínios
CATEGORIAS_REGRA = ["DW", "ETL", "sql", "modelagem", "qualidade", "documentacao"]
STATUS_REGRA = ["proposta", "em_revisao", "aprovada", "descontinuada"]
SEVERIDADES = ["critica", "alta", "media", "baixa", "info"]
CLASSIFICACOES = ["erro_comprovado", "recomendacao", "nao_verificado", "conforme", "nao_conforme"]
MODOS_QA = ["diagnostico", "conformidade"]
ENTIDADES = ["QA Local", "SESI", "SENAI", "IEL", "CIERGS"]


class Projeto(Base):
    __tablename__ = "projetos"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nome: Mapped[str] = mapped_column(String(200))
    descricao: Mapped[str] = mapped_column(Text, default="")
    entidade: Mapped[str] = mapped_column(String(30), default="QA Local")
    responsavel: Mapped[str] = mapped_column(String(120), default="")
    status: Mapped[str] = mapped_column(String(30), default="novo")
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, onupdate=agora)

    artefatos: Mapped[list["Artefato"]] = relationship(back_populates="projeto", cascade="all, delete-orphan")
    objetos: Mapped[list["ObjetoTecnico"]] = relationship(back_populates="projeto", cascade="all, delete-orphan")
    analises: Mapped[list["Analise"]] = relationship(back_populates="projeto", cascade="all, delete-orphan")


class Artefato(Base):
    __tablename__ = "artefatos"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    projeto_id: Mapped[int] = mapped_column(ForeignKey("projetos.id", ondelete="CASCADE"), index=True)
    pai_id: Mapped[int | None] = mapped_column(ForeignKey("artefatos.id", ondelete="CASCADE"), nullable=True)
    nome_original: Mapped[str] = mapped_column(String(500))
    caminho_relativo: Mapped[str] = mapped_column(String(1000))  # dentro do storage
    caminho_no_zip: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    tamanho_bytes: Mapped[int] = mapped_column(Integer, default=0)
    extensao: Mapped[str] = mapped_column(String(20), default="")
    tipo_detectado: Mapped[str] = mapped_column(String(40), default="desconhecido")
    confianca_deteccao: Mapped[str] = mapped_column(String(10), default="baixa")
    status_extracao: Mapped[str] = mapped_column(String(20), default="pendente")
    mensagem: Mapped[str] = mapped_column(Text, default="")
    texto_extraido: Mapped[str] = mapped_column(Text, default="")
    metadados: Mapped[dict] = mapped_column(JSON, default=dict)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)

    projeto: Mapped[Projeto] = relationship(back_populates="artefatos")


class ObjetoTecnico(Base):
    """Objeto normalizado extraído de um artefato (tabela, view, mapping ETL etc.)."""
    __tablename__ = "objetos_tecnicos"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    projeto_id: Mapped[int] = mapped_column(ForeignKey("projetos.id", ondelete="CASCADE"), index=True)
    artefato_id: Mapped[int] = mapped_column(ForeignKey("artefatos.id", ondelete="CASCADE"), index=True)
    plataforma: Mapped[str] = mapped_column(String(20))  # DW | ETL | documento
    tipo: Mapped[str] = mapped_column(String(40))
    esquema: Mapped[str] = mapped_column(String(128), default="")
    nome: Mapped[str] = mapped_column(String(256), index=True)
    linha: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detalhes: Mapped[dict] = mapped_column(JSON, default=dict)

    projeto: Mapped[Projeto] = relationship(back_populates="objetos")

    @property
    def nome_qualificado(self) -> str:
        return f"{self.esquema}.{self.nome}" if self.esquema else self.nome


class Regra(Base):
    __tablename__ = "regras"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    codigo: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    titulo: Mapped[str] = mapped_column(String(300))
    descricao: Mapped[str] = mapped_column(Text, default="")
    categoria: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(20), default="proposta")
    severidade: Mapped[str] = mapped_column(String(20), default="media")
    justificativa: Mapped[str] = mapped_column(Text, default="")
    evidencias: Mapped[str] = mapped_column(Text, default="")
    exemplo_conforme: Mapped[str] = mapped_column(Text, default="")
    exemplo_nao_conforme: Mapped[str] = mapped_column(Text, default="")
    verificacao: Mapped[dict] = mapped_column(JSON, default=dict)
    ativa: Mapped[bool] = mapped_column(Boolean, default=True)
    versao: Mapped[int] = mapped_column(Integer, default=1)
    origem: Mapped[str] = mapped_column(String(30), default="manual")
    criado_por: Mapped[str] = mapped_column(String(120), default="")
    responsavel_aprovacao: Mapped[str] = mapped_column(String(120), default="")
    aprovado_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, onupdate=agora)

    versoes: Mapped[list["RegraVersao"]] = relationship(
        back_populates="regra", cascade="all, delete-orphan", order_by="RegraVersao.versao")


class RegraVersao(Base):
    __tablename__ = "regras_versoes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    regra_id: Mapped[int] = mapped_column(ForeignKey("regras.id", ondelete="CASCADE"), index=True)
    versao: Mapped[int] = mapped_column(Integer)
    evento: Mapped[str] = mapped_column(String(40))  # criacao | edicao | status | ativacao
    snapshot: Mapped[dict] = mapped_column(JSON)
    alterado_por: Mapped[str] = mapped_column(String(120), default="")
    motivo: Mapped[str] = mapped_column(Text, default="")
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)

    regra: Mapped[Regra] = relationship(back_populates="versoes")


class Analise(Base):
    __tablename__ = "analises"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    projeto_id: Mapped[int] = mapped_column(ForeignKey("projetos.id", ondelete="CASCADE"), index=True)
    modo: Mapped[str] = mapped_column(String(20), default="diagnostico")
    status: Mapped[str] = mapped_column(String(20), default="executando")
    solicitado_por: Mapped[str] = mapped_column(String(120), default="")
    iniciado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    finalizado_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resumo: Mapped[dict] = mapped_column(JSON, default=dict)
    regras_utilizadas: Mapped[list] = mapped_column(JSON, default=list)
    nota_conformidade: Mapped[float | None] = mapped_column(Float, nullable=True)
    motivo_sem_nota: Mapped[str] = mapped_column(Text, default="")
    log_agentes: Mapped[list] = mapped_column(JSON, default=list)
    pendencias: Mapped[list] = mapped_column(JSON, default=list)
    documentacao_md: Mapped[str] = mapped_column(Text, default="")

    projeto: Mapped[Projeto] = relationship(back_populates="analises")
    achados: Mapped[list["Achado"]] = relationship(back_populates="analise", cascade="all, delete-orphan")


class Achado(Base):
    __tablename__ = "achados"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    analise_id: Mapped[int] = mapped_column(ForeignKey("analises.id", ondelete="CASCADE"), index=True)
    origem: Mapped[str] = mapped_column(String(20))  # diagnostico | regra
    codigo: Mapped[str] = mapped_column(String(40))
    titulo: Mapped[str] = mapped_column(String(300))
    classificacao: Mapped[str] = mapped_column(String(20))
    severidade: Mapped[str] = mapped_column(String(20), default="media")
    regra_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    regra_versao: Mapped[int | None] = mapped_column(Integer, nullable=True)
    regra_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    objeto: Mapped[str] = mapped_column(String(300), default="")
    artefato_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    artefato_nome: Mapped[str] = mapped_column(String(500), default="")
    linha: Mapped[int | None] = mapped_column(Integer, nullable=True)
    evidencia: Mapped[str] = mapped_column(Text, default="")
    justificativa: Mapped[str] = mapped_column(Text, default="")
    recomendacao: Mapped[str] = mapped_column(Text, default="")

    analise: Mapped[Analise] = relationship(back_populates="achados")


class Descoberta(Base):
    __tablename__ = "descobertas"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    projetos_ids: Mapped[list] = mapped_column(JSON, default=list)
    solicitado_por: Mapped[str] = mapped_column(String(120), default="")
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    estatisticas: Mapped[dict] = mapped_column(JSON, default=dict)
    achados: Mapped[list] = mapped_column(JSON, default=list)


# ---------------------------------------------------------------- 0.6.0 — Importação assistida
# Tabelas GERENCIADAS POR MIGRAÇÃO (app/migracoes/sql/0060_importacao.sql). O create_all da
# inicialização não as cria (ver db.create_schema); estes modelos espelham o DDL aprovado e
# um teste automatizado confere a equivalência (colunas, PK, FK, UNIQUE e índices).
SITUACOES_ITEM = ["novo", "versao_nova", "ja_importado", "duplicado_no_pacote", "duplicado_no_projeto",
                  "nao_suportado", "acima_do_limite", "inseguro", "erro_leitura"]
SITUACOES_BLOQUEADAS = {"inseguro", "acima_do_limite", "erro_leitura"}
ESTADOS_IMPORTACAO = ["em_revisao", "confirmada", "cancelada", "expirada", "falhou"]


class Importacao(Base):
    __tablename__ = "importacoes"
    __table_args__ = (
        CheckConstraint("modo IN ('novo_projeto', 'projeto_existente')", name="ck_importacoes_modo"),
        CheckConstraint("fonte IN ('pacote_local', 'origem externa', 'diretório externo')", name="ck_importacoes_fonte"),
        CheckConstraint("estado IN ('em_revisao', 'confirmada', 'cancelada', 'expirada', 'falhou')", name="ck_importacoes_estado"),
        CheckConstraint("pacote_tipo IN ('zip', 'pasta')", name="ck_importacoes_pacote"),
        CheckConstraint("estado <> 'confirmada' OR confirmado_em IS NOT NULL", name="ck_importacoes_confirmada"),
        Index("ix_importacoes_projeto", "projeto_id"),
        Index("ix_importacoes_estado", "estado", "criado_em"),
        Index("ix_importacoes_pacote", "pacote_sha256"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    modo: Mapped[str] = mapped_column(String(20), default="novo_projeto")
    projeto_id: Mapped[int | None] = mapped_column(ForeignKey("projetos.id", ondelete="SET NULL"), nullable=True)
    nome_projeto: Mapped[str] = mapped_column(String(200))
    entidade: Mapped[str] = mapped_column(String(30), default="QA Local")
    responsavel: Mapped[str] = mapped_column(String(120), default="")
    descricao: Mapped[str] = mapped_column(Text, default="")
    fonte: Mapped[str] = mapped_column(String(20), default="pacote_local")
    estado: Mapped[str] = mapped_column(String(20), default="em_revisao")
    pacote_nome: Mapped[str] = mapped_column(String(500))
    pacote_tipo: Mapped[str] = mapped_column(String(10))
    pacote_sha256: Mapped[str] = mapped_column(String(64))
    pacote_tamanho: Mapped[int] = mapped_column(Integer, default=0)
    pacote_caminho: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    ref_origem: Mapped[str | None] = mapped_column(String(100), nullable=True)
    link_diretorio: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    resumo: Mapped[dict] = mapped_column(JSON, default=dict)
    criado_por: Mapped[str] = mapped_column(String(120), default="")
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, onupdate=agora)
    confirmado_por: Mapped[str | None] = mapped_column(String(120), nullable=True)
    confirmado_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    encerrado_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    itens: Mapped[list["ImportacaoItem"]] = relationship(back_populates="importacao", cascade="all, delete-orphan",
                                                         passive_deletes=True, order_by="ImportacaoItem.indice_pacote",
                                                         foreign_keys="ImportacaoItem.importacao_id")


class ImportacaoItem(Base):
    __tablename__ = "importacao_itens"
    __table_args__ = (
        UniqueConstraint("importacao_id", "indice_pacote", name="uq_importacao_itens_indice"),
        CheckConstraint("situacao IN ('novo', 'versao_nova', 'ja_importado', 'duplicado_no_pacote', 'duplicado_no_projeto', "
                        "'nao_suportado', 'acima_do_limite', 'inseguro', 'erro_leitura')", name="ck_importacao_itens_situacao"),
        CheckConstraint("sugestao IN ('incluir', 'excluir')", name="ck_importacao_itens_sugestao"),
        CheckConstraint("decisao IN ('pendente', 'incluir', 'excluir')", name="ck_importacao_itens_decisao"),
        CheckConstraint("decisao <> 'incluir' OR situacao NOT IN ('inseguro', 'acima_do_limite', 'erro_leitura')",
                        name="ck_importacao_itens_bloqueio"),
        CheckConstraint("resultado IS NULL OR resultado IN ('importado', 'ignorado', 'falhou')", name="ck_importacao_itens_resultado"),
        CheckConstraint("prioridade BETWEEN 1 AND 3", name="ck_importacao_itens_prioridade"),
        Index("ix_importacao_itens_sessao", "importacao_id", "situacao"),
        Index("ix_importacao_itens_chave", "importacao_id", "chave_origem"),
        Index("ix_importacao_itens_sha256", "sha256"),
        Index("ix_importacao_itens_artefato", "artefato_id"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    importacao_id: Mapped[int] = mapped_column(ForeignKey("importacoes.id", ondelete="CASCADE"))
    caminho_origem: Mapped[str] = mapped_column(String(1000))
    chave_origem: Mapped[str] = mapped_column(String(1000))
    nome: Mapped[str] = mapped_column(String(500))
    pasta_origem: Mapped[str] = mapped_column(String(1000), default="")
    indice_pacote: Mapped[int] = mapped_column(Integer)
    extensao: Mapped[str] = mapped_column(String(20), default="")
    tamanho_bytes: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    modificado_em_origem: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    tipo_detectado: Mapped[str] = mapped_column(String(40), default="desconhecido")
    confianca_deteccao: Mapped[str] = mapped_column(String(10), default="baixa")
    prioridade: Mapped[int] = mapped_column(SmallInteger, default=3)
    situacao: Mapped[str] = mapped_column(String(30))
    duplicado_de_item_id: Mapped[int | None] = mapped_column(ForeignKey("importacao_itens.id", ondelete="SET NULL"), nullable=True)
    duplicado_de_artefato_id: Mapped[int | None] = mapped_column(ForeignKey("artefatos.id", ondelete="SET NULL"), nullable=True)
    origem_anterior_id: Mapped[int | None] = mapped_column(
        ForeignKey("artefato_origens.id", ondelete="SET NULL", use_alter=True, name="fk_itens_origem_anterior"), nullable=True)
    sugestao: Mapped[str] = mapped_column(String(10))
    motivo_sugestao: Mapped[str] = mapped_column(String(500), default="")
    decisao: Mapped[str] = mapped_column(String(10), default="pendente")
    motivo_decisao: Mapped[str] = mapped_column(String(500), default="")
    decidido_por: Mapped[str | None] = mapped_column(String(120), nullable=True)
    decidido_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resultado: Mapped[str | None] = mapped_column(String(20), nullable=True)
    artefato_id: Mapped[int | None] = mapped_column(ForeignKey("artefatos.id", ondelete="SET NULL"), nullable=True)
    mensagem: Mapped[str] = mapped_column(Text, default="")

    importacao: Mapped[Importacao] = relationship(back_populates="itens", foreign_keys=[importacao_id])


class ArtefatoOrigem(Base):
    __tablename__ = "artefato_origens"
    __table_args__ = (
        UniqueConstraint("artefato_id", name="uq_artefato_origens_artefato"),
        UniqueConstraint("projeto_id", "fonte", "chave_origem", "numero_versao", name="uq_artefato_origens_versao"),
        CheckConstraint("fonte IN ('pacote_local', 'origem externa', 'diretório externo')", name="ck_artefato_origens_fonte"),
        CheckConstraint("numero_versao >= 1", name="ck_artefato_origens_numero"),
        CheckConstraint("versao_anterior_id IS NULL OR versao_anterior_id <> id", name="ck_artefato_origens_anterior"),
        Index("ix_artefato_origens_chave", "projeto_id", "fonte", "chave_origem"),
        Index("ix_artefato_origens_sha256", "sha256"),
        Index("ix_artefato_origens_sessao", "importacao_id"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    artefato_id: Mapped[int] = mapped_column(ForeignKey("artefatos.id", ondelete="CASCADE"))
    projeto_id: Mapped[int] = mapped_column(ForeignKey("projetos.id", ondelete="CASCADE"))
    importacao_id: Mapped[int | None] = mapped_column(ForeignKey("importacoes.id", ondelete="SET NULL"), nullable=True)
    importacao_item_id: Mapped[int | None] = mapped_column(ForeignKey("importacao_itens.id", ondelete="SET NULL"), nullable=True)
    fonte: Mapped[str] = mapped_column(String(20))
    chave_origem: Mapped[str] = mapped_column(String(1000))
    caminho_origem: Mapped[str] = mapped_column(String(1000), default="")
    url_origem: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    versao_origem: Mapped[str | None] = mapped_column(String(200), nullable=True)
    numero_versao: Mapped[int] = mapped_column(Integer, default=1)
    versao_anterior_id: Mapped[int | None] = mapped_column(ForeignKey("artefato_origens.id", ondelete="SET NULL"), nullable=True)
    sha256: Mapped[str] = mapped_column(String(64))
    tamanho_bytes: Mapped[int] = mapped_column(Integer, default=0)
    modificado_em_origem: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    obtido_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    obtido_por: Mapped[str] = mapped_column(String(120), default="")


# ---------------------------------------------------------------- 0061 — escopo das análises e análise avulsa
# Tabelas GERENCIADAS POR MIGRAÇÃO (app/migracoes/sql/0061_escopo_analise.sql); mesmo critério das tabelas da 0060.
FONTES_ESCOPO = ["envio_direto", "pacote_local", "origem externa", "diretório externo"]


class LoteAvulso(Base):
    """Agrupamento técnico dos arquivos avulsos de UM usuário. O registro de ``projetos`` apontado NÃO é um projeto:
    nunca aparece em listas de projetos (ver ``app/escopo_analise.py``)."""
    __tablename__ = "lotes_avulsos"
    __table_args__ = (
        UniqueConstraint("projeto_id", name="uq_lotes_avulsos_projeto"),
        UniqueConstraint("criado_por", name="uq_lotes_avulsos_usuario"),
        CheckConstraint("length(trim(criado_por)) > 0", name="ck_lotes_avulsos_usuario"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    projeto_id: Mapped[int] = mapped_column(ForeignKey("projetos.id", ondelete="CASCADE"))
    criado_por: Mapped[str] = mapped_column(String(120))
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)


class AnaliseArtefato(Base):
    """Um arquivo efetivamente analisado em uma execução, com cópia dos dados de identificação."""
    __tablename__ = "analise_artefatos"
    __table_args__ = (
        UniqueConstraint("analise_id", "artefato_id", name="uq_analise_artefatos_item"),
        CheckConstraint("fonte IN ('envio_direto', 'pacote_local', 'origem externa', 'diretório externo')", name="ck_analise_artefatos_fonte"),
        Index("ix_analise_artefatos_artefato", "artefato_id"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    analise_id: Mapped[int] = mapped_column(ForeignKey("analises.id", ondelete="CASCADE"))
    artefato_id: Mapped[int] = mapped_column(Integer)  # sem FK: o histórico sobrevive à exclusão do artefato
    pai_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    nome: Mapped[str] = mapped_column(String(500))
    sha256: Mapped[str] = mapped_column(String(64))
    tipo_detectado: Mapped[str] = mapped_column(String(40))
    tamanho_bytes: Mapped[int] = mapped_column(Integer, default=0)
    fonte: Mapped[str] = mapped_column(String(20), default="envio_direto")
    numero_versao: Mapped[int | None] = mapped_column(Integer, nullable=True)
    artefato_criado_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


# ---------------------------------------------------------------- 0062 — fontes vinculadas ao projeto (MVP 1.1)
# Tabelas GERENCIADAS POR MIGRAÇÃO (app/migracoes/sql/0062_fontes_projeto.sql); mesmo critério das tabelas da 0060.
TIPOS_FONTE = ["jira_projeto", "jira_issue", "sharepoint_pasta"]
ORIGENS_VINCULO = ["pesquisa", "navegacao", "sugestao", "manual"]


class ProjetoFonte(Base):
    """Vínculo confirmado por uma pessoa entre um projeto do QA e uma fonte externa. ``identificador`` é o id ESTÁVEL
    da origem (id do projeto/issue no origem externa; ``driveId:itemId`` no diretório externo); rótulo e URL são só exibição."""
    __tablename__ = "projeto_fontes"
    __table_args__ = (
        CheckConstraint("tipo IN ('jira_projeto', 'jira_issue', 'sharepoint_pasta')", name="ck_projeto_fontes_tipo"),
        CheckConstraint("situacao IN ('ativo', 'encerrado')", name="ck_projeto_fontes_situacao"),
        CheckConstraint("origem_vinculo IN ('pesquisa', 'navegacao', 'sugestao', 'manual')", name="ck_projeto_fontes_origem"),
        CheckConstraint("length(trim(confirmado_por)) > 0 AND length(trim(identificador)) > 0", name="ck_projeto_fontes_quem"),
        CheckConstraint("(situacao = 'ativo' AND encerrado_em IS NULL AND encerrado_por IS NULL) OR "
                        "(situacao = 'encerrado' AND encerrado_em IS NOT NULL AND encerrado_por IS NOT NULL)",
                        name="ck_projeto_fontes_encerrado"),
        Index("uq_projeto_fontes_ativo", "projeto_id", "tipo", "identificador", unique=True,
              sqlite_where=text("situacao = 'ativo'")),
        Index("ix_projeto_fontes_projeto", "projeto_id", "situacao"),
        Index("ix_projeto_fontes_identificador", "tipo", "identificador"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    projeto_id: Mapped[int] = mapped_column(ForeignKey("projetos.id", ondelete="CASCADE"))
    tipo: Mapped[str] = mapped_column(String(20))
    identificador: Mapped[str] = mapped_column(String(400))
    rotulo: Mapped[str] = mapped_column(String(500))
    url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    detalhes: Mapped[dict] = mapped_column(JSON, default=dict)
    origem_vinculo: Mapped[str] = mapped_column(String(30))
    simulado: Mapped[bool] = mapped_column(Boolean, default=False)
    observacao: Mapped[str] = mapped_column(String(500), default="")
    situacao: Mapped[str] = mapped_column(String(10), default="ativo")
    confirmado_por: Mapped[str] = mapped_column(String(120))
    confirmado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    encerrado_por: Mapped[str | None] = mapped_column(String(120), nullable=True)
    encerrado_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    motivo_encerramento: Mapped[str | None] = mapped_column(String(500), nullable=True)


class ProjetoFonteEvento(Base):
    """Histórico dos vínculos (vinculado, alterado, encerrado). Somente acréscimo."""
    __tablename__ = "projeto_fonte_eventos"
    __table_args__ = (
        CheckConstraint("evento IN ('vinculado', 'alterado', 'encerrado')", name="ck_projeto_fonte_eventos_evento"),
        Index("ix_projeto_fonte_eventos_fonte", "fonte_id", "id"),
        Index("ix_projeto_fonte_eventos_projeto", "projeto_id", "id"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    fonte_id: Mapped[int] = mapped_column(ForeignKey("projeto_fontes.id", ondelete="CASCADE"))
    projeto_id: Mapped[int] = mapped_column(Integer)
    evento: Mapped[str] = mapped_column(String(20))
    usuario: Mapped[str] = mapped_column(String(120))
    em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    dados: Mapped[dict] = mapped_column(JSON, default=dict)


# Tabelas GERENCIADAS POR MIGRAÇÃO (app/migracoes/sql/0063_qualidade_conformidade.sql); mesmo critério das tabelas da 0060.
RESULTADOS_GATE = ["apto", "apto_com_ressalvas", "nao_apto", "inconclusivo"]
SITUACOES_POLITICA = ["proposta", "aprovada", "rejeitada", "substituida"]


class QualidadePolitica(Base):
    """Parâmetros do Quality Gate, versionados. Toda versão nasce proposta; no máximo uma aprovada (a vigente)."""
    __tablename__ = "qualidade_politicas"
    __table_args__ = (
        Index("uq_qualidade_politicas_versao", "versao", unique=True),
        Index("uq_qualidade_politicas_vigente", "situacao", unique=True, sqlite_where=text("situacao = 'aprovada'")),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    versao: Mapped[int] = mapped_column(Integer)
    parametros: Mapped[dict] = mapped_column(JSON)
    hash_parametros: Mapped[str] = mapped_column(String(64))
    situacao: Mapped[str] = mapped_column(String(12), default="proposta")
    justificativa: Mapped[str] = mapped_column(Text, default="")
    proposta_por: Mapped[str] = mapped_column(String(120))
    proposta_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    decidida_por: Mapped[str | None] = mapped_column(String(120), nullable=True)
    decidida_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    observacao_decisao: Mapped[str | None] = mapped_column(Text, nullable=True)


class QualidadeAvaliacao(Base):
    """Avaliação de qualidade de uma análise. ``snapshot`` é a fonte única da tela, do PDF e do Excel. Imutável."""
    __tablename__ = "qualidade_avaliacoes"
    __table_args__ = (
        Index("uq_qualidade_avaliacoes_sequencia", "projeto_id", "sequencia", unique=True),
        Index("ix_qualidade_avaliacoes_analise", "analise_id", "id"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    analise_id: Mapped[int] = mapped_column(ForeignKey("analises.id", ondelete="CASCADE"))
    projeto_id: Mapped[int] = mapped_column(Integer)
    sequencia: Mapped[int] = mapped_column(Integer)
    origem: Mapped[str] = mapped_column(String(20))
    avaliacao_base_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    politica_id: Mapped[int | None] = mapped_column(ForeignKey("qualidade_politicas.id"), nullable=True)
    politica_versao: Mapped[int | None] = mapped_column(Integer, nullable=True)
    resultado: Mapped[str] = mapped_column(String(20))
    ict: Mapped[float | None] = mapped_column(Float, nullable=True)
    icv: Mapped[float | None] = mapped_column(Float, nullable=True)
    motor_versao: Mapped[str] = mapped_column(String(20))
    snapshot: Mapped[dict] = mapped_column(JSON)
    snapshot_sha256: Mapped[str] = mapped_column(String(64))
    criado_por: Mapped[str] = mapped_column(String(120))
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)


class QualidadeRevisao(Base):
    """Posição de uma pessoa sobre a avaliação, uma unidade ou uma verificação complementar. Somente acréscimo."""
    __tablename__ = "qualidade_revisoes"
    __table_args__ = (Index("ix_qualidade_revisoes_avaliacao", "avaliacao_id", "id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    avaliacao_id: Mapped[int] = mapped_column(ForeignKey("qualidade_avaliacoes.id", ondelete="CASCADE"))
    alvo_tipo: Mapped[str] = mapped_column(String(15))
    alvo_chave: Mapped[str] = mapped_column(String(80), default="")
    posicao: Mapped[str] = mapped_column(String(15))
    justificativa: Mapped[str] = mapped_column(Text)
    revisado_por: Mapped[str] = mapped_column(String(120))
    perfil: Mapped[str] = mapped_column(String(40), default="")
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)


class QualidadeParecer(Base):
    """Emissão formal do Parecer de Conformidade Técnica. Somente acréscimo."""
    __tablename__ = "qualidade_pareceres"
    __table_args__ = (
        Index("uq_qualidade_pareceres_numero", "numero", unique=True),
        Index("ix_qualidade_pareceres_avaliacao", "avaliacao_id", "id"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    avaliacao_id: Mapped[int] = mapped_column(ForeignKey("qualidade_avaliacoes.id", ondelete="CASCADE"))
    numero: Mapped[str] = mapped_column(String(30))
    conclusao: Mapped[str] = mapped_column(String(25))
    consideracoes: Mapped[str] = mapped_column(Text, default="")
    revisoes_consideradas: Mapped[list] = mapped_column(JSON, default=list)
    snapshot_sha256: Mapped[str] = mapped_column(String(64))
    pdf_sha256: Mapped[str] = mapped_column(String(64))
    xlsx_sha256: Mapped[str] = mapped_column(String(64))
    pdf_caminho: Mapped[str] = mapped_column(String(500))
    xlsx_caminho: Mapped[str] = mapped_column(String(500))
    emitido_por: Mapped[str] = mapped_column(String(120))
    perfil: Mapped[str] = mapped_column(String(40), default="")
    emitido_em: Mapped[datetime] = mapped_column(DateTime, default=agora)


# ------------------------------------------------------------------ MVP 1.2: Gestão Administrativa de Acessos (migração 0064)
class AcessoAutorizacao(Base):
    """Autorização INDIVIDUAL de acesso, pelo SID da conta no diretório. Ninguém é apagado: revogar muda a situação."""
    __tablename__ = "acesso_autorizacoes"
    __table_args__ = (
        UniqueConstraint("sid", name="uq_acesso_autorizacoes_sid"),
        Index("ix_acesso_autorizacoes_sam", "sam"),
        Index("ix_acesso_autorizacoes_situacao", "situacao", "perfil"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sid: Mapped[str] = mapped_column(String(64))
    sam: Mapped[str] = mapped_column(String(64))
    email: Mapped[str] = mapped_column(String(150), default="")
    nome: Mapped[str] = mapped_column(String(150), default="")
    perfil: Mapped[str] = mapped_column(String(20))
    situacao: Mapped[str] = mapped_column(String(10), default="ativa")
    permissoes: Mapped[list] = mapped_column(JSON, default=list)
    origem: Mapped[str] = mapped_column(String(30))
    fora_do_grupo: Mapped[int] = mapped_column(Integer, default=0)
    concedido_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    concedido_por: Mapped[str] = mapped_column(String(150))
    atualizado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    atualizado_por: Mapped[str] = mapped_column(String(150))
    versao: Mapped[int] = mapped_column(Integer, default=1)


class AcessoAutorizacaoEvento(Base):
    """Histórico administrativo das autorizações. Somente acréscimo."""
    __tablename__ = "acesso_autorizacao_eventos"
    __table_args__ = (
        Index("ix_acesso_eventos_em", "em"),
        Index("ix_acesso_eventos_alvo", "alvo_sid"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    operacao: Mapped[str] = mapped_column(String(30))
    resultado: Mapped[str] = mapped_column(String(12), default="ok")
    administrador_login: Mapped[str] = mapped_column(String(150))
    administrador_email: Mapped[str] = mapped_column(String(150), default="")
    alvo_sid: Mapped[str] = mapped_column(String(64), default="")
    alvo_sam: Mapped[str] = mapped_column(String(64), default="")
    alvo_email: Mapped[str] = mapped_column(String(150), default="")
    alvo_nome: Mapped[str] = mapped_column(String(150), default="")
    antes: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    depois: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    justificativa: Mapped[str] = mapped_column(Text, default="")
    confirmacao_fontes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    origem: Mapped[str] = mapped_column(String(30))
    motivo: Mapped[str] = mapped_column(String(300), default="")
