-- Reversão da migração 0060 (0.6.0 → esquema da 0.5.0).
-- Executada SOMENTE pelo executor (app/migracoes.reverter), que antes:
--   * recusa se houver importação confirmada, origem registrada ou confirmação inacabada;
--   * faz backup do banco; e depois confere que as tabelas existentes ficaram idênticas.
-- Os gatilhos e índices das tabelas novas são removidos junto com elas.
DROP TABLE artefato_origens;
DROP TABLE importacao_itens;
DROP TABLE importacoes;
