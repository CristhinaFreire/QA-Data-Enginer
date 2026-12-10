-- Reversão da migração 0064 (volta ao esquema 63).
-- Executada SOMENTE pelo executor (app/migracoes.reverter), que antes recusa se houver autorização ou evento registrado
-- (para não perder a política de acesso nem o histórico administrativo) e faz backup do banco.
-- Os gatilhos e índices das tabelas novas são removidos junto com elas.
DROP TABLE acesso_autorizacao_eventos;
DROP TABLE acesso_autorizacoes;
