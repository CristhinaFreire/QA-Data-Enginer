# Skills de interpretação

Skill que orienta o Claude na interpretação documental (já incluída, com o Padrão de Nomenclatura · ODI e Oracle — proposta v0.1):

```
skills/
└── qa_local-oracle-odi/
    └── SKILL.md
```

- A skill só é usada quando a IA está habilitada **e** autorizada
  (`LLM_PROVIDER=anthropic`, chave em variável de ambiente e `LLM_AUTORIZADO_DADOS_CORPORATIVOS=true`).
- Sem IA, a análise documental continua funcionando de forma determinística; a tela e o log
  informam a limitação e se a skill foi encontrada.
- O conteúdo do `SKILL.md` é enviado como prompt de sistema, seguido das instruções de saída JSON
  definidas em `app/integrations/interpretacao_ia.py`.
- Para usar outro nome ou pasta: `SKILL_DOCUMENTAL` e `SKILLS_DIR` no `.env`.
