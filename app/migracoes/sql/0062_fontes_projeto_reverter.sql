-- Reversão da migração 0062 (volta ao esquema 61).
-- Executada SOMENTE pelo executor (app/migracoes.reverter), que antes recusa se houver vínculo de fonte registrado
-- (para não perder o histórico das associações) e faz backup do banco.
-- Os gatilhos e índices das tabelas novas são removidos junto com elas.
DROP TABLE projeto_fonte_eventos;
DROP TABLE projeto_fontes;
