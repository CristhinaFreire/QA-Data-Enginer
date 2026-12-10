"""Padrões e Regras — serviço de consulta (SOMENTE LEITURA).

Fluxo simples: descoberta ou documentação → cadastro → avaliação → aprovação → catálogo de regras aprovadas → QA.

Três informações independentes por regra, nunca misturadas:

  situação da regra        pendente | aprovada | rejeitada
                           (vem das avaliações registradas no histórico, vinculadas ao hash da versão avaliada;
                           se o conteúdo muda, a regra volta a pendente e a avaliação anterior fica no histórico)
  situação técnica         sem_validador | parcial | implementado | validado_por_testes
  disponibilidade no QA    nao_integrada | aguardando_validacao_tecnica | apta_futura_integracao

A integração com o QA está BLOQUEADA nesta etapa: nenhuma avaliação muda o que os agentes executam. O que roda hoje
no diagnóstico é informado à parte (``roda_no_diagnostico_hoje``), como fato técnico, não como decisão.

Origens dos dados, sempre identificadas: o banco (regras e histórico), o código (validadores) e dois arquivos de apoio
que NÃO são registros nem decisões — os apontamentos da auditoria técnica de 23/11/2026 e as fichas de decisão.
"""
from __future__ import annotations

import contextvars
import difflib
import re
import sqlite3
from functools import lru_cache
from pathlib import Path

import yaml

from . import elegibilidade, integridade, previa, validacao_tecnica, validadores

ARQUIVO_FICHAS = Path(__file__).parent / "dados" / "fichas_decisao_20261123.yaml"
EVENTO_AVALIACAO = "avaliacao"
SITUACOES = ("pendente", "aprovada", "rejeitada")
DECISAO_PARA_SITUACAO = {"aprovada": "aprovada", "rejeitada": "rejeitada", "ajustes_solicitados": "pendente"}
SITUACOES_TECNICAS = ("sem_validador", "parcial", "implementado", "validado_por_testes", "contextual")
TECNICA_DE = {"inexistente": "sem_validador", "parcial": "parcial", "implementado": "implementado", "calibrado": "validado_por_testes"}
DISPONIBILIDADES = ("nao_utilizada", "aguardando_validacao_tecnica", "em_uso_no_qa", "disponivel_analise_contextual")
ROTULO_DISPONIBILIDADE = {"nao_utilizada": "Não utilizada como conformidade", "aguardando_validacao_tecnica": "Aprovada, aguardando validação técnica",
                          "em_uso_no_qa": "Em uso no QA como conformidade",
                          "disponivel_analise_contextual": "Disponível para a análise contextual (IA); não gera conformidade"}
METODOS = {"deterministica": "Determinística", "contextual": "Contextual com IA", "hibrida": "Híbrida"}
EXPLICACAO_METODO = {
    "deterministica": "O validador da aplicação decide: conformidade ou não conformidade, sempre com evidência.",
    "contextual": "Não há validador. A IA avalia o critério nas análises executadas com IA e aponta riscos potenciais ou recomendações, "
                  "que uma pessoa confirma. Nunca gera não conformidade. Sem IA, a execução informa que o critério não foi avaliado.",
    "hibrida": "O validador decide conformidade e não conformidade. Nas análises executadas com IA, ela acrescenta riscos potenciais ou "
               "recomendações, sem alterar o resultado do validador.",
}
AVISO_QA = ("Uma regra passa a valer como conformidade no QA, sozinha, quando tem versão aprovada e validador validado por testes. "
            "Regra pendente ou rejeitada nunca gera não conformidade.")
AVISO_APROVACAO_DECLARADA = ("Aprovação declarada: o nome é informado manualmente, sem autenticação institucional. "
                             "Não comprova identidade.")
AVISO_APONTAMENTOS = "Apontamento da auditoria técnica de 23/11/2026. Não foi conferido por pessoa e não é decisão."
ORDEM_CORRESPONDENCIA = ("conflito", "parcial", "exata", "sem_fonte", "nao_verificada")
ROTULO_CORRESPONDENCIA = {"conflito": "Em conflito com a documentação", "parcial": "Correspondência parcial",
                          "exata": "Corresponde à documentação", "sem_fonte": "Sem fonte identificada",
                          "nao_verificada": "Correspondência não verificada"}
FILTROS = ("situacao", "tecnologia", "categoria", "severidade", "origem", "agente", "tecnica", "qa", "diagnostico", "correspondencia",
           "estado", "metodo")

# Estado principal da regra (um só, calculado aqui): junta a situação da aprovação com a situação técnica sem escondê-las.
ESTADOS = {
    "pendente_de_aprovacao": "Pendente de aprovação",
    "devolvida_para_ajuste": "Devolvida para ajuste",
    "rejeitada": "Rejeitada",
    "aprovada_aguardando_validacao": "Aprovada, aguardando verificação automática",
    "aprovada_sem_validador": "Aprovada, aguardando adequação da aplicação",
    "aprovada_validacao_reprovada": "Aprovada, com falha na verificação automática",
    "aprovada_e_ativa_no_qa": "Aprovada e ativa no QA",
    "aprovada_disponivel_contextual": "Aprovada, disponível para análise contextual (IA)",
    "revisao_pendente_versao_ativa": "Revisão pendente, com versão anterior ativa",
}
ETAPAS_DO_FLUXO = ("Cadastro ou alteração", "Avaliação", "Aprovação", "Verificação automática", "Regra ativa no QA")
RESP_APLICACAO = "Aplicação (desenvolvimento)"
RESP_APROVADORES = "Sênior ou Gestor de Governança"
RESP_APROVADORES_INDIVIDUAL = "Coordenador ou Sênior com a permissão individual de aprovação de regras"


_APROVADORES = contextvars.ContextVar("qa_cargas_aprovadores_de_regras", default=RESP_APROVADORES)


def definir_aprovadores(individual: bool) -> None:
    """Chamado pela API a cada pedido (``api/governanca.py``), que é quem conhece a política de autorização em vigor. A
    governança não lê configuração nem conhece o controle de acesso: só recebe o texto de quem avalia e valida regras."""
    _APROVADORES.set(RESP_APROVADORES_INDIVIDUAL if individual else RESP_APROVADORES)


def resp_aprovadores() -> str:
    return _APROVADORES.get()
SEM_ACAO = "Nenhuma ação do aprovador é necessária."


def estado_principal(*, situacao: str, ajustes: bool, execucao: dict | None, revisoes_pendentes: int, tem_validador: bool,
                     comprovacao: dict, validacao: dict, roda_no_diagnostico: bool, metodo: str = "deterministica") -> dict:
    """Estado consolidado, motivo de a regra não estar ativa no QA, próxima ação, responsável e etapa do fluxo (0 a 4).

    A etapa 3 (verificação automática) é da APLICAÇÃO: nunca aparece como tarefa de quem aprova, exceto quando a falha
    está no conteúdo da regra (parâmetro inválido ou exemplo que contradiz o critério)."""
    snap = (validacao.get("evento") or {}).get("snapshot") or {}
    categoria = snap.get("categoria") or ("falha_verificacao" if snap.get("resultado") == "reprovada" else "")
    recomenda = " Enquanto isso, ela aparece nas análises só como recomendação (regra proposta, não oficial)." if roda_no_diagnostico else \
                " Enquanto isso, ela não aparece nas análises."
    responsavel, do_aprovador = "", False
    if execucao is not None and (not execucao.get("conteudo_e_o_atual") or revisoes_pendentes):
        cod, etapa = "revisao_pendente_versao_ativa", 1
        motivo = ""
        acao = (f"O QA continua usando a versão {execucao.get('versao')}, aprovada e verificada. A alteração pendente precisa ser avaliada "
                "por um responsável autorizado; só substitui a versão em uso depois de aprovada e verificada.")
        responsavel, do_aprovador = resp_aprovadores(), True
    elif execucao is not None and metodo == "contextual":
        cod, etapa = "aprovada_disponivel_contextual", 4
        motivo = ("Critério contextual: não gera conformidade nem não conformidade. É avaliado pela IA nas análises executadas com IA, "
                  "e o resultado aparece como risco potencial ou recomendação.")
        acao = "Nenhuma. Para a regra ser avaliada, execute a análise com a opção de IA; sem IA, a execução informa que o critério não foi avaliado."
    elif execucao is not None:
        cod, etapa, motivo = "aprovada_e_ativa_no_qa", 4, ""
        acao = ("Nenhuma: a regra gera conformidade ou não conformidade nas análises aplicáveis."
                + (" Nas análises executadas com IA, ela acrescenta riscos potenciais, sem alterar o resultado do validador." if metodo == "hibrida" else ""))
    elif situacao == "rejeitada":
        cod, etapa = "rejeitada", 1
        motivo = "A versão atual foi rejeitada."
        acao = "Propor uma alteração, se a regra ainda for necessária."
    elif ajustes:
        cod, etapa = "devolvida_para_ajuste", 0
        motivo = "A versão atual foi devolvida para ajuste e continua pendente." + recomenda
        acao = "Ajustar o conteúdo (propor alteração) e submeter de novo à avaliação."
        responsavel, do_aprovador = "Quem propôs a regra", True
    elif situacao == "aprovada" and (not tem_validador or not comprovacao.get("comprovado")):
        cod, etapa = "aprovada_sem_validador", 3
        porque = ("não existe validador compatível com o critério desta regra" if not tem_validador
                  else (comprovacao.get("motivo") or snap.get("motivo") or "a aplicação ainda não comprova o validador deste critério"))
        motivo = "A regra está aprovada. A aplicação ainda não consegue aplicá-la: " + porque.rstrip(".") + "." + recomenda
        acao = SEM_ACAO + " O desenvolvimento adequa a aplicação; a regra passa a valer assim que a nova versão da aplicação for implantada."
        responsavel = RESP_APLICACAO
    elif situacao == "aprovada" and categoria == "falha_verificacao" and "falhou" in (validacao.get("motivo") or ""):
        cod, etapa = "aprovada_validacao_reprovada", 3
        motivo = "A verificação automática desta versão falhou: " + (snap.get("motivo") or "caso de comprovação reprovado").rstrip(".") + "." + recomenda
        acao = snap.get("proxima_acao") or "Corrigir o critério ou os exemplos numa nova proposta de alteração e aprovar de novo."
        responsavel, do_aprovador = snap.get("responsavel") or "Quem propôs ou aprovou a regra", bool(snap.get("acao_do_aprovador", True))
    elif situacao == "aprovada":
        cod, etapa = "aprovada_aguardando_validacao", 3
        motivo = "A regra está aprovada; " + (validacao.get("motivo") or "a verificação automática ainda não foi executada").rstrip(".") + "." + recomenda
        acao = ("A verificação é feita pela aplicação, não exige evidência nem teste de quem aprova. " + resp_aprovadores() + " pode "
                "acioná-la em Aplicação no QA › Executar a verificação.")
        responsavel = RESP_APLICACAO + "; pode ser acionada por " + resp_aprovadores()
    else:
        cod, etapa = "pendente_de_aprovacao", 1
        motivo = "A versão atual ainda não foi aprovada." + recomenda
        acao = "Um responsável autorizado (" + resp_aprovadores() + ") avalia e aprova, rejeita ou devolve para ajuste."
        responsavel, do_aprovador = resp_aprovadores(), True
    return {"estado": cod, "estado_rotulo": ESTADOS[cod], "motivo_nao_ativa": motivo, "proxima_acao": acao, "etapa": etapa,
            "responsavel_pela_proxima_acao": responsavel, "acao_do_aprovador": do_aprovador,
            "ativa_no_qa": execucao is not None and metodo != "contextual",
            "disponivel_contextual": execucao is not None and metodo in ("contextual", "hibrida")}
CHAVES_DOCUMENTAIS = ("fonte", "pendencias")
# Ficha que tratava de etapas de aprovação que o fluxo simplificado não tem (quantidade de aprovadores técnicos).
FICHAS_FORA_DO_FLUXO = ("FD-15",)


class ConsultaIndisponivel(RuntimeError):
    """O banco não pode ser aberto para leitura (não é SQLite, não existe ou ainda não tem as tabelas de regras)."""


def abrir_somente_leitura(database_url: str) -> sqlite3.Connection:
    """Conexão que o próprio SQLite impede de gravar (``mode=ro`` + ``query_only``)."""
    if not database_url.startswith("sqlite:///"):
        raise ConsultaIndisponivel("A consulta desta versão lê apenas bancos SQLite.")
    caminho = Path(database_url.replace("sqlite:///", "", 1))
    if not caminho.is_file():
        raise ConsultaIndisponivel("Banco de dados não encontrado.")
    # Uma conexão por requisição, usada por uma thread de cada vez: o servidor abre a dependência numa thread do pool e
    # pode executar a rota em outra. Sem check_same_thread=False, requisições simultâneas falhavam com erro 500.
    conn = sqlite3.connect(f"file:{caminho.as_posix()}?mode=ro", uri=True, timeout=5, check_same_thread=False)
    conn.execute("PRAGMA query_only = ON")
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='regras'").fetchone():
        conn.close()
        raise ConsultaIndisponivel("O banco ainda não tem o cadastro de regras.")
    return conn


@lru_cache(maxsize=1)
def _fichas() -> dict:
    if not ARQUIVO_FICHAS.is_file():
        return {"fichas": []}
    doc = yaml.safe_load(ARQUIVO_FICHAS.read_text(encoding="utf-8")) or {}
    return {**doc, "fichas": [f for f in doc.get("fichas", []) if f.get("codigo") not in FICHAS_FORA_DO_FLUXO]}


@lru_cache(maxsize=1)
def _apontamentos() -> dict:
    return validadores.apontamentos_auditoria()


def tecnologia_de(verificacao: dict, categoria: str) -> str:
    """Tecnologia DERIVADA do critério da regra (não é campo cadastrado)."""
    v = verificacao or {}
    if v.get("tipo") == "analise_contextual":
        return {"oracle": "Oracle", "odi": "ODI", "documento": "Documentos"}.get(str(v.get("tecnologia") or "todas").lower(), "Oracle, ODI e documentos")
    alvos = [str(a) for a in (v.get("alvo") or [])]
    crit = str(v.get("criterio") or "")
    if (alvos and all(a.startswith("ODI_") for a in alvos)) or crit.startswith("odi_") or v.get("tipo") == "descricao_odi_obrigatoria":
        return "ODI"
    if crit in ("geral_caixa", "geral_copia", "temporario_ciclo", "sigla"):
        return "Oracle e ODI"
    if alvos and any(a.startswith("ODI_") for a in alvos):
        return "Oracle e ODI"
    if v.get("tipo") == "padrao_proibido" and {"sql", "odi"} <= set(v.get("escopo") or ["sql", "odi"]):
        return "Oracle e ODI"
    return "ODI" if categoria == "odi" else "Oracle"


def _criterio(verificacao: dict) -> dict:
    from ..rules.engine import TIPOS_VERIFICACAO, requisito
    v = verificacao or {}
    spec = TIPOS_VERIFICACAO.get(v.get("tipo"), {})
    return {"tipo": v.get("tipo"), "descricao_do_tipo": spec.get("descricao", "Tipo de verificação desconhecido."),
            "parametros": {k: x for k, x in v.items() if k not in CHAVES_DOCUMENTAIS and k != "tipo"},
            "entrada_necessaria": requisito(v) if spec else "", "pendencias_do_documento": v.get("pendencias") or []}


def _regras_completas(conn: sqlite3.Connection) -> dict[int, dict]:
    cur = conn.execute("SELECT id, codigo, titulo, descricao, categoria, status, severidade, justificativa, evidencias, "
                       "exemplo_conforme, exemplo_nao_conforme, verificacao, ativa, versao, origem, criado_por, criado_em, "
                       "atualizado_em FROM regras ORDER BY id")
    cols = [c[0] for c in cur.description]
    out = {}
    for linha in cur.fetchall():
        r = dict(zip(cols, linha))
        r["verificacao"] = previa._json(r["verificacao"]) or {}
        out[r["id"]] = r
    return out


# ------------------------------------------------------------------ avaliações (lidas do histórico)
def rotulo_identidade(snapshot: dict) -> str:
    """Eventos anteriores ao controle de acesso (e os feitos com ele desligado) são identidade DECLARADA; os novos, com a
    conta do Windows conferida pelo proxy, são identidade AUTENTICADA. O registro antigo nunca é reescrito."""
    return "autenticada (conta do Windows)" if snapshot.get("autenticada") else "declarada (sem autenticação)"


def avaliacoes_da_regra(eventos: list[dict], hash_atual: str) -> list[dict]:
    """Avaliações registradas, da mais antiga para a mais recente, dizendo se valem para o conteúdo atual."""
    out = []
    for e in eventos:
        if e["evento"] != EVENTO_AVALIACAO:
            continue
        s = e["snapshot"] or {}
        out.append({"evento_id": e["id"], "decisao": s.get("decisao"), "versao_avaliada": s.get("versao", e["versao"]),
                    "hash_avaliado": s.get("hash_conteudo"), "declarado_por": s.get("declarado_por") or e["alterado_por"],
                    "identidade": rotulo_identidade(s), "autenticada": bool(s.get("autenticada")),
                    "nome": s.get("nome") or "", "perfil": s.get("perfil") or "",
                    "observacao": s.get("observacao") or "", "quando": e["criado_em"],
                    "autoaprovacao": bool(s.get("autoaprovacao")), "autor_do_conteudo": s.get("autor_do_conteudo") or "",
                    "vale_para_o_conteudo_atual": s.get("hash_conteudo") == hash_atual})
    return out


def situacao_de(avaliacoes: list[dict]) -> dict:
    """Situação da regra: só conta a última avaliação feita sobre o conteúdo ATUAL. Sem ela, pendente."""
    vigentes = [a for a in avaliacoes if a["vale_para_o_conteudo_atual"]]
    ultima = vigentes[-1] if vigentes else None
    situacao = DECISAO_PARA_SITUACAO.get(ultima["decisao"], "pendente") if ultima else "pendente"
    anteriores = [a for a in avaliacoes if a["decisao"] == "aprovada" and not a["vale_para_o_conteudo_atual"]]
    return {
        "situacao": situacao,
        "ajustes_solicitados": bool(ultima and ultima["decisao"] == "ajustes_solicitados"),
        "observacao_avaliacao": ultima["observacao"] if ultima else "",
        "aprovacao": ({"tipo": "aprovação com identidade autenticada" if ultima.get("autenticada") else "aprovação declarada",
                       "autenticada": bool(ultima.get("autenticada")),
                       "declarado_por": ultima["declarado_por"], "quando": ultima["quando"],
                       "versao_aprovada": ultima["versao_avaliada"], "hash_aprovado": ultima["hash_avaliado"]}
                      if situacao == "aprovada" else None),
        "aprovacao_anterior": ({"declarado_por": anteriores[-1]["declarado_por"], "quando": anteriores[-1]["quando"],
                                "versao_aprovada": anteriores[-1]["versao_avaliada"], "hash_aprovado": anteriores[-1]["hash_avaliado"],
                                "motivo_da_perda": "o conteúdo da regra foi alterado depois da aprovação"} if anteriores else None),
    }


def disponibilidade_qa(situacao: str, em_execucao: bool, tem_aprovada: bool = False) -> str:
    """``em_execucao``: há versão aprovada com validação técnica vigente (calculado por ``elegibilidade``)."""
    if em_execucao:
        return "em_uso_no_qa"
    return "aguardando_validacao_tecnica" if (situacao == "aprovada" or tem_aprovada) and situacao != "rejeitada" else "nao_utilizada"


def montar_visao(conn: sqlite3.Connection) -> dict:
    """Junta banco, código e arquivos de apoio numa visão única, usada por todas as consultas."""
    plano = previa.montar(conn, _apontamentos())
    regras = _regras_completas(conn)
    p = plano["plano"]
    val = {x["regra_id"]: x for x in p["regras_validadores"]}
    reg_val = {v["chave"]: v for v in p["validadores"]}
    corr = _apontamentos().get("correspondencias") or {}
    eventos: dict[int, list[dict]] = {}
    for e in previa._eventos(conn):
        eventos.setdefault(e["regra_id"], []).append(e)
    fichas_por_regra: dict[str, list[str]] = {}
    for f in _fichas()["fichas"]:
        for cod in f["regras"]:
            fichas_por_regra.setdefault(cod, []).append(f["codigo"])
    vinculos: dict[int, list[dict]] = {}
    for x in p["regras_fontes"]:
        vinculos.setdefault(x["regra_id"], []).append(x)
    itens = []
    for g in p["regras_governanca"]:
        r, v = regras[g["regra_id"]], val[g["regra_id"]]
        ap = corr.get(g["codigo"])
        correspondencia = ap["correspondencia"] if ap else "nao_verificada"
        evs = eventos.get(g["regra_id"], [])
        avals = avaliacoes_da_regra(evs, g["hash_conteudo_atual"])
        sit = situacao_de(avals)
        assinatura = elegibilidade.assinatura_do_validador(r["verificacao"])
        val_atual = elegibilidade.validacao_do_conteudo(evs, g["hash_conteudo_atual"], assinatura)
        execucao = elegibilidade.versao_em_execucao(evs, g["hash_conteudo_atual"])
        from ..rules.engine import metodo_verificacao
        metodo = metodo_verificacao(r["verificacao"])
        tecnica = "contextual" if metodo == "contextual" else ("validado_por_testes" if val_atual["vigente"] else TECNICA_DE[v["situacao"]])
        tem_aprovada = bool(elegibilidade.aprovacoes_vigentes(evs))
        qa = disponibilidade_qa(sit["situacao"], execucao is not None, tem_aprovada)
        if qa == "em_uso_no_qa" and metodo == "contextual":
            qa = "disponivel_analise_contextual"
        # casos de teste: catálogo de casos + exemplos executáveis da versão atual (só calculado para regra aprovada)
        # comprovação do validador: uma vez por família (tipo parametrizável, critério do Padrão ou diagnóstico embutido)
        comprovacao = validacao_tecnica.comprovar_validador(validacao_tecnica.familia_de(r["verificacao"]))
        decididas = {(e["snapshot"] or {}).get("revisao") for e in evs if e["evento"] in ("revisao_aceita", "revisao_rejeitada")}
        # só conta para o estado a proposta que ainda pode ser aprovada (escrita sobre a versão atual)
        pendentes_validas = sum(1 for e in evs if e["evento"] == "revisao_proposta" and (e["snapshot"] or {}).get("revisao") not in decididas
                                and ((e["snapshot"] or {}).get("versao_base") or e["versao"]) == g["versao_atual"])
        principal = estado_principal(situacao=sit["situacao"], ajustes=sit["ajustes_solicitados"], execucao=execucao,
                                     revisoes_pendentes=pendentes_validas, tem_validador=assinatura is not None,
                                     comprovacao=comprovacao, validacao=val_atual, roda_no_diagnostico=bool(g["habilitada_diagnostico"]),
                                     metodo=metodo)
        ultima = avals[-1] if avals else None
        itens.append({
            "id": g["regra_id"], "codigo": g["codigo"], "titulo": r["titulo"], "descricao": r["descricao"],
            "categoria": r["categoria"], "tecnologia": tecnologia_de(r["verificacao"], r["categoria"]), "severidade": r["severidade"],
            "metodo": metodo, "metodo_rotulo": METODOS[metodo], "metodo_explicacao": EXPLICACAO_METODO[metodo],
            **sit, **principal, "status_no_fluxo_anterior": g["status_legado"],
            "padrao_oficial_no_qa": execucao is not None and metodo != "contextual",
            "versao_vigente": None if execucao is None else execucao.get("versao"),
            "versao_em_avaliacao": (f"proposta de alteração sobre a versão {g['versao_atual']}" if pendentes_validas else
                                    (f"versão {g['versao_atual']}" if sit["situacao"] == "pendente" else None)),
            "ultima_decisao": (None if ultima is None else {"decisao": ultima["decisao"], "por": ultima["nome"] or ultima["declarado_por"],
                                                            "perfil": ultima["perfil"], "quando": ultima["quando"],
                                                            "versao": ultima["versao_avaliada"], "autoaprovacao": ultima["autoaprovacao"]}),
            "origem": g["origem_cadastro"], "agente": g["agente_relacionado"],
            "versao": g["versao_atual"], "hash_conteudo": g["hash_conteudo_atual"],
            "situacao_tecnica": tecnica,
            "validador": {"situacao": tecnica, "cobertura": v["cobertura"], "chaves": v["validadores"],
                          "limitacao": v["limitacao"], "origem_apontamento": v["origem_apontamento"], "testado": val_atual["vigente"],
                          "motivo_nao_validado": val_atual["motivo"]},
            "disponibilidade_qa": qa, "disponibilidade_qa_rotulo": ROTULO_DISPONIBILIDADE[qa], "integracao_qa": "ativa",
            "versao_em_execucao": (None if execucao is None else {k: execucao[k] for k in (
                "versao", "hash_conteudo", "conteudo_e_o_atual", "aprovacao", "validacao_tecnica", "validadores")}),
            "em_uso": bool(g["habilitada_diagnostico"]) or tem_aprovada,
            "roda_no_diagnostico_hoje": g["habilitada_diagnostico"],
            "correspondencia": correspondencia, "correspondencia_rotulo": ROTULO_CORRESPONDENCIA[correspondencia],
            "correspondencia_conferida_por_pessoa": False,
            "revisoes_pendentes": g["revisoes_pendentes"], "fichas": fichas_por_regra.get(g["codigo"], []),
            "avaliacoes": avals})
    usados = {k for x in p["regras_validadores"] for k in x["validadores"]}
    return {"plano": plano, "regras": regras, "itens": itens, "vinculos": vinculos, "validadores": reg_val, "eventos": eventos,
            "validadores_sem_regra": [reg_val[k] for k in sorted(reg_val) if k not in usados]}


def _contar(itens: list[dict], chave, base=()) -> dict:
    out: dict = {k: 0 for k in base}
    for x in itens:
        k = chave(x)
        out[k] = out.get(k, 0) + 1
    return out if base else dict(sorted(out.items(), key=lambda kv: str(kv[0])))


def limitacoes(avaliacao_habilitada: bool = False) -> dict:
    return {
        "identidade_verificada": False, "integracao_qa": "ativa", "avaliacao_habilitada": avaliacao_habilitada,
        "notas": [
            AVISO_QA,
            AVISO_APROVACAO_DECLARADA,
            "A avaliação fica guardada no histórico da própria regra (sem tabela nova e sem migração), vinculada ao hash da "
            "versão avaliada. " + ("Está habilitada neste ambiente." if avaliacao_habilitada
                                   else "Está desabilitada neste ambiente."),
            "Validador implementado não é validador testado: a validação técnica é registrada à parte, com casos positivos e "
            "negativos, e deixa de valer se o código do validador mudar.",
            "Regras que rodam no diagnóstico sem aprovação continuam gerando só recomendação (diagnóstico técnico).",
            "Correspondência com documentos e cobertura parcial dos validadores são apontamentos da auditoria técnica, "
            "ainda não conferidos por pessoa.",
            "Responsável técnico, domínio e relações de duplicidade entre regras dependem de estruturas que ainda não existem.",
        ]}


def painel(conn: sqlite3.Connection, avaliacao_habilitada: bool = False) -> dict:
    v = montar_visao(conn)
    itens = v["itens"]
    fichas = _fichas()["fichas"]
    por_sit = _contar(itens, lambda x: x["situacao"], SITUACOES)
    corr = _contar(itens, lambda x: x["correspondencia"], ORDEM_CORRESPONDENCIA)
    em_uso_qa = sum(1 for x in itens if x["disponibilidade_qa"] == "em_uso_no_qa")
    aviso = ("Nenhuma regra foi aprovada ainda: o catálogo de regras aprovadas está vazio e o QA não tem critério de conformidade."
             if not por_sit["aprovada"] and not em_uso_qa
             else f"{por_sit['aprovada']} regra(s) com aprovação declarada; {em_uso_qa} em uso no QA como conformidade.")
    return {
        "aviso": aviso,
        "regras": {"total": len(itens), "por_situacao": por_sit, "pendentes": por_sit["pendente"], "aprovadas": por_sit["aprovada"],
                   "rejeitadas": por_sit["rejeitada"], "com_ajustes_solicitados": sum(1 for x in itens if x["ajustes_solicitados"]),
                   "aprovacoes_sao_declaradas": True},
        "tecnico": {
            "por_situacao_tecnica": _contar(itens, lambda x: x["situacao_tecnica"], SITUACOES_TECNICAS),
            "validadores_no_codigo": len(v["validadores"]), "verificacoes_fora_do_catalogo": len(v["validadores_sem_regra"])},
        "qa": {"integracao": "ativa", "aviso": AVISO_QA, "em_uso_como_conformidade": em_uso_qa,
               "por_disponibilidade": _contar(itens, lambda x: x["disponibilidade_qa"], DISPONIBILIDADES),
               "rotulos": ROTULO_DISPONIBILIDADE,
               "rodam_hoje_no_diagnostico": sum(1 for x in itens if x["roda_no_diagnostico_hoje"]),
               "nao_rodam_hoje": sum(1 for x in itens if not x["roda_no_diagnostico_hoje"])},
        "documentacao": {"por_correspondencia": corr, "rotulos": ROTULO_CORRESPONDENCIA, "conferida_por_pessoa": False,
                         "aviso": AVISO_APONTAMENTOS},
        "pendencias": {
            "decisoes_necessarias": len(fichas),
            "regras_em_conflito": corr["conflito"], "regras_com_correspondencia_parcial": corr["parcial"],
            "regras_sem_fonte": corr["sem_fonte"],
            "revisoes_propostas_pendentes": sum(x["revisoes_pendentes"] for x in itens),
            "regras_com_revisao_pendente": sum(1 for x in itens if x["revisoes_pendentes"])},
        "limitacoes": limitacoes(avaliacao_habilitada),
    }


def _valor_filtro(item: dict, nome: str) -> str:
    if nome == "diagnostico":
        return "sim" if item["roda_no_diagnostico_hoje"] else "nao"
    if nome == "tecnica":
        return item["situacao_tecnica"]
    if nome == "qa":
        return item["disponibilidade_qa"]
    return str(item[nome])


CAMPOS_LISTA = ("id", "codigo", "titulo", "categoria", "tecnologia", "severidade", "situacao", "ajustes_solicitados", "aprovacao",
                "padrao_oficial_no_qa", "origem", "agente", "versao", "situacao_tecnica", "disponibilidade_qa", "versao_em_execucao",
                "disponibilidade_qa_rotulo", "roda_no_diagnostico_hoje", "correspondencia", "correspondencia_rotulo",
                "correspondencia_conferida_por_pessoa", "revisoes_pendentes", "fichas", "estado", "estado_rotulo", "motivo_nao_ativa",
                "proxima_acao", "etapa", "ativa_no_qa", "versao_vigente", "versao_em_avaliacao", "ultima_decisao",
                "responsavel_pela_proxima_acao", "acao_do_aprovador", "metodo", "metodo_rotulo", "disponivel_contextual")


def catalogo(conn: sqlite3.Connection, filtros: dict | None = None, busca: str = "") -> dict:
    v = montar_visao(conn)
    itens = sorted(v["itens"], key=lambda x: x["codigo"])
    ativos = {k: str(x).strip() for k, x in (filtros or {}).items() if k in FILTROS and x not in (None, "")}
    termo = (busca or "").strip().lower()
    saida = [x for x in itens
             if all(_valor_filtro(x, k).lower() == val.lower() for k, val in ativos.items())
             and (not termo or termo in f"{x['codigo']} {x['titulo']} {x['descricao']}".lower())]
    opcoes = {k: sorted({_valor_filtro(x, k) for x in itens}) for k in FILTROS}
    opcoes["situacao"] = list(SITUACOES)
    return {"total": len(itens), "filtrados": len(saida), "por_situacao": _contar(itens, lambda x: x["situacao"], SITUACOES),
            "por_estado": _contar(itens, lambda x: x["estado"], tuple(ESTADOS)), "estados": ESTADOS,
            "filtros_aplicados": {**ativos, **({"busca": termo} if termo else {})},
            "opcoes": opcoes, "itens": [{k: x[k] for k in CAMPOS_LISTA} for x in saida]}


def _revisoes(visao: dict, regra: dict) -> list[dict]:
    eventos = visao["eventos"].get(regra["id"], [])
    decididas = {(e["snapshot"] or {}).get("revisao") for e in eventos if e["evento"] in ("revisao_aceita", "revisao_rejeitada")}
    out = []
    for e in eventos:
        if e["evento"] != "revisao_proposta" or (e["snapshot"] or {}).get("revisao") in decididas:
            continue
        s = e["snapshot"] or {}
        conteudo = s.get("conteudo") or {}
        base = s.get("versao_base") or e["versao"]
        # comparação SEMPRE com o conteúdo vigente agora (não com o que valia quando a proposta foi escrita)
        campos = [k for k in CAMPOS_COMPARADOS if k in conteudo and regra.get(k) != conteudo.get(k)]
        desatualizada = base != regra["versao"]
        conteudo_base = _conteudo_da_versao(eventos, base) if desatualizada else None
        desde = ([{"campo": k, "rotulo": ROTULO_CAMPO[k], "na_versao_base": conteudo_base.get(k), "atual": regra.get(k)}
                  for k in CAMPOS_COMPARADOS if conteudo_base.get(k) != regra.get(k)] if conteudo_base else [])
        f = s.get("fonte") or {}
        out.append({"id": s.get("revisao"), "motivo": e["motivo"], "registrada_em": e["criado_em"], "registrada_por": e["alterado_por"],
                    "fonte": {"id": f.get("id"), "secao": f.get("secao")} if f else None,
                    "diferencas": [{"campo": k, "rotulo": ROTULO_CAMPO[k], "atual": regra.get(k), "proposto": conteudo.get(k),
                                    "destaque": k in CAMPOS_EM_DESTAQUE} for k in campos],
                    "versao_base": base, "versao_atual": regra["versao"], "desatualizada": desatualizada,
                    "alteracoes_desde_a_base": desde,
                    "aviso_desatualizada": (f"Proposta desatualizada: foi criada sobre a versão {base} e a regra está na versão "
                                            f"{regra['versao']}. Não pode ser aprovada diretamente: é preciso revisar ou reapresentar a "
                                            "proposta considerando a versão atual. Ela pode ser rejeitada." if desatualizada else ""),
                    "estado": "pendente"})
    return out


CAMPOS_COMPARADOS = ("titulo", "descricao", "verificacao", "exemplo_conforme", "exemplo_nao_conforme", "severidade", "categoria",
                     "justificativa", "evidencias")
CAMPOS_EM_DESTAQUE = ("titulo", "descricao", "verificacao", "exemplo_conforme", "exemplo_nao_conforme")
ROTULO_CAMPO = {"titulo": "Título", "descricao": "Descrição", "verificacao": "Critério e parâmetros", "exemplo_conforme": "Exemplo conforme",
                "exemplo_nao_conforme": "Exemplo não conforme", "severidade": "Severidade", "categoria": "Categoria",
                "justificativa": "Justificativa", "evidencias": "Fontes e evidências"}


def _conteudo_da_versao(eventos: list[dict], versao: int) -> dict | None:
    """Conteúdo da regra numa versão, lido do histórico (evento de criação ou edição daquela versão)."""
    achados = [e for e in eventos if e["evento"] in ("criacao", "edicao") and e["versao"] == versao]
    return (achados[-1]["snapshot"] or {}) if achados else None


def _conflito(item: dict, regra: dict, apontamento: dict) -> list[dict]:
    """Para cada ficha ligada à regra: critério cadastrado, critério na documentação, fonte, divergência e decisão necessária.
    Nenhum dos dois critérios é escolhido aqui."""
    fichas = {f["codigo"]: f for f in _fichas()["fichas"]}
    out = []
    for cod in item["fichas"]:
        f = fichas[cod]
        campos = {c["campo"]: c["conteudo"] for c in f["campos"]}
        atual = campos.get("Critério no catálogo") or campos.get("Critério na proposta") or campos.get("Prática atual")
        proposto = (campos.get("Critério na documentação") or campos.get("Critério observado no projeto de referência")
                    or campos.get("Critério proposto"))
        if not (atual or proposto):
            continue  # ficha de decisão geral (não compara dois critérios desta regra): fica só em "Decisões necessárias"
        alternativas = [{"rotulo": c["campo"], "descricao": c["conteudo"]} for c in f["campos"]
                        if c["campo"].startswith(("Alternativa", "Impacto"))]
        out.append({"ficha": cod, "titulo": f["titulo"], "criterio_cadastrado": atual, "criterio_na_documentacao": proposto,
                    "fonte": campos.get("Origem"), "divergencia": campos.get("Problema"),
                    "comportamento_atual_do_qa": campos.get("Comportamento atual do QA"),
                    "decisao_necessaria": alternativas,
                    "recomendacao_tecnica": campos.get("Recomendação técnica"),
                    "recomendacao_tecnica_e_opiniao": True, "criterio_escolhido": None})
    return out


def detalhe(conn: sqlite3.Connection, regra_id: int, avaliacao_habilitada: bool = False) -> dict | None:
    v = montar_visao(conn)
    item = next((x for x in v["itens"] if x["id"] == regra_id), None)
    if item is None:
        return None
    r = v["regras"][regra_id]
    ap = (_apontamentos().get("correspondencias") or {}).get(item["codigo"]) or {}
    extras = {e["id"]: e for e in v["eventos"].get(regra_id, [])}
    historico = []
    for h in v["plano"]["plano"]["versoes_integridade"]:
        if h["regra_id"] != regra_id:
            continue
        e = extras[h["regra_versao_id"]]
        historico.append({"evento_id": h["regra_versao_id"], "versao": h["versao"], "evento": h["evento"], "origem": h["origem_evento"],
                          "hash_evento": h["hash_evento"], "hash_conteudo": h["hash_conteudo"], "quando": e["criado_em"],
                          "registrado_por": e["alterado_por"], "motivo": e["motivo"]})
    return {
        **item,
        "justificativa": r["justificativa"], "evidencias": r["evidencias"], "exemplo_conforme": r["exemplo_conforme"],
        "exemplo_nao_conforme": r["exemplo_nao_conforme"], "verificacao": r["verificacao"], "criterio": _criterio(r["verificacao"]),
        "criado_em": r["criado_em"], "atualizado_em": r["atualizado_em"], "criado_por": r["criado_por"],
        "fontes": [{"fonte": x["fonte"], "secao": x["secao"], "correspondencia": x["correspondencia"], "registro": x["registro"],
                    "relacao_registrada": x["relacao_registrada"], "nota": x["nota"], "conferencia": x["conferencia"]}
                   for x in v["vinculos"].get(regra_id, [])],
        "apontamentos_tecnicos": {"correspondencia": item["correspondencia"], "nota": ap.get("nota", ""),
                                  "recomendacao_tecnica": ap.get("recomendacao_tecnica", ""),
                                  "limitacao_do_validador": item["validador"]["limitacao"], "aviso": AVISO_APONTAMENTOS},
        "conflitos": _conflito(item, r, ap),
        "revisoes_pendentes_detalhe": _revisoes(v, r),
        "validadores_detalhe": [v["validadores"][k] for k in item["validador"]["chaves"] if k in v["validadores"]],
        "validacao_tecnica": _validacao(v, item, r),
        "historico": historico,
        "edicao": {"modo": "revisao_proposta" if item["em_uso"] else "direta",
                   "aviso": ("Esta regra está em uso (roda no diagnóstico ou tem versão aprovada). A alteração entra como proposta e o "
                             "critério em execução não muda até a proposta ser aprovada." if item["em_uso"] else
                             "Esta regra não está em uso: a edição gera nova versão e a regra continua pendente.")},
        "avaliacao": {"habilitada": avaliacao_habilitada, "hash_a_avaliar": item["hash_conteudo"], "versao_a_avaliar": item["versao"],
                      "tipo_de_identidade": "declarada", "aviso": AVISO_APROVACAO_DECLARADA,
                      "efeito_no_qa": "depois de aprovada, a versão entra no QA quando a validação técnica (automática) é aprovada"},
        "fluxo": {"etapas": list(ETAPAS_DO_FLUXO), "atual": item["etapa"]},
        "autor_do_conteudo": _autor_do_conteudo(v["eventos"].get(regra_id, []), item["versao"]),
        "aviso_qa": AVISO_QA,
    }


def _autor_do_conteudo(eventos: list[dict], versao: int) -> str:
    """Mesmo critério de ``cadastro.autor_do_conteudo`` (só leitura): quem propôs, quando a versão veio de proposta aceita."""
    conteudo = [e for e in eventos if e["evento"] in ("criacao", "edicao") and e["versao"] == versao]
    if not conteudo:
        return ""
    aceita = next((e for e in eventos if e["evento"] == "revisao_aceita" and e["versao"] == versao), None)
    if conteudo[-1]["evento"] == "edicao" and aceita is not None:
        prop = next((e for e in eventos if e["evento"] == "revisao_proposta"
                     and (e["snapshot"] or {}).get("revisao") == (aceita["snapshot"] or {}).get("revisao")), None)
        if prop is not None:
            return prop["alterado_por"] or ""
    return conteudo[-1]["alterado_por"] or ""


def _validacao(visao: dict, item: dict, regra: dict) -> dict:
    """Validação técnica do conteúdo atual: a última execução registrada, se vale e por quê."""
    evs = visao["eventos"].get(item["id"], [])
    assinatura = elegibilidade.assinatura_do_validador(regra["verificacao"])
    sit = elegibilidade.validacao_do_conteudo(evs, item["hash_conteudo"], assinatura)
    registros = [e for e in evs if e["evento"] == elegibilidade.EV_VALIDACAO]
    doc = validacao_tecnica.casos_da_regra(item["codigo"], regra)
    familia = validacao_tecnica.familia_de(regra["verificacao"])
    comp = validacao_tecnica.comprovar_validador(familia)
    limitacao = " ".join(x for x in (validacao_tecnica.LIMITACAO_PADRAO_NOMES if familia.startswith("criterio:") else "", comp["nota"], comp["sem_conforme"]) if x)
    ultimo = None
    if registros:
        e = registros[-1]
        s = e["snapshot"] or {}
        ultimo = {"evento_id": e["id"], "quando": e["criado_em"], "executado_por": s.get("executado_por") or e["alterado_por"],
                  "identidade": rotulo_identidade(s), "resultado": s.get("resultado"), "motivo": s.get("motivo") or "",
                  "versao": s.get("versao"), "hash_conteudo": s.get("hash_conteudo"),
                  "do_conteudo_atual": s.get("hash_conteudo") == item["hash_conteudo"],
                  "positivos": s.get("positivos"), "negativos": s.get("negativos"), "nao_aplicaveis": s.get("nao_aplicaveis"),
                  "automatica": bool(s.get("automatica")), "tipo_criterio": s.get("tipo_criterio") or (s.get("criterio") or {}).get("tipo"),
                  "criterio": s.get("criterio"), "validadores": [x.get("chave") for x in (s.get("assinatura") or {}).get("validadores") or []],
                  "exemplos_nao_executaveis": s.get("exemplos_nao_executaveis") or [],
                  "categoria": s.get("categoria") or ("ativa" if s.get("resultado") == "aprovada" else "falha_verificacao"),
                  "parametros_conferidos": s.get("parametros_conferidos") or [], "verificacoes": s.get("verificacoes") or [],
                  "limitacao": s.get("limitacao") or "", "proxima_acao": s.get("proxima_acao") or "", "responsavel": s.get("responsavel") or "",
                  "familia": s.get("familia") or "", "casos_do_validador": s.get("casos_do_validador"),
                  "casos": [{"nome": c["nome"], "tipo": c["tipo"], "origem": c.get("origem") or "catalogo_de_casos",
                             "papel": c.get("papel") or "caso da regra", "estados": c.get("estados") or [],
                             "esperado": c["esperado"], "aprovado": c["aprovado"],
                             "avaliados": c["obtido"]["avaliados"], "violacoes": c["obtido"]["violacoes"]} for c in s.get("casos") or []],
                  "ressalvas": s.get("ressalvas") or [], "implementacao": (s.get("assinatura") or {}).get("implementacao")}
    return {"vigente": sit["vigente"], "motivo": sit["motivo"], "tem_validador": assinatura is not None,
            "casos_registrados": len(doc["casos"]), "casos_do_catalogo": doc["do_catalogo"], "casos_dos_exemplos": doc["dos_exemplos"],
            "exemplos_nao_executaveis": doc["exemplos_nao_executaveis"],
            "casos_suficientes": bool(comp["comprovado"]),
            "comprovacao": {"familia": familia, "disponivel": comp["disponivel"], "comprovado": comp["comprovado"], "motivo": comp["motivo"],
                            "casos": len(comp["casos"]), "fonte": comp["fonte"]},
            "limitacao": limitacao,
            "parametros": validacao_tecnica.conferir_parametros(regra),
            "ressalvas_dos_casos": doc["ressalvas"], "implementacao_atual": None if assinatura is None else assinatura["implementacao"],
            "execucoes": len(registros), "ultima": ultimo}


def divergencias(conn: sqlite3.Connection, tipo: str = "") -> dict:
    """Regras cujo critério cadastrado difere do que a documentação propõe (conflito ou correspondência parcial)."""
    v = montar_visao(conn)
    corr = _apontamentos().get("correspondencias") or {}
    itens = []
    for x in v["itens"]:
        if x["correspondencia"] not in ("conflito", "parcial"):
            continue
        if tipo and x["correspondencia"] != tipo:
            continue
        r = v["regras"][x["id"]]
        ap = corr.get(x["codigo"]) or {}
        itens.append({
            "id": x["id"], "codigo": x["codigo"], "titulo": x["titulo"], "correspondencia": x["correspondencia"],
            "correspondencia_rotulo": x["correspondencia_rotulo"], "roda_no_diagnostico_hoje": x["roda_no_diagnostico_hoje"],
            "situacao": x["situacao"], "severidade": x["severidade"], "descricao": r["descricao"],
            "nota_auditoria": ap.get("nota", ""), "documentos": ap.get("referencias") or [],
            "comparacoes": _conflito(x, r, ap), "revisoes_pendentes": len(_revisoes(v, r)), "fichas": x["fichas"]})
    ordem = {c: i for i, c in enumerate(ORDEM_CORRESPONDENCIA)}
    itens.sort(key=lambda i: (ordem[i["correspondencia"]], not i["roda_no_diagnostico_hoje"], i["codigo"]))
    return {"aviso": AVISO_APONTAMENTOS, "total": len(itens), "por_tipo": _contar(itens, lambda i: i["correspondencia"]),
            "rodam_hoje_no_diagnostico": sum(1 for i in itens if i["roda_no_diagnostico_hoje"]), "itens": itens}


def pendencias(conn: sqlite3.Connection) -> dict:
    """O que depende de decisão ou conferência. A decisão sobre cada regra é registrada na ficha da própria regra."""
    v = montar_visao(conn)
    doc = _fichas()
    prioridade = {"Alta": 0, "Média": 1, "Baixa": 2}
    por_codigo = {x["codigo"]: x for x in v["itens"]}
    fichas = sorted(({"codigo": f["codigo"], "titulo": f["titulo"], "natureza": f["natureza"], "prioridade": f["prioridade"],
                      "regras": [{"id": por_codigo[c]["id"], "codigo": c, "situacao": por_codigo[c]["situacao"]} for c in f["regras"] if c in por_codigo],
                      "campos": [c for c in f["campos"] if not c["campo"].startswith(("Parecer", "Status"))]} for f in doc["fichas"]),
                    key=lambda f: (prioridade.get(f["prioridade"], 9), f["codigo"]))
    itens = v["itens"]

    def lista(cond):
        return [{"id": x["id"], "codigo": x["codigo"], "titulo": x["titulo"], "situacao": x["situacao"]} for x in itens if cond(x)]

    return {
        "aviso": "Pontos que dependem de decisão ou de conferência. A avaliação de cada regra é feita na ficha da própria regra.",
        "decisoes_necessarias": {"origem": doc["origem"], "total": len(fichas), "itens": fichas,
                                 "aviso": "Material de apoio preparado pela equipe técnica. Não é registro da plataforma nem decisão. "
                                          "A recomendação técnica, quando existe, é opinião."},
        "grupos": [
            {"chave": "conflito", "titulo": "Regras em conflito com a documentação", "itens": lista(lambda x: x["correspondencia"] == "conflito")},
            {"chave": "parcial", "titulo": "Regras com correspondência parcial", "itens": lista(lambda x: x["correspondencia"] == "parcial")},
            {"chave": "sem_fonte", "titulo": "Regras sem fonte identificada", "itens": lista(lambda x: x["correspondencia"] == "sem_fonte")},
            {"chave": "revisao", "titulo": "Regras com revisão proposta no histórico", "itens": lista(lambda x: x["revisoes_pendentes"])},
            {"chave": "validador_parcial", "titulo": "Regras com validador parcial", "itens": lista(lambda x: x["situacao_tecnica"] == "parcial")},
            {"chave": "ajustes", "titulo": "Regras devolvidas para ajustes", "itens": lista(lambda x: x["ajustes_solicitados"])},
        ],
    }


def verificacoes_tecnicas(conn: sqlite3.Connection) -> dict:
    """Validadores do código, com as regras que os usam; destaca os que rodam fora do catálogo."""
    v = montar_visao(conn)
    uso: dict[str, list[str]] = {}
    for x in v["itens"]:
        for k in x["validador"]["chaves"]:
            uso.setdefault(k, []).append(x["codigo"])
    itens = [{"chave": val["chave"], "origem": val["origem"], "descricao": val["descricao"], "modulo": val["modulo"],
              "entrada_necessaria": val["entrada_necessaria"], "hash_codigo": val["hash_codigo"],
              "regras": uso.get(k, []), "fora_do_catalogo": k not in uso, "validado_por_testes": False}
             for k, val in sorted(v["validadores"].items())]
    return {"total": len(itens), "fora_do_catalogo": sum(1 for i in itens if i["fora_do_catalogo"]),
            "por_origem": _contar(itens, lambda i: i["origem"]), "validados_por_testes": 0,
            "nota": "Diagnósticos (origem 'diagnostico') rodam em toda análise mesmo sem regra no catálogo. Tipos e critérios "
                    "sem regra não são executados.", "itens": itens}


# ------------------------------------------------------------------ duplicidade e correspondência (antes de cadastrar)
def _norm(texto: str) -> str:
    return re.sub(r"[^a-z0-9à-ú ]+", " ", (texto or "").lower()).strip()


def correspondencias(regras: list[dict], candidato: dict) -> list[dict]:
    """Regras existentes que podem ser a mesma coisa que o candidato. ``grau``: identica | provavel | possivel.

    ``regras``: dicionários com id, codigo, titulo e verificacao. Não grava nem decide nada."""
    from ..rules.service import canonica
    cod = str(candidato.get("codigo") or "").strip().upper()
    tit = _norm(candidato.get("titulo") or "")
    v = candidato.get("verificacao") or {}
    canon = canonica(v) if v.get("tipo") else None
    alvos = {str(a).upper() for a in (v.get("alvo") or [])} if isinstance(v.get("alvo"), list) else ({str(v["alvo"]).upper()} if v.get("alvo") else set())
    out = []
    for r in regras:
        rv = r.get("verificacao") or {}
        motivos, grau = [], None
        if cod and r["codigo"].upper() == cod:
            motivos.append("mesmo código")
            grau = "identica"
        if canon and canonica(rv) == canon:
            motivos.append("mesmo critério de verificação")
            grau = "identica"
        if grau != "identica" and v.get("tipo") and rv.get("tipo") == v.get("tipo"):
            r_alvos = {str(a).upper() for a in (rv.get("alvo") or [])}
            if v["tipo"] == "nomenclatura_padrao" and rv.get("criterio") == v.get("criterio"):
                motivos.append(f"mesmo critério de nomenclatura ({v.get('criterio')})")
            elif v["tipo"] == "builtin" and str(rv.get("verificacao", "")).upper() == str(v.get("verificacao", "")).upper():
                motivos.append(f"mesmo diagnóstico ({v.get('verificacao')})")
            elif v.get("padrao") and rv.get("padrao") == v.get("padrao"):
                motivos.append("mesma expressão de verificação")
            elif alvos and alvos & r_alvos:
                motivos.append("mesmo tipo de verificação sobre " + ", ".join(sorted(alvos & r_alvos)))
            if motivos:
                grau = "provavel"
        if tit and grau != "identica":
            sem = difflib.SequenceMatcher(None, tit, _norm(r["titulo"])).ratio()
            if sem >= 0.72:
                motivos.append(f"título parecido ({int(sem * 100)}%)")
                grau = grau or "possivel"
        if grau:
            out.append({"id": r["id"], "codigo": r["codigo"], "titulo": r["titulo"], "grau": grau, "motivos": motivos})
    ordem = {"identica": 0, "provavel": 1, "possivel": 2}
    return sorted(out, key=lambda x: (ordem[x["grau"]], x["codigo"]))


def correspondencias_no_banco(conn: sqlite3.Connection, candidato: dict) -> dict:
    regras = list(_regras_completas(conn).values())
    achadas = correspondencias(regras, candidato)
    return {"candidato": {"codigo": candidato.get("codigo"), "titulo": candidato.get("titulo")},
            "total": len(achadas), "bloqueia_cadastro": any(x["grau"] == "identica" for x in achadas),
            "exige_confirmacao": bool(achadas), "itens": achadas,
            "nota": "Correspondência idêntica impede o cadastro. As demais pedem confirmação de quem cadastra. "
                    "As candidatas da auditoria que ainda não foram cadastradas não entram nesta comparação."}


def hash_da_regra(conteudo: dict) -> str:
    return integridade.hash_conteudo(conteudo)
