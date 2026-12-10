-- Migração 0061 — escopo das análises e análise avulsa (correções de homologação do MVP 1.0, autorizada em 25/11/2026).
-- ADITIVA: cria duas tabelas novas; nenhuma tabela, coluna, índice ou gatilho existente é alterado.
--
-- lotes_avulsos: marca um registro de ``projetos`` como AGRUPAMENTO TÉCNICO dos arquivos avulsos de UM usuário.
--   Não é um projeto: a aplicação nunca o lista como projeto nem o associa a projetos existentes.
-- analise_artefatos: o escopo EXATO de cada execução (arquivos e versões efetivamente analisados), com cópia dos
--   dados de identificação, para que o histórico não dependa do artefato continuar existindo.
--   Análises anteriores à 0061 não têm linhas aqui: são exibidas como "projeto inteiro (registro anterior)".
CREATE TABLE lotes_avulsos (
    id INTEGER NOT NULL PRIMARY KEY,
    projeto_id INTEGER NOT NULL REFERENCES projetos (id) ON DELETE CASCADE,
    criado_por VARCHAR(120) NOT NULL,
    criado_em DATETIME NOT NULL,
    CONSTRAINT uq_lotes_avulsos_projeto UNIQUE (projeto_id),
    CONSTRAINT uq_lotes_avulsos_usuario UNIQUE (criado_por),
    CONSTRAINT ck_lotes_avulsos_usuario CHECK (length(trim(criado_por)) > 0)
);

CREATE TABLE analise_artefatos (
    id INTEGER NOT NULL PRIMARY KEY,
    analise_id INTEGER NOT NULL REFERENCES analises (id) ON DELETE CASCADE,
    artefato_id INTEGER NOT NULL,
    pai_id INTEGER,
    nome VARCHAR(500) NOT NULL,
    sha256 VARCHAR(64) NOT NULL,
    tipo_detectado VARCHAR(40) NOT NULL,
    tamanho_bytes INTEGER NOT NULL,
    fonte VARCHAR(20) NOT NULL,
    numero_versao INTEGER,
    artefato_criado_em DATETIME,
    CONSTRAINT uq_analise_artefatos_item UNIQUE (analise_id, artefato_id),
    CONSTRAINT ck_analise_artefatos_fonte CHECK (fonte IN ('envio_direto', 'pacote_local', 'origem externa', 'diretório externo'))
);

CREATE INDEX ix_analise_artefatos_artefato ON analise_artefatos (artefato_id);

-- O dono do agrupamento avulso e o escopo registrado de uma execução não mudam depois de gravados.
CREATE TRIGGER trg_lotes_avulsos_imutavel
BEFORE UPDATE ON lotes_avulsos
BEGIN
    SELECT RAISE(ABORT, 'lotes_avulsos: o agrupamento avulso não pode ser alterado');
END;

CREATE TRIGGER trg_analise_artefatos_imutavel
BEFORE UPDATE ON analise_artefatos
BEGIN
    SELECT RAISE(ABORT, 'analise_artefatos: o escopo registrado de uma execução não pode ser alterado');
END;
