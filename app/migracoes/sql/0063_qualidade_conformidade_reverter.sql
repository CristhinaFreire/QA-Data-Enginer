-- Reversão da migração 0063 (volta ao esquema 62).
-- Executada SOMENTE pelo executor (app/migracoes.reverter), que antes recusa se houver política, avaliação, revisão ou
-- parecer registrado (para não perder o histórico das avaliações) e faz backup do banco.
-- Os gatilhos e índices das tabelas novas são removidos junto com elas.
DROP TABLE qualidade_pareceres;
DROP TABLE qualidade_revisoes;
DROP TABLE qualidade_avaliacoes;
DROP TABLE qualidade_politicas;
