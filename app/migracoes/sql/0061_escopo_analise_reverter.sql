-- Reversão da migração 0061 (volta ao esquema 60).
-- Executada SOMENTE pelo executor (app/migracoes.reverter), que antes recusa se houver agrupamento avulso ou escopo
-- de execução registrado (para não perder o histórico das análises) e faz backup do banco.
-- Os gatilhos e índices das tabelas novas são removidos junto com elas.
DROP TABLE analise_artefatos;
DROP TABLE lotes_avulsos;
