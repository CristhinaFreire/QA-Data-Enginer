"""Perfil mínimo de cada rota. É a ÚNICA tabela de autorização; a interface só acompanha.

Negação por padrão: rota de gravação que não estiver na tabela exige Administrador. ``tests/test_acesso_politica.py``
percorre todas as rotas da aplicação e falha se alguma gravação ficar sem classificação explícita.
Os caminhos são os que vêm depois de ``/api``.
"""
from __future__ import annotations

import re

from .perfis import ADMIN, ANALISTA, APROVADORES, CAP_QUALIDADE, CAP_REGRAS, GESTOR, NIVEL, SENIOR

# Capacidade explícita (não é nível): aprovar, rejeitar, devolver e validar tecnicamente regras. Só Sênior e Gestor de
# Governança (``perfis.APROVADORES``). O Administrador NÃO a tem: continua consultando, cadastrando e propondo.
APROVADOR = "aprovador_de_regras"
# MVP 1.2: decidir a política do Quality Gate, registrar revisão humana e emitir parecer é capacidade SEPARADA da aprovação
# de regras. Na autorização individual, as duas são permissões da PESSOA (``seguranca.autorizacoes``); na política do
# MVP 1.1, as duas continuam sendo do perfil Sênior ou Gestor de Governança.
DECISOR_QUALIDADE = "decisor_de_qualidade"
CAPACIDADE = {APROVADOR: CAP_REGRAS, DECISOR_QUALIDADE: CAP_QUALIDADE}

SEGUROS = ("GET", "HEAD", "OPTIONS")
N = r"\d+"
S = r"[^/]+"

# (métodos, expressão do caminho, perfil mínimo, operação registrada na auditoria)
REGRAS: list[tuple[tuple[str, ...], str, str, str]] = [
    # --- consulta restrita ao Administrador
    (("GET",), r"/acesso/auditoria", ADMIN, "auditoria.consultar"),
    (("GET",), r"/acesso/permissoes", ADMIN, "permissoes.consultar"),
    (("GET",), r"/integracoes/auditoria", ADMIN, "auditoria.integracoes.consultar"),
    # --- gerenciamento de permissões
    (("PUT",), r"/acesso/permissoes", ADMIN, "permissoes.alterar"),
    # --- Gestão Administrativa de Acessos e Dashboard Administrativo (MVP 1.2): tudo exclusivo do Administrador
    (("GET",), r"/acesso/gestao", ADMIN, "acesso.gestao.consultar"),
    (("GET",), r"/acesso/gestao/pesquisa", ADMIN, "acesso.gestao.pesquisar_diretorio"),
    (("GET",), r"/acesso/gestao/historico", ADMIN, "acesso.gestao.historico"),
    (("GET",), r"/acesso/gestao/matriz", ADMIN, "acesso.gestao.matriz"),
    (("POST",), r"/acesso/gestao/concessoes", ADMIN, "acesso.concessao"),
    (("PUT",), rf"/acesso/gestao/usuarios/{S}/perfil", ADMIN, "acesso.alteracao_de_perfil"),
    (("PUT",), rf"/acesso/gestao/usuarios/{S}/permissoes", ADMIN, "acesso.alteracao_de_permissoes"),
    (("POST",), rf"/acesso/gestao/usuarios/{S}/revogacao", ADMIN, "acesso.revogacao"),
    (("POST",), rf"/acesso/gestao/usuarios/{S}/reativacao", ADMIN, "acesso.reativacao"),
    (("GET",), r"/administracao/painel", ADMIN, "painel_administrativo.consultar"),
    (("GET",), r"/administracao/painel/exportar", ADMIN, "painel_administrativo.exportar"),
    # --- projetos e artefatos
    (("POST",), r"/projetos", ANALISTA, "projeto.criar"),
    (("PUT",), rf"/projetos/{N}", ANALISTA, "projeto.alterar"),
    (("DELETE",), rf"/projetos/{N}", ADMIN, "projeto.excluir"),
    (("POST",), rf"/projetos/{N}/artefatos", ANALISTA, "artefato.enviar"),
    (("POST",), r"/avulsos", ANALISTA, "avulso.abrir"),
    (("POST",), rf"/artefatos/{N}/reprocessar", ANALISTA, "artefato.reprocessar"),
    (("DELETE",), rf"/artefatos/{N}", ANALISTA, "artefato.excluir"),
    # --- análises (QA) e descoberta de padrões
    (("POST",), rf"/projetos/{N}/analises", ANALISTA, "analise.executar"),
    (("POST",), rf"/projetos/{N}/analises-enriquecidas", ANALISTA, "analise.executar_enriquecida"),
    (("POST",), r"/descobertas", ANALISTA, "descoberta_padroes.executar"),
    # --- importação e uso das integrações existentes
    (("POST",), r"/importacoes", ANALISTA, "importacao.criar"),
    (("PUT",), rf"/importacoes/{N}/decisoes", ANALISTA, "importacao.decidir"),
    (("POST",), rf"/importacoes/{N}/aplicar-sugestoes", ANALISTA, "importacao.aplicar_sugestoes"),
    (("POST",), rf"/importacoes/{N}/confirmar", ANALISTA, "importacao.confirmar"),
    (("POST",), rf"/importacoes/{N}/cancelar", ANALISTA, "importacao.cancelar"),
    (("POST",), rf"/integracoes/origem externa/projetos/{S}/descoberta", ANALISTA, "origem externa.descobrir_documentos"),
    (("POST",), rf"/integracoes/origem externa/projetos/{S}/resumo", ANALISTA, "origem externa.resumo"),
    (("POST",), r"/integracoes/descobertas", ANALISTA, "integracao.descobrir"),
    # --- fontes vinculadas ao projeto (MVP 1.1, decisão D3 de 27/11/2026): quem pode alterar o projeto pode vincular
    (("POST",), rf"/projetos/{N}/fontes", ANALISTA, "fonte.vincular"),
    (("PUT",), rf"/projetos/{N}/fontes/{N}", ANALISTA, "fonte.alterar"),
    (("POST",), rf"/projetos/{N}/fontes/{N}/encerramento", ANALISTA, "fonte.encerrar"),
    (("POST",), rf"/projetos/{N}/fontes/{N}/descoberta", ANALISTA, "fonte.descobrir"),
    # pasta sugerida pelo nome (ou achada na pesquisa manual) e CONFIRMADA pela pessoa: mesmo critério das fontes do projeto (D3)
    (("POST",), rf"/integracoes/origem externa/projetos/{S}/vinculo-por-escolha", ANALISTA, "origem externa.vinculo_por_escolha"),
    (("POST",), rf"/integracoes/descobertas/{S}/relacionados", ANALISTA, "integracao.relacionados"),   # só leitura
    (("POST",), rf"/integracoes/descobertas/{S}/importacao", ANALISTA, "integracao.importar"),
    # --- Qualidade e Conformidade (MVP 1.1, decisões de 30/11/2026): consultar e exportar prévias é leitura (quem vê o projeto);
    #     reaplicar a política vigente a uma execução — Analista; propor política — Sênior, Gestor e Administrador;
    #     aprovar política, registrar revisão humana e emitir parecer — SÓ quem tem a capacidade de aprovação
    (("POST",), rf"/analises/{N}/qualidade", ANALISTA, "qualidade.reaplicar_politica"),
    (("POST",), r"/qualidade/politicas", GESTOR, "qualidade.politica.propor"),
    (("POST",), rf"/qualidade/politicas/{N}/decisao", DECISOR_QUALIDADE, "qualidade.politica.decidir"),
    (("POST",), rf"/qualidade/avaliacoes/{N}/revisoes", DECISOR_QUALIDADE, "qualidade.revisar"),
    (("POST",), rf"/qualidade/avaliacoes/{N}/pareceres", DECISOR_QUALIDADE, "qualidade.emitir_parecer"),
    # --- configuração de integrações (Administrador)
    (("POST",), rf"/integracoes/{S}/testar", ADMIN, "integracao.testar"),
    (("PUT", "DELETE"), rf"/integracoes/origem externa/projetos/{S}/vinculo-manual", ADMIN, "origem externa.vinculo_manual"),
    (("POST",), r"/exemplos/carregar", ADMIN, "exemplos.carregar"),
    # --- Padrões e Regras: cadastro e proposta para Sênior, Gestor de Governança e Administrador;
    #     avaliação (aprovar, rejeitar, devolver) e validação técnica SÓ para quem tem a capacidade de aprovação
    (("POST",), r"/governanca/propostas", GESTOR, "regra.cadastrar"),
    (("POST",), r"/governanca/teste-criterio", GESTOR, "regra.testar_criterio"),   # só cálculo: nada é gravado
    (("POST",), rf"/governanca/regras/{N}/revisoes", GESTOR, "regra.propor_alteracao"),
    (("POST",), rf"/governanca/regras/{N}/revisoes/{S}/avaliacao", APROVADOR, "regra.avaliar_proposta"),
    (("POST",), rf"/governanca/regras/{N}/avaliacao", APROVADOR, "regra.avaliar"),
    (("POST",), rf"/governanca/regras/{N}/validacao-tecnica", APROVADOR, "regra.validar_tecnicamente"),
    (("POST",), rf"/descobertas/{N}/achados/{N}/regra", GESTOR, "regra.cadastrar_da_descoberta"),
    # caminhos antigos de regras (bloqueados por padrão pelo próprio programa); se reabertos, também só Gestor
    (("POST",), r"/regras", GESTOR, "regra.antigo.criar"),
    (("POST",), r"/regras/importar", GESTOR, "regra.antigo.importar"),
    (("PUT",), rf"/regras/{N}", GESTOR, "regra.alterar"),
    (("POST",), rf"/regras/{N}/status", APROVADOR, "regra.antigo.status"),
    (("POST",), rf"/regras/{N}/ativacao", GESTOR, "regra.antigo.ativacao"),
    (("POST",), rf"/regras/{N}/revisoes/{S}", APROVADOR, "regra.antigo.decidir_revisao"),
]
_COMPILADAS = [(m, re.compile(rf"^{p}/?$"), perfil, op) for m, p, perfil, op in REGRAS]


def classificar(metodo: str, caminho_api: str) -> tuple[str, str, bool]:
    """(perfil mínimo, operação, classificada explicitamente?) para um caminho sem o prefixo ``/api``."""
    metodo = metodo.upper()
    for metodos, rx, perfil, op in _COMPILADAS:
        if metodo in metodos and rx.match(caminho_api):
            return perfil, op, True
    if metodo in SEGUROS:
        return ANALISTA, "consulta", True
    return ADMIN, "gravacao.nao_classificada", False


def permitido(perfil: str, minimo: str, ident=None) -> bool:
    """``ident`` (a identidade autenticada) decide as capacidades individuais; sem ela vale a política do MVP 1.1."""
    if minimo in CAPACIDADE:
        return ident.pode(CAPACIDADE[minimo]) if ident is not None else perfil in APROVADORES
    return NIVEL.get(perfil, 0) >= NIVEL[minimo]


def permissoes(perfil: str, ident=None) -> dict:
    """Resumo para a interface esconder o que o backend já recusaria."""
    n = NIVEL.get(perfil, 0)
    aprova = ident.pode(CAP_REGRAS) if ident is not None else perfil in APROVADORES
    decide = ident.pode(CAP_QUALIDADE) if ident is not None else perfil in APROVADORES
    individual = bool(ident is not None and ident.individual)
    return {"projetos": n >= 1, "importacoes": n >= 1, "analises": n >= 1, "excluir_artefato": n >= 1,
            "regras_gravar": n >= 2, "regras_aprovar": aprova, "qualidade_decidir": decide, "excluir_projeto": n >= 3,
            "integracoes_configurar": n >= 3, "auditoria": n >= 3, "permissoes": n >= 3, "administrar": n >= 3,
            "gestao_de_acessos": n >= 3 and individual, "painel_administrativo": n >= 3}


GRUPOS_DA_MATRIZ = (
    ("Projetos, artefatos, importações e análises", ("projeto.criar", "projeto.alterar", "artefato.enviar", "artefato.excluir", "analise.executar",
                                                      "importacao.criar", "importacao.confirmar", "integracao.descobrir", "fonte.vincular",
                                                      "qualidade.reaplicar_politica")),
    ("Regras: cadastrar e propor alteração", ("regra.cadastrar", "regra.propor_alteracao", "regra.cadastrar_da_descoberta", "regra.testar_criterio")),
    ("Regras: avaliar (aprovar, rejeitar, devolver para ajustes)", ("regra.avaliar", "regra.avaliar_proposta")),
    ("Regras: validação técnica (habilitação técnica no QA)", ("regra.validar_tecnicamente",)),
    ("Qualidade: propor política do Quality Gate", ("qualidade.politica.propor",)),
    ("Qualidade: decidir política, registrar revisão humana e emitir parecer", ("qualidade.politica.decidir", "qualidade.revisar", "qualidade.emitir_parecer")),
    ("Excluir projeto", ("projeto.excluir",)),
    ("Integrações: testar e vínculo manual", ("integracao.testar", "origem externa.vinculo_manual")),
    ("Auditoria e permissões: consultar", ("auditoria.consultar", "permissoes.consultar")),
    ("Gestão de Acessos: conceder, alterar, revogar e reativar", ("acesso.concessao", "acesso.alteracao_de_perfil", "acesso.alteracao_de_permissoes",
                                                                  "acesso.revogacao", "acesso.reativacao")),
    ("Dashboard Administrativo: consultar e exportar", ("painel_administrativo.consultar", "painel_administrativo.exportar")),
)


def matriz() -> dict:
    """Matriz de perfis e permissões da autorização individual, derivada da própria tabela ``REGRAS`` (não é uma segunda
    fonte de autorização). Valores: "sim", "não" ou "individual" (depende de permissão concedida à pessoa)."""
    from .autorizacoes import NAO_DEPENDE_DE_PERMISSAO, OPERACOES_DA_PERMISSAO, PERFIS, PERFIS_QUE_PODEM_RECEBER_PERMISSAO, PERMISSOES, ROTULO_PERFIL
    minimo_de = {op: perfil for _, _, perfil, op in REGRAS}
    linhas = []
    for titulo, ops in GRUPOS_DA_MATRIZ:
        minimos = {minimo_de[o] for o in ops}
        assert len(minimos) == 1, (titulo, minimos)        # um grupo da matriz nunca mistura exigências diferentes
        m = minimos.pop()
        if m in CAPACIDADE:
            celulas = {p: ("individual" if p in PERFIS_QUE_PODEM_RECEBER_PERMISSAO else "não") for p in PERFIS}
            exige = PERMISSOES[CAPACIDADE[m]]
        else:
            celulas = {p: ("sim" if NIVEL[p] >= NIVEL[m] else "não") for p in PERFIS}
            exige = ""
        linhas.append({"operacao": titulo, "operacoes_auditadas": list(ops), "permissao_individual": CAPACIDADE.get(m, ""), "exige": exige, "perfis": celulas})
    return {"perfis": [{"id": p, "rotulo": ROTULO_PERFIL[p]} for p in PERFIS], "linhas": linhas,
            "permissoes_individuais": [{"id": k, "rotulo": v, "operacoes": OPERACOES_DA_PERMISSAO[k],
                                        "perfis_que_podem_receber": sorted(PERFIS_QUE_PODEM_RECEBER_PERMISSAO)} for k, v in PERMISSOES.items()],
            "nao_depende_de_permissao": NAO_DEPENDE_DE_PERMISSAO,
            "observacoes": ["Consultas (leitura) estão disponíveis a todo usuário autorizado, salvo as administrativas indicadas.",
                            "Nenhum perfil concede sozinho a aprovação de regras nem a decisão de qualidade: são permissões individuais, "
                            "concedidas pelo Administrador com justificativa, e só Coordenador e Sênior podem recebê-las.",
                            "O Administrador administra a aplicação, cadastra e propõe regras e consulta avaliações; não aprova regras nem emite parecer.",
                            "Aprovar uma regra não a habilita no QA: a habilitação depende da validação técnica e dos demais critérios existentes.",
                            "Ninguém altera o próprio perfil nem as próprias permissões de governança: depende de outro Administrador."]}
