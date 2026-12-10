"""Controle de acesso: identidade corporativa (repassada pelo IIS), perfis e auditoria.

Desligado por padrão (``ACESSO_MODO=desligado``): a aplicação se comporta como a baseline do MVP 1.0.
Com ``ACESSO_MODO=ligado``, todo pedido passa por ``camada.CamadaDeAcesso``:

  1. só é aceito o pedido que traz o segredo compartilhado com o proxy autenticado (IIS);
  2. o login do Windows vem do cabeçalho que o proxy SOBRESCREVE; nada enviado pelo navegador é identidade;
  3. a entrada na aplicação e o perfil saem de ``segredos/perfis_acesso.json`` (``perfis``), com o e-mail corporativo
     resolvido no Active Directory por consulta somente leitura (``diretorio``);
  4. a tabela ``politica`` diz o perfil mínimo de cada rota (negação por padrão nas gravações);
  5. acessos, gravações, recusas e mudanças de permissão ficam em ``data/auditoria/acessos-AAAAMM.jsonl``.

Nada aqui altera os agentes, o motor de QA, as regras, o banco ou as migrações.
"""
