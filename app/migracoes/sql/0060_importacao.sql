-- =====================================================================================
-- Migração 0060 — versão 0.6.0 — Importação assistida de projetos (pacote local)
-- Dialeto: SQLite. Mudança ADITIVA: 3 tabelas novas, seus índices e gatilhos de integridade.
-- Nenhuma tabela existente é alterada (nem colunas, nem índices, nem gatilhos sobre elas).
-- Aplicada SOMENTE pelo executor explícito (app/migracoes, tools/migrar_banco.py), dentro de uma
-- transação; o executor também grava PRAGMA user_version = 60. Não editar depois de aplicada:
-- mudanças futuras entram como nova migração numerada (0070_..., etc.).
-- =====================================================================================

-- 1) Sessão de importação --------------------------------------------------------------
CREATE TABLE importacoes (
    id                  INTEGER       NOT NULL PRIMARY KEY,
    modo                VARCHAR(20)   NOT NULL DEFAULT 'novo_projeto',
    projeto_id          INTEGER       NULL REFERENCES projetos(id) ON DELETE SET NULL,
    nome_projeto        VARCHAR(200)  NOT NULL,
    entidade            VARCHAR(30)   NOT NULL DEFAULT 'QA Local',
    responsavel         VARCHAR(120)  NOT NULL DEFAULT '',
    descricao           TEXT          NOT NULL DEFAULT '',
    fonte               VARCHAR(20)   NOT NULL DEFAULT 'pacote_local',
    estado              VARCHAR(20)   NOT NULL DEFAULT 'em_revisao',
    pacote_nome         VARCHAR(500)  NOT NULL,
    pacote_tipo         VARCHAR(10)   NOT NULL,
    pacote_sha256       CHAR(64)      NOT NULL,
    pacote_tamanho      INTEGER       NOT NULL DEFAULT 0,
    pacote_caminho      VARCHAR(1000) NULL,
    ref_origem            VARCHAR(100)  NULL,
    link_diretorio     VARCHAR(2000) NULL,
    resumo              JSON          NOT NULL DEFAULT '{}',
    criado_por          VARCHAR(120)  NOT NULL DEFAULT '',
    criado_em           DATETIME      NOT NULL,
    atualizado_em       DATETIME      NOT NULL,
    confirmado_por      VARCHAR(120)  NULL,
    confirmado_em       DATETIME      NULL,
    encerrado_em        DATETIME      NULL,
    CONSTRAINT ck_importacoes_modo   CHECK (modo IN ('novo_projeto', 'projeto_existente')),
    CONSTRAINT ck_importacoes_fonte  CHECK (fonte IN ('pacote_local', 'origem externa', 'diretório externo')),
    CONSTRAINT ck_importacoes_estado CHECK (estado IN ('em_revisao', 'confirmada', 'cancelada', 'expirada', 'falhou')),
    CONSTRAINT ck_importacoes_pacote CHECK (pacote_tipo IN ('zip', 'pasta')),
    CONSTRAINT ck_importacoes_confirmada CHECK (estado <> 'confirmada' OR confirmado_em IS NOT NULL)
);
CREATE INDEX ix_importacoes_projeto ON importacoes (projeto_id);
CREATE INDEX ix_importacoes_estado  ON importacoes (estado, criado_em);
CREATE INDEX ix_importacoes_pacote  ON importacoes (pacote_sha256);

-- 2) Itens do pacote (prévia + decisão humana) -----------------------------------------
CREATE TABLE importacao_itens (
    id                        INTEGER       NOT NULL PRIMARY KEY,
    importacao_id             INTEGER       NOT NULL REFERENCES importacoes(id) ON DELETE CASCADE,
    caminho_origem            VARCHAR(1000) NOT NULL,
    chave_origem              VARCHAR(1000) NOT NULL,
    nome                      VARCHAR(500)  NOT NULL,
    pasta_origem              VARCHAR(1000) NOT NULL DEFAULT '',
    indice_pacote             INTEGER       NOT NULL,
    extensao                  VARCHAR(20)   NOT NULL DEFAULT '',
    tamanho_bytes             INTEGER       NOT NULL DEFAULT 0,
    sha256                    CHAR(64)      NULL,
    modificado_em_origem      DATETIME      NULL,
    tipo_detectado            VARCHAR(40)   NOT NULL DEFAULT 'desconhecido',
    confianca_deteccao        VARCHAR(10)   NOT NULL DEFAULT 'baixa',
    prioridade                SMALLINT      NOT NULL DEFAULT 3,
    situacao                  VARCHAR(30)   NOT NULL,
    duplicado_de_item_id      INTEGER       NULL REFERENCES importacao_itens(id) ON DELETE SET NULL,
    duplicado_de_artefato_id  INTEGER       NULL REFERENCES artefatos(id) ON DELETE SET NULL,
    origem_anterior_id        INTEGER       NULL REFERENCES artefato_origens(id) ON DELETE SET NULL,
    sugestao                  VARCHAR(10)   NOT NULL,
    motivo_sugestao           VARCHAR(500)  NOT NULL DEFAULT '',
    decisao                   VARCHAR(10)   NOT NULL DEFAULT 'pendente',
    motivo_decisao            VARCHAR(500)  NOT NULL DEFAULT '',
    decidido_por              VARCHAR(120)  NULL,
    decidido_em               DATETIME      NULL,
    resultado                 VARCHAR(20)   NULL,
    artefato_id               INTEGER       NULL REFERENCES artefatos(id) ON DELETE SET NULL,
    mensagem                  TEXT          NOT NULL DEFAULT '',
    CONSTRAINT uq_importacao_itens_indice UNIQUE (importacao_id, indice_pacote),
    CONSTRAINT ck_importacao_itens_situacao CHECK (situacao IN (
        'novo', 'versao_nova', 'ja_importado', 'duplicado_no_pacote', 'duplicado_no_projeto',
        'nao_suportado', 'acima_do_limite', 'inseguro', 'erro_leitura')),
    CONSTRAINT ck_importacao_itens_sugestao CHECK (sugestao IN ('incluir', 'excluir')),
    CONSTRAINT ck_importacao_itens_decisao  CHECK (decisao IN ('pendente', 'incluir', 'excluir')),
    CONSTRAINT ck_importacao_itens_bloqueio CHECK (
        decisao <> 'incluir' OR situacao NOT IN ('inseguro', 'acima_do_limite', 'erro_leitura')),
    CONSTRAINT ck_importacao_itens_resultado CHECK (resultado IS NULL OR resultado IN ('importado', 'ignorado', 'falhou')),
    CONSTRAINT ck_importacao_itens_prioridade CHECK (prioridade BETWEEN 1 AND 3)
);
CREATE INDEX ix_importacao_itens_sessao   ON importacao_itens (importacao_id, situacao);
CREATE INDEX ix_importacao_itens_chave    ON importacao_itens (importacao_id, chave_origem);
CREATE INDEX ix_importacao_itens_sha256   ON importacao_itens (sha256);
CREATE INDEX ix_importacao_itens_artefato ON importacao_itens (artefato_id);

-- 3) Origem e versão dos artefatos importados ------------------------------------------
CREATE TABLE artefato_origens (
    id                    INTEGER       NOT NULL PRIMARY KEY,
    artefato_id           INTEGER       NOT NULL REFERENCES artefatos(id) ON DELETE CASCADE,
    projeto_id            INTEGER       NOT NULL REFERENCES projetos(id) ON DELETE CASCADE,
    importacao_id         INTEGER       NULL REFERENCES importacoes(id) ON DELETE SET NULL,
    importacao_item_id    INTEGER       NULL REFERENCES importacao_itens(id) ON DELETE SET NULL,
    fonte                 VARCHAR(20)   NOT NULL,
    chave_origem          VARCHAR(1000) NOT NULL,
    caminho_origem        VARCHAR(1000) NOT NULL DEFAULT '',
    url_origem            VARCHAR(2000) NULL,
    versao_origem         VARCHAR(200)  NULL,
    numero_versao         INTEGER       NOT NULL DEFAULT 1,
    versao_anterior_id    INTEGER       NULL REFERENCES artefato_origens(id) ON DELETE SET NULL,
    sha256                CHAR(64)      NOT NULL,
    tamanho_bytes         INTEGER       NOT NULL DEFAULT 0,
    modificado_em_origem  DATETIME      NULL,
    obtido_em             DATETIME      NOT NULL,
    obtido_por            VARCHAR(120)  NOT NULL DEFAULT '',
    CONSTRAINT uq_artefato_origens_artefato UNIQUE (artefato_id),
    CONSTRAINT uq_artefato_origens_versao   UNIQUE (projeto_id, fonte, chave_origem, numero_versao),
    CONSTRAINT ck_artefato_origens_fonte    CHECK (fonte IN ('pacote_local', 'origem externa', 'diretório externo')),
    CONSTRAINT ck_artefato_origens_numero   CHECK (numero_versao >= 1),
    CONSTRAINT ck_artefato_origens_anterior CHECK (versao_anterior_id IS NULL OR versao_anterior_id <> id)
);
CREATE INDEX ix_artefato_origens_chave  ON artefato_origens (projeto_id, fonte, chave_origem);
CREATE INDEX ix_artefato_origens_sha256 ON artefato_origens (sha256);
CREATE INDEX ix_artefato_origens_sessao ON artefato_origens (importacao_id);

-- =====================================================================================
-- Gatilhos de integridade. Todos ficam nas TABELAS NOVAS (nenhum gatilho em tabela existente).
-- =====================================================================================

-- [1] projeto da origem = projeto do artefato (projetos não trocam artefatos: a aplicação nunca
--     altera artefatos.projeto_id; a verificação de consistência confere isso periodicamente).
CREATE TRIGGER trg_origens_projeto_artefato BEFORE INSERT ON artefato_origens
WHEN NEW.projeto_id IS NOT (SELECT a.projeto_id FROM artefatos a WHERE a.id = NEW.artefato_id)
BEGIN SELECT RAISE(ABORT, 'artefato_origens: projeto_id difere do projeto do artefato'); END;

-- a sessão e o item, quando informados, pertencem ao mesmo projeto / à mesma sessão
CREATE TRIGGER trg_origens_sessao_projeto BEFORE INSERT ON artefato_origens
WHEN NEW.importacao_id IS NOT NULL
 AND NEW.projeto_id IS NOT (SELECT i.projeto_id FROM importacoes i WHERE i.id = NEW.importacao_id)
BEGIN SELECT RAISE(ABORT, 'artefato_origens: importacao_id pertence a outro projeto'); END;

CREATE TRIGGER trg_origens_item_sessao BEFORE INSERT ON artefato_origens
WHEN NEW.importacao_item_id IS NOT NULL
 AND NEW.importacao_id IS NOT (SELECT it.importacao_id FROM importacao_itens it WHERE it.id = NEW.importacao_item_id)
BEGIN SELECT RAISE(ABORT, 'artefato_origens: importacao_item_id pertence a outra sessão'); END;

-- [2] sequência de versões: número = maior existente da mesma identidade + 1
CREATE TRIGGER trg_origens_sequencia BEFORE INSERT ON artefato_origens
WHEN NEW.numero_versao <> 1 + COALESCE((SELECT MAX(o.numero_versao) FROM artefato_origens o
        WHERE o.projeto_id = NEW.projeto_id AND o.fonte = NEW.fonte AND o.chave_origem = NEW.chave_origem), 0)
BEGIN SELECT RAISE(ABORT, 'artefato_origens: numero_versao fora de sequência'); END;

-- [2] a versão anterior é exatamente a versão N-1 da MESMA identidade (projeto, fonte, chave); v1 não tem anterior
CREATE TRIGGER trg_origens_anterior BEFORE INSERT ON artefato_origens
WHEN (NEW.numero_versao = 1 AND NEW.versao_anterior_id IS NOT NULL)
  OR (NEW.numero_versao > 1 AND NEW.versao_anterior_id IS NOT (SELECT o.id FROM artefato_origens o
        WHERE o.projeto_id = NEW.projeto_id AND o.fonte = NEW.fonte AND o.chave_origem = NEW.chave_origem
          AND o.numero_versao = NEW.numero_versao - 1))
BEGIN SELECT RAISE(ABORT, 'artefato_origens: versao_anterior_id não é a versão anterior da mesma origem'); END;

-- [2] origens são imutáveis: impede reescrever identidade/versão (e, com isso, qualquer ciclo por UPDATE)
CREATE TRIGGER trg_origens_imutavel BEFORE UPDATE OF
    artefato_id, projeto_id, fonte, chave_origem, caminho_origem, url_origem, versao_origem,
    numero_versao, sha256, tamanho_bytes, modificado_em_origem, obtido_em, obtido_por ON artefato_origens
BEGIN SELECT RAISE(ABORT, 'artefato_origens é imutável'); END;

-- vínculos só podem ser ANULADOS (é o que ON DELETE SET NULL faz); nunca redirecionados
CREATE TRIGGER trg_origens_vinculos BEFORE UPDATE OF versao_anterior_id, importacao_id, importacao_item_id ON artefato_origens
WHEN (NEW.versao_anterior_id IS NOT NULL AND NEW.versao_anterior_id IS NOT OLD.versao_anterior_id)
  OR (NEW.importacao_id IS NOT NULL AND NEW.importacao_id IS NOT OLD.importacao_id)
  OR (NEW.importacao_item_id IS NOT NULL AND NEW.importacao_item_id IS NOT OLD.importacao_item_id)
BEGIN SELECT RAISE(ABORT, 'artefato_origens: vínculos não podem ser redirecionados'); END;

-- itens: duplicidade e versão anterior apontam para dentro da própria sessão / do próprio projeto
CREATE TRIGGER trg_itens_dup_item BEFORE INSERT ON importacao_itens
WHEN NEW.duplicado_de_item_id IS NOT NULL
 AND NEW.importacao_id IS NOT (SELECT it.importacao_id FROM importacao_itens it WHERE it.id = NEW.duplicado_de_item_id)
BEGIN SELECT RAISE(ABORT, 'importacao_itens: duplicado_de_item_id é de outra sessão'); END;

CREATE TRIGGER trg_itens_dup_artefato BEFORE INSERT ON importacao_itens
WHEN NEW.duplicado_de_artefato_id IS NOT NULL
 AND (SELECT a.projeto_id FROM artefatos a WHERE a.id = NEW.duplicado_de_artefato_id)
     IS NOT (SELECT i.projeto_id FROM importacoes i WHERE i.id = NEW.importacao_id)
BEGIN SELECT RAISE(ABORT, 'importacao_itens: duplicado_de_artefato_id é de outro projeto'); END;

CREATE TRIGGER trg_itens_origem_anterior BEFORE INSERT ON importacao_itens
WHEN NEW.origem_anterior_id IS NOT NULL
 AND (SELECT o.projeto_id FROM artefato_origens o WHERE o.id = NEW.origem_anterior_id)
     IS NOT (SELECT i.projeto_id FROM importacoes i WHERE i.id = NEW.importacao_id)
BEGIN SELECT RAISE(ABORT, 'importacao_itens: origem_anterior_id é de outro projeto'); END;

-- [1] o artefato resultante pertence ao projeto da sessão
CREATE TRIGGER trg_itens_artefato_projeto BEFORE UPDATE OF artefato_id ON importacao_itens
WHEN NEW.artefato_id IS NOT NULL
 AND (SELECT a.projeto_id FROM artefatos a WHERE a.id = NEW.artefato_id)
     IS NOT (SELECT i.projeto_id FROM importacoes i WHERE i.id = NEW.importacao_id)
BEGIN SELECT RAISE(ABORT, 'importacao_itens: artefato_id é de outro projeto'); END;

-- decisões só enquanto a sessão está em revisão
CREATE TRIGGER trg_itens_decisao_aberta BEFORE UPDATE OF decisao ON importacao_itens
WHEN NEW.decisao IS NOT OLD.decisao
 AND (SELECT i.estado FROM importacoes i WHERE i.id = NEW.importacao_id) <> 'em_revisao'
BEGIN SELECT RAISE(ABORT, 'importacao_itens: sessão encerrada não aceita decisões'); END;

-- [5] sessões: estados finais são definitivos; confirmada com artefatos não pode ser apagada
CREATE TRIGGER trg_importacoes_estado BEFORE UPDATE OF estado ON importacoes
WHEN OLD.estado <> 'em_revisao' AND NEW.estado IS NOT OLD.estado
BEGIN SELECT RAISE(ABORT, 'importacoes: estado final não pode ser alterado'); END;

CREATE TRIGGER trg_importacoes_protege_confirmada BEFORE DELETE ON importacoes
WHEN OLD.estado = 'confirmada' AND EXISTS (SELECT 1 FROM artefato_origens o WHERE o.importacao_id = OLD.id)
BEGIN SELECT RAISE(ABORT, 'importacoes: importação confirmada com artefatos não pode ser excluída'); END;
