"""Padrões e Regras — gravações do módulo: cadastrar proposta, propor alteração, avaliar e validar tecnicamente.

Sem tabela nova e sem migração. Usa o que a aplicação já tem:

* ``cadastrar_proposta`` chama ``rules.service.criar_regra`` (o mesmo cadastro da aplicação). A regra nasce como proposta
  e DESLIGADA do diagnóstico, depois de conferir duplicidade com o catálogo.
* ``registrar_avaliacao`` acrescenta um evento ``avaliacao`` ao histórico da regra (``regras_versoes``), do mesmo modo que
  a aplicação já guarda revisões propostas e vínculos de fonte. A linha da regra NÃO é tocada: ``status`` e ``ativa``
  ficam como estavam, e é isso que mantém o QA exatamente como hoje.

A avaliação fica presa ao hash do conteúdo avaliado. Editar o conteúdo muda o hash, a avaliação deixa de valer para o
conteúdo novo (a regra volta a pendente) e continua no histórico. Nada é apagado.

O nome de quem avalia é DECLARADO (digitado). Não há autenticação nesta etapa e o cabeçalho ``X-Usuario`` não é usado.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import Descoberta, Regra, RegraVersao
from ..rules import service
from . import consulta, elegibilidade, integridade, validacao_tecnica

ESQUEMA_AVALIACAO = "avaliacao/v1"   # registro estruturado: decisão, versão, hash e CONTEÚDO avaliado, identidade declarada
DECISOES = {"aprovar": "aprovada", "rejeitar": "rejeitada", "ajustes": "ajustes_solicitados"}
ROTULO = {"aprovada": "Aprovada (aprovação declarada)", "rejeitada": "Rejeitada", "ajustes_solicitados": "Devolvida para ajustes (continua pendente)"}


class CadastroErro(ValueError):
    def __init__(self, mensagem: str, codigo_http: int = 422, detalhe: dict | None = None):
        super().__init__(mensagem)
        self.codigo_http = codigo_http
        self.detalhe = detalhe


def hash_atual(r: Regra) -> str:
    return integridade.hash_conteudo(service.snapshot(r))


def _quem(nome_digitado: str, identidade: dict | None) -> tuple[str, dict]:
    """Nome gravado no evento e campos de identidade do registro.

    ``identidade`` (controle de acesso ligado) é a conta autenticada pelo Windows: o nome digitado é IGNORADO.
    Sem ela (baseline), vale o nome digitado, registrado como identidade declarada."""
    if identidade:
        return ((identidade.get("email") or identidade.get("login") or "")[:120],
                {"identidade": "autenticada", "autenticada": True, "login": identidade.get("login"),
                 "email": identidade.get("email"), "nome": identidade.get("nome"), "perfil": identidade.get("perfil")})
    return (nome_digitado or "").strip()[:120], {"identidade": "declarada", "autenticada": False}


MSG_AUTOAPROVACAO = ("Você é o autor desta versão da regra. A aprovação da própria proposta é permitida, mas exige confirmação "
                     "explícita e fica registrada no histórico como aprovada pelo próprio autor. Confira as diferenças e confirme. "
                     "Nada foi gravado.")
EFEITO_APROVACAO = ("a regra passa a valer no QA quando a validação técnica desta versão for aprovada (executada "
                    "automaticamente logo após a aprovação, se houver validador e casos de teste)")


def autor_do_conteudo(db: Session, r: Regra) -> str:
    """Quem escreveu o conteúdo da versão atual. Versão nascida de uma proposta aceita: o autor é quem PROPÔS, não quem
    aceitou. Catálogo inicial: ``sistema``."""
    eventos = list(db.scalars(select(RegraVersao).where(RegraVersao.regra_id == r.id).order_by(RegraVersao.id)))
    conteudo = [e for e in eventos if e.evento in ("criacao", "edicao") and e.versao == r.versao]
    if not conteudo:
        return ""
    ev = conteudo[-1]
    aceita = next((e for e in eventos if e.evento == service.EV_ACEITA and e.versao == r.versao), None)
    if ev.evento == "edicao" and aceita is not None:
        proposta = next((e for e in eventos if e.evento == service.EV_REVISAO
                         and (e.snapshot or {}).get("revisao") == (aceita.snapshot or {}).get("revisao")), None)
        if proposta is not None:
            return proposta.alterado_por or ""
    return ev.alterado_por or ""


def registrar_avaliacao(db: Session, r: Regra, decisao: str, declarado_por: str, observacao: str, hash_informado: str,
                        identidade: dict | None = None, *, confirmo_autoaprovacao: bool = False, autor: str | None = None,
                        proposta: str | None = None, validar: bool = True) -> dict:
    """Acrescenta a avaliação ao histórico. Não altera a linha da regra.

    Aprovar dispara, em seguida, a validação técnica desta versão (quando há validador e casos de teste): é ela que põe a
    versão aprovada em uso no QA. Aprovar a própria proposta exige ``confirmo_autoaprovacao`` e fica marcado no evento."""
    if decisao not in DECISOES:
        raise CadastroErro("Decisão deve ser 'aprovar', 'rejeitar' ou 'ajustes'.")
    nome, campos_identidade = _quem(declarado_por, identidade)
    if not nome:
        raise CadastroErro("Informe o nome de quem está avaliando (aprovação declarada).")
    obs = (observacao or "").strip()
    if decisao != "aprovar" and not obs:
        raise CadastroErro("Registre a observação: ela é obrigatória para rejeitar ou devolver para ajustes.")
    # trava atômica: a decisão vale para a versão que foi lida; se outra pessoa gravou uma versão nova neste instante, recusa
    if not service.travar_versao(db, r, r.versao):
        raise CadastroErro(f"A regra foi alterada por outra pessoa enquanto você avaliava (agora está na versão {r.versao}). "
                           "Reabra a ficha e avalie a versão atual. Nada foi gravado.", 409)
    conteudo = service.snapshot(r)
    h = integridade.hash_conteudo(conteudo)
    if (hash_informado or "").strip() != h:
        raise CadastroErro("O conteúdo da regra mudou desde que a ficha foi aberta. Reabra a ficha e avalie a versão atual.", 409)
    resultado = DECISOES[decisao]
    if decisao == "aprovar":
        anteriores = [e for e in _eventos(db, r) if e["evento"] == consulta.EVENTO_AVALIACAO and (e["snapshot"] or {}).get("hash_conteudo") == h]
        if anteriores and (anteriores[-1]["snapshot"] or {}).get("decisao") == "aprovada":
            raise CadastroErro(f"A versão {r.versao} desta regra já está aprovada. Não há o que aprovar de novo: consulte a aba "
                               "Aplicação no QA para ver a situação da verificação automática. Nada foi gravado.", 409)
    autor = autor_do_conteudo(db, r) if autor is None else autor
    propria = decisao == "aprovar" and bool(autor) and autor.strip().lower() == nome.strip().lower()
    if propria and not confirmo_autoaprovacao:
        raise CadastroErro(MSG_AUTOAPROVACAO, 409, {"autoaprovacao": True})
    db.add(RegraVersao(
        regra_id=r.id, versao=r.versao, evento=consulta.EVENTO_AVALIACAO, alterado_por=nome[:120],
        motivo=ROTULO[resultado] + (" pelo próprio autor da proposta" if propria else "") + (f": {obs}" if obs else ""),
        snapshot={"esquema": ESQUEMA_AVALIACAO, "decisao": resultado, "hash_conteudo": h, "versao": r.versao, "codigo": r.codigo,
                  "conteudo_avaliado": {k: conteudo.get(k) for k in integridade.CAMPOS_HASH},
                  "declarado_por": nome[:120], **campos_identidade,
                  "observacao": obs, "autor_do_conteudo": autor or "", "autoaprovacao": propria,
                  **({"proposta": proposta} if proposta else {}),
                  "efeito_no_qa": EFEITO_APROVACAO if decisao == "aprovar" else "nenhum"}))
    db.flush()
    saida = {"regra_id": r.id, "codigo": r.codigo, "decisao": resultado, "versao_avaliada": r.versao, "hash_avaliado": h,
             "declarado_por": nome[:120], "identidade": campos_identidade["identidade"], "status_da_regra_no_qa": r.status,
             "ativa_no_diagnostico": r.ativa, "autoaprovacao": propria}
    if decisao == "aprovar":
        saida["validacao_tecnica"] = validar_apos_aprovacao(db, r, nome, identidade, ligada=validar)
    return saida


TITULO_RESULTADO = {validacao_tecnica.CONTEXTUAL: "Regra aprovada e disponível para a análise contextual (IA)",
                    validacao_tecnica.ATIVA: "Regra aprovada e ativa no QA",
                    validacao_tecnica.AGUARDA: "Regra aprovada, aguardando adequação da aplicação",
                    validacao_tecnica.FALHA: "Regra aprovada, com falha na verificação automática",
                    validacao_tecnica.LIMITACAO: "Regra aprovada, mas não operacional por uma limitação específica",
                    "pendente": "Regra aprovada; verificação automática ainda não executada"}


def validar_apos_aprovacao(db: Session, r: Regra, nome: str, identidade: dict | None, ligada: bool = True) -> dict:
    """Verificação automática da versão recém-aprovada, feita pela APLICAÇÃO. Nunca impede a aprovação e nunca pede teste a
    quem aprova: comprova o validador (por família), confere os parâmetros desta versão e usa os exemplos da regra como
    conferência complementar. O resultado é sempre conclusivo: ativa, aguardando a aplicação, falha ou limitação."""
    if not ligada:  # ``deps.validacao_automatica_ligada`` (variável de ambiente lida na API, não aqui)
        return {"executada": False, "categoria": "pendente", "titulo": TITULO_RESULTADO["pendente"], "motivo": "automatica_desligada", "ativa_no_qa": False,
                "responsavel": consulta.resp_aprovadores(), "acao_do_aprovador": True,
                "proxima_acao": "Executar a verificação na aba Aplicação no QA.",
                "mensagem": "Regra aprovada. A verificação automática está desligada neste ambiente: execute a verificação "
                            "desta versão. Até lá, o QA continua usando a versão anterior, se ela estava aprovada e verificada."}
    res = registrar_validacao_tecnica(db, r, nome, identidade, automatica=True)
    return {"executada": True, "resultado": res["resultado"], "categoria": res["categoria"], "titulo": TITULO_RESULTADO[res["categoria"]],
            "motivo": res["motivo"], "proxima_acao": res["proxima_acao"], "responsavel": res["responsavel"],
            "acao_do_aprovador": res["acao_do_aprovador"], "limitacao": res["limitacao"], "positivos": res["positivos"],
            "negativos": res["negativos"], "reprovados": res["reprovados"], "verificacoes": res["verificacoes"],
            "ativa_no_qa": res["categoria"] == validacao_tecnica.ATIVA,
            "mensagem": TITULO_RESULTADO[res["categoria"]] + "." + (" " + res["motivo"] if res["motivo"] else "")}


def _eventos(db: Session, r: Regra) -> list[dict]:
    q = select(RegraVersao).where(RegraVersao.regra_id == r.id).order_by(RegraVersao.id)
    return [{"id": v.id, "regra_id": v.regra_id, "versao": v.versao, "evento": v.evento, "snapshot": v.snapshot,
             "alterado_por": v.alterado_por, "criado_em": v.criado_em} for v in db.scalars(q)]


def em_uso(db: Session, r: Regra) -> bool:
    """A regra está em uso quando roda no diagnóstico ou tem versão aprovada. Regra em uso não é editada diretamente:
    a mudança entra como proposta de alteração e só substitui o conteúdo depois de aprovada."""
    return bool(r.ativa) or bool(elegibilidade.aprovacoes_vigentes(_eventos(db, r)))


def registrar_validacao_tecnica(db: Session, r: Regra, executado_por: str, identidade: dict | None = None,
                                automatica: bool = False) -> dict:
    """Executa os casos positivos e negativos do validador sobre o conteúdo ATUAL da regra e grava o resultado no histórico.
    Os casos são os do catálogo de casos MAIS os exemplos da própria versão (quando executáveis), sempre rodados contra o
    critério desta versão. Grava também quando reprova (fica como evidência). Não altera a regra."""
    nome, campos_identidade = _quem(executado_por, identidade)
    if not nome:
        raise CadastroErro("Informe o nome de quem está executando a validação técnica.")
    conteudo = service.snapshot(r)
    assinatura = elegibilidade.assinatura_do_validador(r.verificacao)
    if assinatura is None:
        raise CadastroErro("Esta regra não tem validador no código: não há o que verificar.", 409)
    res = validacao_tecnica.verificar_versao(r.codigo, conteudo)
    h = integridade.hash_conteudo(conteudo)
    n_par = len(res["parametros"])
    verificacoes = ([{"etapa": "Parâmetros desta versão", "itens": n_par, "ok": all(p["ok"] for p in res["parametros"])}]
                    + [{"etapa": etapa, "itens": qtd, "ok": all(c["aprovado"] for c in res["casos"] if c.get("papel") == papel)}
                       for etapa, papel, qtd in (("Comprovação do validador (casos da aplicação)", "comprovação do validador", res["casos_do_validador"]),
                                                 ("Casos registrados para esta regra", "caso da regra", res["casos_da_regra"]),
                                                 ("Exemplos da regra (conferência complementar)", "exemplo da regra", res["casos_dos_exemplos"])) if qtd])
    db.add(RegraVersao(
        regra_id=r.id, versao=r.versao, evento=elegibilidade.EV_VALIDACAO, alterado_por=nome[:120],
        motivo=f"Verificação automática{' (após a aprovação)' if automatica else ' (executada de novo)'}: {TITULO_RESULTADO[res['categoria']]}; "
               f"{n_par} conferência(s) de parâmetros, {len(res['casos'])} caso(s) executado(s)" + (f" — {res['motivo']}" if res["motivo"] else ""),
        snapshot={"esquema": "validacao_tecnica/v1", "codigo": r.codigo, "versao": r.versao, "hash_conteudo": h,
                  "criterio": r.verificacao, "assinatura": assinatura, "resultado": res["resultado"], "motivo": res["motivo"],
                  "positivos": res["positivos"], "negativos": res["negativos"], "nao_aplicaveis": res["nao_aplicaveis"],
                  "casos": res["casos"], "ressalvas": res["ressalvas"], "origem_dos_casos": res["origem_dos_casos"],
                  "esquema_da_verificacao": "verificacao_automatica/v2", "categoria": res["categoria"], "familia": res["familia"],
                  "parametros_conferidos": res["parametros"], "verificacoes": verificacoes, "limitacao": res["limitacao"],
                  "proxima_acao": res["proxima_acao"], "responsavel": res["responsavel"], "acao_do_aprovador": res["acao_do_aprovador"],
                  "casos_do_validador": res["casos_do_validador"], "casos_do_catalogo": res["casos_da_regra"],
                  "casos_dos_exemplos": res["casos_dos_exemplos"], "exemplos_nao_executaveis": res["exemplos_nao_executaveis"],
                  "tipo_criterio": (r.verificacao or {}).get("tipo"), "automatica": bool(automatica),
                  "executado_por": nome[:120], **campos_identidade}))
    db.flush()
    return {"regra_id": r.id, "codigo": r.codigo, "resultado": res["resultado"], "motivo": res["motivo"], "versao": r.versao,
            "hash_conteudo": h, "positivos": res["positivos"], "negativos": res["negativos"], "reprovados": res["reprovados"],
            "categoria": res["categoria"], "titulo": TITULO_RESULTADO[res["categoria"]], "proxima_acao": res["proxima_acao"],
            "responsavel": res["responsavel"], "acao_do_aprovador": res["acao_do_aprovador"], "limitacao": res["limitacao"],
            "verificacoes": verificacoes}


def avaliar_proposta(db: Session, r: Regra, revisao_id: str, decisao: str, declarado_por: str, observacao: str,
                     identidade: dict | None = None, *, confirmo_autoaprovacao: bool = False, hash_vigente: str = "",
                     validar: bool = True) -> dict:
    """Decide uma proposta de alteração. Aprovar aplica o conteúdo proposto como NOVA versão e registra a aprovação dessa
    versão; a versão anterior e sua aprovação ficam no histórico. Rejeitar não muda a regra.

    Proposta escrita sobre versão que já não é a atual NÃO é aprovada (nem quando duas pessoas decidem ao mesmo tempo):
    ``service.decidir_revisao`` confere a versão de base de forma atômica. ``hash_vigente`` é o conteúdo vigente que quem
    decide viu na comparação; se mudou, recusa."""
    if decisao not in ("aprovar", "rejeitar"):
        raise CadastroErro("Decisão deve ser 'aprovar' ou 'rejeitar'.")
    nome, obs = _quem(declarado_por, identidade)[0], (observacao or "").strip()
    if not nome:
        raise CadastroErro("Informe o nome de quem está avaliando (aprovação declarada).")
    if not obs:
        raise CadastroErro("Registre a observação da decisão sobre a proposta.")
    rev = next((x for x in service.revisoes(db, r) if x["id"] == revisao_id), None)
    autor = (rev or {}).get("proposta_por") or ""
    propria = decisao == "aprovar" and bool(autor) and autor.strip().lower() == nome.strip().lower()
    if propria and not confirmo_autoaprovacao:
        raise CadastroErro(MSG_AUTOAPROVACAO, 409, {"autoaprovacao": True})
    if decisao == "aprovar" and (hash_vigente or "").strip() and hash_vigente.strip() != hash_atual(r):
        raise CadastroErro("O conteúdo vigente da regra mudou depois que a comparação foi exibida. Reabra a ficha e confira a "
                           "comparação com a versão atual. Nada foi gravado.", 409)
    try:
        service.decidir_revisao(db, r, revisao_id, decisao == "aprovar", nome[:120], obs)
    except service.VersaoDesatualizada as e:
        raise CadastroErro(str(e), 409, {"desatualizada": True, "versao_base": e.versao_base, "versao_atual": e.versao_atual}) from e
    except service.RegraErro as e:
        raise CadastroErro(str(e), 409) from e
    if decisao == "rejeitar":
        return {"regra_id": r.id, "codigo": r.codigo, "proposta": revisao_id, "decisao": "rejeitada", "versao": r.versao,
                "conteudo_alterado": False}
    av = registrar_avaliacao(db, r, "aprovar", nome, obs, hash_atual(r), identidade, confirmo_autoaprovacao=True,
                             autor=autor, proposta=revisao_id, validar=validar)
    vt = av["validacao_tecnica"]
    return {"regra_id": r.id, "codigo": r.codigo, "proposta": revisao_id, "decisao": "aprovada", "versao": r.versao,
            "conteudo_alterado": True, "hash_aprovado": av["hash_avaliado"], "autoaprovacao": av["autoaprovacao"],
            "validacao_tecnica": vt, "proximo_passo": vt["proxima_acao"]}


def propor_alteracao(db: Session, r: Regra, conteudo: dict, usuario_rotulo: str, motivo: str) -> dict:
    """Alteração de regra EM USO (roda no diagnóstico ou tem versão aprovada): fica como proposta no histórico, pelo
    mecanismo de revisão que a aplicação já tem. O conteúdo em execução não muda até a proposta ser aprovada."""
    if not em_uso(db, r):
        raise CadastroErro("Esta regra não está em uso (não roda no diagnóstico nem tem versão aprovada): edite-a diretamente.", 409)
    if not (motivo or "").strip():
        raise CadastroErro("Informe o motivo da alteração.")
    campos = {k: v for k, v in conteudo.items() if k in service.CAMPOS_CONTEUDO and v is not None}
    versao_base = r.versao
    try:
        criada = service.propor_revisao(db, r, campos, usuario_rotulo, motivo.strip(), None)
    except service.RegraErro as e:
        raise CadastroErro(str(e)) from e
    if not criada:
        raise CadastroErro("Nada a registrar: o conteúdo proposto é igual ao atual ou esta revisão já foi registrada.", 409)
    return {"regra_id": r.id, "codigo": r.codigo, "revisao_proposta": True, "conteudo_em_execucao_alterado": False,
            "versao_em_execucao": r.versao, "hash_em_execucao": hash_atual(r), "versao_base": versao_base,
            "avisos": _avisos_de_exemplos({**service.snapshot(r), **campos})}


def _avisos_de_exemplos(conteudo: dict) -> list[str]:
    """Exemplos que contradizem o critério informado (aviso; a validação técnica é que decide)."""
    try:
        return validacao_tecnica.conferir_exemplos(conteudo)
    except Exception:  # o aviso nunca impede o cadastro
        return []


def cadastrar_proposta(db: Session, dados: dict, usuario_rotulo: str, ciente_correspondencias: bool = False,
                       descoberta: dict | None = None) -> dict:
    """Cria a regra como PROPOSTA, desligada do diagnóstico, depois de conferir duplicidade. Nunca aprova."""
    origem, desc, idx = "manual", None, None
    if descoberta:
        desc = db.get(Descoberta, int(descoberta.get("id", 0)))
        idx = int(descoberta.get("indice", -1))
        if desc is None or idx < 0 or idx >= len(desc.achados) or not desc.achados[idx].get("sugestao_regra"):
            raise CadastroErro("Achado da descoberta sem sugestão de regra.", 404)
        achado = desc.achados[idx]
        sug = dict(achado["sugestao_regra"])
        dados = {**sug, **{k: v for k, v in dados.items() if v not in (None, "")},
                 "descricao": f"[{achado['tipo'].replace('_', ' ')}] {achado['descricao']}",
                 "motivo": f"Sugerida pela Descoberta de Padrões nº {desc.id}"}
        origem = "descoberta"
    dados = {**dados, "codigo": str(dados.get("codigo") or "").strip().upper(), "ativa": False}
    existentes = [{"id": x.id, "codigo": x.codigo, "titulo": x.titulo, "verificacao": x.verificacao} for x in db.scalars(select(Regra))]
    achadas = consulta.correspondencias(existentes, dados)
    identicas = [x for x in achadas if x["grau"] == "identica"]
    if identicas:
        raise CadastroErro("Já existe regra equivalente no catálogo: " + ", ".join(f"{x['codigo']} ({'; '.join(x['motivos'])})" for x in identicas)
                           + ". Use a regra existente em vez de criar outra.", 409, {"correspondencias": achadas})
    if achadas and not ciente_correspondencias:
        raise CadastroErro("Há regras parecidas no catálogo. Confira antes de cadastrar.", 409, {"correspondencias": achadas})
    try:
        r = service.criar_regra(db, dados, usuario_rotulo, origem=origem)
    except service.RegraErro as e:
        raise CadastroErro(str(e), 409 if "Já existe regra" in str(e) else 422) from e
    except IntegrityError as e:   # duas pessoas cadastraram o mesmo código ao mesmo tempo: o banco aceita só a primeira
        db.rollback()
        raise CadastroErro(f"Já existe regra com o código {dados['codigo']} (cadastrada agora por outra pessoa).", 409) from e
    if desc is not None:
        achados = list(desc.achados)
        achados[idx] = {**achados[idx], "cobertura": {"regra_id": r.id, "codigo": r.codigo, "status": r.status, "oficial": False}}
        desc.achados = achados
    db.flush()
    return {"id": r.id, "codigo": r.codigo, "situacao": "pendente", "status": r.status, "ativa_no_diagnostico": r.ativa,
            "origem": r.origem, "correspondencias_informadas": achadas, "avisos": _avisos_de_exemplos(service.snapshot(r))}
