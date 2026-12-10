-- Migração 0064 — Gestão Administrativa de Acessos (MVP 1.2, escopo de 07/12/2026).
-- ADITIVA: cria duas tabelas novas; nenhuma tabela, coluna, índice ou gatilho existente é alterado.
--
-- acesso_autorizacoes: a AUTORIZAÇÃO INDIVIDUAL de cada pessoa. A identidade é o SID da conta no Active Directory
--   (estável: renomear a conta ou trocar o e-mail não muda a autorização). Login, e-mail e nome são os conferidos no
--   diretório no momento da concessão, guardados para leitura; quem decide a entrada é sempre o SID.
--   perfil      identificador interno do perfil profissional (os mesmos do MVP 1.1, para não reclassificar o histórico):
--               administrador = Administrador, gestor_governanca = Coordenador, senior = Sênior, analista = Pleno.
--   situacao    ativa | revogada. Ninguém é apagado: revogar e reativar mudam a situação.
--   permissoes  permissões funcionais INDIVIDUAIS (lista JSON), independentes do perfil: regras_aprovar, qualidade_decidir.
--   origem      migracao_mvp11 (acessos que já existiam), concessao (membro do grupo de elegibilidade) ou
--               concessao_excepcional (conta fora do grupo, modalidade desabilitada por padrão).
--   versao      contador de alterações, usado para recusar alterações administrativas concorrentes.
-- acesso_autorizacao_eventos: histórico administrativo (só acréscimo), gravado na MESMA transação da alteração.
CREATE TABLE acesso_autorizacoes (
    id              INTEGER      NOT NULL PRIMARY KEY,
    sid             VARCHAR(64)  NOT NULL,
    sam             VARCHAR(64)  NOT NULL,
    email           VARCHAR(150) NOT NULL DEFAULT '',
    nome            VARCHAR(150) NOT NULL DEFAULT '',
    perfil          VARCHAR(20)  NOT NULL,
    situacao        VARCHAR(10)  NOT NULL DEFAULT 'ativa',
    permissoes      JSON         NOT NULL DEFAULT '[]',
    origem          VARCHAR(30)  NOT NULL,
    fora_do_grupo   INTEGER      NOT NULL DEFAULT 0,
    concedido_em    DATETIME     NOT NULL,
    concedido_por   VARCHAR(150) NOT NULL,
    atualizado_em   DATETIME     NOT NULL,
    atualizado_por  VARCHAR(150) NOT NULL,
    versao          INTEGER      NOT NULL DEFAULT 1,
    CONSTRAINT uq_acesso_autorizacoes_sid UNIQUE (sid),
    CONSTRAINT ck_acesso_autorizacoes_sid CHECK (sid LIKE 'S-1-5-21-%' AND length(trim(sam)) > 0),
    CONSTRAINT ck_acesso_autorizacoes_perfil CHECK (perfil IN ('administrador', 'gestor_governanca', 'senior', 'analista')),
    CONSTRAINT ck_acesso_autorizacoes_situacao CHECK (situacao IN ('ativa', 'revogada')),
    CONSTRAINT ck_acesso_autorizacoes_origem CHECK (origem IN ('migracao_mvp11', 'concessao', 'concessao_excepcional')),
    CONSTRAINT ck_acesso_autorizacoes_grupo CHECK (fora_do_grupo IN (0, 1) AND versao > 0),
    CONSTRAINT ck_acesso_autorizacoes_quem CHECK (length(trim(concedido_por)) > 0 AND length(trim(atualizado_por)) > 0)
);

CREATE INDEX ix_acesso_autorizacoes_sam ON acesso_autorizacoes (sam);
CREATE INDEX ix_acesso_autorizacoes_situacao ON acesso_autorizacoes (situacao, perfil);

CREATE TABLE acesso_autorizacao_eventos (
    id                    INTEGER      NOT NULL PRIMARY KEY,
    em                    DATETIME     NOT NULL,
    operacao              VARCHAR(30)  NOT NULL,
    resultado             VARCHAR(12)  NOT NULL DEFAULT 'ok',
    administrador_login   VARCHAR(150) NOT NULL,
    administrador_email   VARCHAR(150) NOT NULL DEFAULT '',
    alvo_sid              VARCHAR(64)  NOT NULL DEFAULT '',
    alvo_sam              VARCHAR(64)  NOT NULL DEFAULT '',
    alvo_email            VARCHAR(150) NOT NULL DEFAULT '',
    alvo_nome             VARCHAR(150) NOT NULL DEFAULT '',
    antes                 JSON         NULL,
    depois                JSON         NULL,
    justificativa         TEXT         NOT NULL DEFAULT '',
    confirmacao_fontes    INTEGER      NULL,
    origem                VARCHAR(30)  NOT NULL,
    motivo                VARCHAR(300) NOT NULL DEFAULT '',
    CONSTRAINT ck_acesso_eventos_operacao CHECK (operacao IN ('migracao', 'concessao', 'alteracao_de_perfil', 'alteracao_de_permissoes', 'revogacao', 'reativacao')),
    CONSTRAINT ck_acesso_eventos_resultado CHECK (resultado IN ('ok', 'recusado')),
    CONSTRAINT ck_acesso_eventos_quem CHECK (length(trim(administrador_login)) > 0)
);

CREATE INDEX ix_acesso_eventos_em ON acesso_autorizacao_eventos (em);
CREATE INDEX ix_acesso_eventos_alvo ON acesso_autorizacao_eventos (alvo_sid);

-- Ninguém é apagado: a autorização é revogada, nunca excluída.
CREATE TRIGGER trg_acesso_autorizacoes_sem_exclusao
BEFORE DELETE ON acesso_autorizacoes
BEGIN
    SELECT RAISE(ABORT, 'acesso_autorizacoes: autorização não é excluída; use a revogação');
END;

-- A identidade (SID), a origem e a concessão original não mudam; toda alteração avança a versão.
CREATE TRIGGER trg_acesso_autorizacoes_identidade
BEFORE UPDATE ON acesso_autorizacoes
WHEN NEW.sid <> OLD.sid OR NEW.id <> OLD.id OR NEW.versao <> OLD.versao + 1
BEGIN
    SELECT RAISE(ABORT, 'acesso_autorizacoes: o SID não muda e toda alteração avança a versão em 1');
END;

-- O histórico administrativo é só de acréscimo.
CREATE TRIGGER trg_acesso_eventos_sem_alteracao
BEFORE UPDATE ON acesso_autorizacao_eventos
BEGIN
    SELECT RAISE(ABORT, 'acesso_autorizacao_eventos: o histórico não pode ser alterado');
END;

CREATE TRIGGER trg_acesso_eventos_sem_exclusao
BEFORE DELETE ON acesso_autorizacao_eventos
BEGIN
    SELECT RAISE(ABORT, 'acesso_autorizacao_eventos: o histórico não pode ser excluído');
END;
