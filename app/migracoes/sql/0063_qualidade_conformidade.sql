-- Migração 0063 — Qualidade e Conformidade Técnica (MVP 1.1, autorizada em 30/11/2026 para desenvolvimento e homologação).
-- ADITIVA: cria quatro tabelas novas; nenhuma tabela, coluna, índice ou gatilho existente é alterado.
--
-- qualidade_politicas: parâmetros do Quality Gate (pesos, limites, condições de bloqueio), VERSIONADOS. Toda versão nasce
--   'proposta'; só vale depois de aprovada por quem tem capacidade de aprovação; no máximo uma 'aprovada' (a vigente);
--   a anterior passa a 'substituida'. O conteúdo de uma versão nunca muda.
-- qualidade_avaliacoes: resultado da camada de qualidade para UMA análise, com a política aplicada. O campo snapshot traz
--   tudo o que a tela, o Parecer (PDF) e a Matriz (Excel) mostram — unidades de avaliação, verificações complementares,
--   indicadores, classificação, limitações, escopo e rastreabilidade. É IMUTÁVEL: reavaliar gera outro registro.
-- qualidade_revisoes: posição de uma pessoa sobre a avaliação, uma unidade ou uma verificação complementar (só acréscimo).
--   A revisão humana não recalcula indicadores.
-- qualidade_pareceres: emissão FORMAL do Parecer de Conformidade Técnica por quem tem capacidade de aprovação, com número,
--   hashes dos arquivos gerados e a conclusão de quem emitiu (só acréscimo).
CREATE TABLE qualidade_politicas (
    id                  INTEGER      NOT NULL PRIMARY KEY,
    versao              INTEGER      NOT NULL,
    parametros          JSON         NOT NULL,
    hash_parametros     VARCHAR(64)  NOT NULL,
    situacao            VARCHAR(12)  NOT NULL DEFAULT 'proposta',
    justificativa       TEXT         NOT NULL DEFAULT '',
    proposta_por        VARCHAR(120) NOT NULL,
    proposta_em         DATETIME     NOT NULL,
    decidida_por        VARCHAR(120) NULL,
    decidida_em         DATETIME     NULL,
    observacao_decisao  TEXT         NULL,
    CONSTRAINT ck_qualidade_politicas_situacao CHECK (situacao IN ('proposta', 'aprovada', 'rejeitada', 'substituida')),
    CONSTRAINT ck_qualidade_politicas_quem CHECK (length(trim(proposta_por)) > 0 AND versao > 0),
    CONSTRAINT ck_qualidade_politicas_decisao CHECK (
        (situacao = 'proposta' AND decidida_por IS NULL AND decidida_em IS NULL)
        OR (situacao <> 'proposta' AND decidida_por IS NOT NULL AND decidida_em IS NOT NULL))
);
CREATE UNIQUE INDEX uq_qualidade_politicas_versao ON qualidade_politicas (versao);
CREATE UNIQUE INDEX uq_qualidade_politicas_vigente ON qualidade_politicas (situacao) WHERE situacao = 'aprovada';

CREATE TABLE qualidade_avaliacoes (
    id                  INTEGER      NOT NULL PRIMARY KEY,
    analise_id          INTEGER      NOT NULL REFERENCES analises(id) ON DELETE CASCADE,
    projeto_id          INTEGER      NOT NULL,
    sequencia           INTEGER      NOT NULL,
    origem              VARCHAR(20)  NOT NULL,
    avaliacao_base_id   INTEGER      NULL,
    politica_id         INTEGER      NULL REFERENCES qualidade_politicas(id),
    politica_versao     INTEGER      NULL,
    resultado           VARCHAR(20)  NOT NULL,
    ict                 REAL         NULL,
    icv                 REAL         NULL,
    motor_versao        VARCHAR(20)  NOT NULL,
    snapshot            JSON         NOT NULL,
    snapshot_sha256     VARCHAR(64)  NOT NULL,
    criado_por          VARCHAR(120) NOT NULL,
    criado_em           DATETIME     NOT NULL,
    CONSTRAINT ck_qualidade_avaliacoes_origem CHECK (origem IN ('automatica', 'reaplicacao')),
    CONSTRAINT ck_qualidade_avaliacoes_resultado CHECK (
        resultado IN ('apto', 'apto_com_ressalvas', 'nao_apto', 'inconclusivo', 'sem_gate', 'falha')),
    CONSTRAINT ck_qualidade_avaliacoes_gate CHECK (
        (resultado IN ('sem_gate', 'falha')) OR (politica_id IS NOT NULL AND politica_versao IS NOT NULL))
);
CREATE UNIQUE INDEX uq_qualidade_avaliacoes_sequencia ON qualidade_avaliacoes (projeto_id, sequencia);
CREATE INDEX ix_qualidade_avaliacoes_analise ON qualidade_avaliacoes (analise_id, id);

CREATE TABLE qualidade_revisoes (
    id              INTEGER      NOT NULL PRIMARY KEY,
    avaliacao_id    INTEGER      NOT NULL REFERENCES qualidade_avaliacoes(id) ON DELETE CASCADE,
    alvo_tipo       VARCHAR(15)  NOT NULL,
    alvo_chave      VARCHAR(80)  NOT NULL DEFAULT '',
    posicao         VARCHAR(15)  NOT NULL,
    justificativa   TEXT         NOT NULL,
    revisado_por    VARCHAR(120) NOT NULL,
    perfil          VARCHAR(40)  NOT NULL DEFAULT '',
    criado_em       DATETIME     NOT NULL,
    CONSTRAINT ck_qualidade_revisoes_alvo CHECK (alvo_tipo IN ('avaliacao', 'unidade', 'complementar')),
    CONSTRAINT ck_qualidade_revisoes_posicao CHECK (posicao IN ('concordo', 'discordo', 'ressalva', 'observacao')),
    CONSTRAINT ck_qualidade_revisoes_quem CHECK (length(trim(revisado_por)) > 0 AND length(trim(justificativa)) >= 5)
);
CREATE INDEX ix_qualidade_revisoes_avaliacao ON qualidade_revisoes (avaliacao_id, id);

CREATE TABLE qualidade_pareceres (
    id                      INTEGER      NOT NULL PRIMARY KEY,
    avaliacao_id            INTEGER      NOT NULL REFERENCES qualidade_avaliacoes(id) ON DELETE CASCADE,
    numero                  VARCHAR(30)  NOT NULL,
    conclusao               VARCHAR(25)  NOT NULL,
    consideracoes           TEXT         NOT NULL DEFAULT '',
    revisoes_consideradas   JSON         NOT NULL DEFAULT '[]',
    snapshot_sha256         VARCHAR(64)  NOT NULL,
    pdf_sha256              VARCHAR(64)  NOT NULL,
    xlsx_sha256             VARCHAR(64)  NOT NULL,
    pdf_caminho             VARCHAR(500) NOT NULL,
    xlsx_caminho            VARCHAR(500) NOT NULL,
    emitido_por             VARCHAR(120) NOT NULL,
    perfil                  VARCHAR(40)  NOT NULL DEFAULT '',
    emitido_em              DATETIME     NOT NULL,
    CONSTRAINT ck_qualidade_pareceres_conclusao CHECK (conclusao IN ('ratifica', 'ratifica_com_ressalvas', 'nao_ratifica')),
    CONSTRAINT ck_qualidade_pareceres_quem CHECK (length(trim(emitido_por)) > 0)
);
CREATE UNIQUE INDEX uq_qualidade_pareceres_numero ON qualidade_pareceres (numero);
CREATE INDEX ix_qualidade_pareceres_avaliacao ON qualidade_pareceres (avaliacao_id, id);

-- Nenhuma política nasce aprovada.
CREATE TRIGGER trg_qualidade_politicas_nasce_proposta
BEFORE INSERT ON qualidade_politicas
WHEN NEW.situacao <> 'proposta'
BEGIN
    SELECT RAISE(ABORT, 'qualidade_politicas: toda versão da política nasce como proposta');
END;

-- O conteúdo de uma versão não muda: alterar a política é propor outra versão.
CREATE TRIGGER trg_qualidade_politicas_conteudo
BEFORE UPDATE ON qualidade_politicas
WHEN NEW.versao <> OLD.versao OR NEW.parametros <> OLD.parametros OR NEW.hash_parametros <> OLD.hash_parametros
     OR NEW.proposta_por <> OLD.proposta_por OR NEW.proposta_em <> OLD.proposta_em OR NEW.justificativa <> OLD.justificativa
BEGIN
    SELECT RAISE(ABORT, 'qualidade_politicas: o conteúdo de uma versão não pode ser alterado');
END;

-- Transições: proposta -> aprovada | rejeitada; aprovada -> substituida. Rejeitada e substituída são finais.
CREATE TRIGGER trg_qualidade_politicas_transicao
BEFORE UPDATE ON qualidade_politicas
WHEN NEW.situacao <> OLD.situacao
     AND NOT ((OLD.situacao = 'proposta' AND NEW.situacao IN ('aprovada', 'rejeitada'))
              OR (OLD.situacao = 'aprovada' AND NEW.situacao = 'substituida'))
BEGIN
    SELECT RAISE(ABORT, 'qualidade_politicas: transição de situação não permitida');
END;

-- Depois de decidida, a versão só muda de situação (aprovada -> substituida): quem decidiu, quando e a observação ficam.
CREATE TRIGGER trg_qualidade_politicas_decidida
BEFORE UPDATE ON qualidade_politicas
WHEN OLD.situacao <> 'proposta'
     AND (NEW.situacao = OLD.situacao OR NEW.decidida_por <> OLD.decidida_por OR NEW.decidida_em <> OLD.decidida_em
          OR COALESCE(NEW.observacao_decisao, '') <> COALESCE(OLD.observacao_decisao, ''))
BEGIN
    SELECT RAISE(ABORT, 'qualidade_politicas: versão já decidida não pode ser alterada');
END;

CREATE TRIGGER trg_qualidade_avaliacoes_imutavel
BEFORE UPDATE ON qualidade_avaliacoes
BEGIN
    SELECT RAISE(ABORT, 'qualidade_avaliacoes: a avaliação é imutável; reavaliar gera outro registro');
END;

CREATE TRIGGER trg_qualidade_revisoes_imutavel
BEFORE UPDATE ON qualidade_revisoes
BEGIN
    SELECT RAISE(ABORT, 'qualidade_revisoes: a revisão registrada não pode ser alterada');
END;

CREATE TRIGGER trg_qualidade_pareceres_imutavel
BEFORE UPDATE ON qualidade_pareceres
BEGIN
    SELECT RAISE(ABORT, 'qualidade_pareceres: o parecer emitido não pode ser alterado');
END;
