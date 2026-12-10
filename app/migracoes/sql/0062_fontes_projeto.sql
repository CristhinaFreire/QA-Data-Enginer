-- Migração 0062 — fontes vinculadas ao projeto (MVP 1.1, autorizada em 27/11/2026).
-- ADITIVA: cria duas tabelas novas; nenhuma tabela, coluna, índice ou gatilho existente é alterado.
--
-- projeto_fontes: vínculo CONFIRMADO POR UMA PESSOA entre um projeto do QA Local e uma fonte externa
--   (projeto origem externa, demanda origem externa ou pasta do diretório externo). Um projeto aceita várias fontes de cada tipo.
--   A identidade é o IDENTIFICADOR ESTÁVEL do sistema de origem (id numérico do projeto ou da issue no origem externa;
--   driveId:itemId no diretório externo) — nunca o nome, a chave ou a URL, que ficam só como rótulo de exibição.
--   Vínculo removido não é apagado: passa a 'encerrado', com autor, data e motivo. Encerrar um vínculo não toca em
--   artefatos, versões, importações nem análises.
-- projeto_fonte_eventos: histórico de associação, alteração e remoção (somente acréscimo).
CREATE TABLE projeto_fontes (
    id                  INTEGER       NOT NULL PRIMARY KEY,
    projeto_id          INTEGER       NOT NULL REFERENCES projetos(id) ON DELETE CASCADE,
    tipo                VARCHAR(20)   NOT NULL,
    identificador       VARCHAR(400)  NOT NULL,
    rotulo              VARCHAR(500)  NOT NULL,
    url                 VARCHAR(2000) NULL,
    detalhes            JSON          NOT NULL DEFAULT '{}',
    origem_vinculo      VARCHAR(30)   NOT NULL,
    simulado            BOOLEAN       NOT NULL DEFAULT 0,
    observacao          VARCHAR(500)  NOT NULL DEFAULT '',
    situacao            VARCHAR(10)   NOT NULL DEFAULT 'ativo',
    confirmado_por      VARCHAR(120)  NOT NULL,
    confirmado_em       DATETIME      NOT NULL,
    encerrado_por       VARCHAR(120)  NULL,
    encerrado_em        DATETIME      NULL,
    motivo_encerramento VARCHAR(500)  NULL,
    CONSTRAINT ck_projeto_fontes_tipo CHECK (tipo IN ('jira_projeto', 'jira_issue', 'sharepoint_pasta')),
    CONSTRAINT ck_projeto_fontes_situacao CHECK (situacao IN ('ativo', 'encerrado')),
    CONSTRAINT ck_projeto_fontes_origem CHECK (origem_vinculo IN ('pesquisa', 'navegacao', 'sugestao', 'manual')),
    CONSTRAINT ck_projeto_fontes_quem CHECK (length(trim(confirmado_por)) > 0 AND length(trim(identificador)) > 0),
    CONSTRAINT ck_projeto_fontes_encerrado CHECK (
        (situacao = 'ativo' AND encerrado_em IS NULL AND encerrado_por IS NULL)
        OR (situacao = 'encerrado' AND encerrado_em IS NOT NULL AND encerrado_por IS NOT NULL))
);
CREATE UNIQUE INDEX uq_projeto_fontes_ativo ON projeto_fontes (projeto_id, tipo, identificador) WHERE situacao = 'ativo';
CREATE INDEX ix_projeto_fontes_projeto ON projeto_fontes (projeto_id, situacao);
CREATE INDEX ix_projeto_fontes_identificador ON projeto_fontes (tipo, identificador);

CREATE TABLE projeto_fonte_eventos (
    id          INTEGER      NOT NULL PRIMARY KEY,
    fonte_id    INTEGER      NOT NULL REFERENCES projeto_fontes(id) ON DELETE CASCADE,
    projeto_id  INTEGER      NOT NULL,
    evento      VARCHAR(20)  NOT NULL,
    usuario     VARCHAR(120) NOT NULL,
    em          DATETIME     NOT NULL,
    dados       JSON         NOT NULL DEFAULT '{}',
    CONSTRAINT ck_projeto_fonte_eventos_evento CHECK (evento IN ('vinculado', 'alterado', 'encerrado'))
);
CREATE INDEX ix_projeto_fonte_eventos_fonte ON projeto_fonte_eventos (fonte_id, id);
CREATE INDEX ix_projeto_fonte_eventos_projeto ON projeto_fonte_eventos (projeto_id, id);

-- A identidade do vínculo e a autoria da confirmação não mudam; vínculo encerrado não volta a ativo (vincula-se de novo).
CREATE TRIGGER trg_projeto_fontes_identidade
BEFORE UPDATE ON projeto_fontes
WHEN NEW.projeto_id <> OLD.projeto_id OR NEW.tipo <> OLD.tipo OR NEW.identificador <> OLD.identificador
     OR NEW.confirmado_por <> OLD.confirmado_por OR NEW.confirmado_em <> OLD.confirmado_em
     OR NEW.origem_vinculo <> OLD.origem_vinculo OR NEW.simulado <> OLD.simulado
BEGIN
    SELECT RAISE(ABORT, 'projeto_fontes: a identidade e a confirmação do vínculo não podem ser alteradas');
END;

CREATE TRIGGER trg_projeto_fontes_encerrado
BEFORE UPDATE ON projeto_fontes
WHEN OLD.situacao = 'encerrado'
BEGIN
    SELECT RAISE(ABORT, 'projeto_fontes: vínculo encerrado não pode ser alterado nem reativado');
END;

CREATE TRIGGER trg_projeto_fonte_eventos_imutavel
BEFORE UPDATE ON projeto_fonte_eventos
BEGIN
    SELECT RAISE(ABORT, 'projeto_fonte_eventos: o histórico dos vínculos não pode ser alterado');
END;
