"""Entrada na aplicação e perfis, a partir de ``segredos/perfis_acesso.json``.

Formato (os e-mails são a referência; nenhum login é digitado):

    {
      "versao": 1,
      "administradores":     ["pessoa@qa_local.org.br"],
      "gestores_governanca": ["pessoa@qa_local.org.br"],
      "entrada": { "usuarios": ["pessoa@qa_local.org.br"], "grupos_ad": ["NOME DO GRUPO"] },
      "exclusoes": [ { "sid": "S-1-5-21-…", "descricao": "conta não pessoal" } ]
    }

Duas decisões separadas:
  ENTRADA  quem pode usar a aplicação: administradores, gestores, os e-mails de ``entrada.usuarios`` e os membros dos
           grupos de ``entrada.grupos_ad``. Ninguém mais entra; não existe "todo o domínio".
  PERFIL   administrador e gestor de governança são nominais; quem entra sem perfil nominal é Analista.
  EXCLUSÃO contas que NUNCA entram, identificadas pelo SID do Active Directory (inequívoco e imutável: renomear a conta
           não a livra). A exclusão prevalece sobre o grupo de entrada, sobre a lista de entrada e sobre qualquer perfil
           individual. Serve para contas de serviço ou compartilhadas que estejam num grupo de entrada.

Cada e-mail é resolvido no diretório e só vale quando corresponde a exatamente UMA conta habilitada. E-mail sem conta
(lista de distribuição, caixa compartilhada), ambíguo ou de conta desabilitada não recebe nada e fica em ``pendencias``.

Falha fechada: arquivo ausente, ilegível, inválido, sem Administrador válido, ou diretório indisponível na carga
= ninguém entra. O arquivo é relido quando muda (sem reiniciar o serviço) e a resolução é renovada periodicamente.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import auditoria, configuracao, diretorio

log = logging.getLogger("qa_cargas.acesso")

ANALISTA, GESTOR, SENIOR, ADMIN = "analista", "gestor_governanca", "senior", "administrador"
NIVEL = {ANALISTA: 1, GESTOR: 2, SENIOR: 2, ADMIN: 3}
ROTULO = {ANALISTA: "Analista", GESTOR: "Gestor de Governança", SENIOR: "Sênior", ADMIN: "Administrador"}
# MVP 1.2: hierarquia profissional. Os identificadores internos são os MESMOS (o histórico não é reclassificado); muda o
# nome exibido quando a autorização é individual: gestor_governanca = Coordenador, analista = Pleno.
ROTULO_INDIVIDUAL = {ANALISTA: "Pleno", GESTOR: "Coordenador", SENIOR: "Sênior", ADMIN: "Administrador"}
CAP_REGRAS, CAP_QUALIDADE = "regras_aprovar", "qualidade_decidir"   # permissões funcionais individuais (seguranca.autorizacoes)


def rotulo(perfil: str) -> str:
    """Nome exibido do perfil, conforme a política de autorização vigente."""
    return (ROTULO_INDIVIDUAL if configuracao.autorizacao_individual() else ROTULO).get(perfil, perfil or "")
# Capacidade EXPLÍCITA de avaliar regras (aprovar, rejeitar, devolver, validar tecnicamente): só estes perfis.
# Não decorre do nível: o Administrador administra a ferramenta, cadastra e propõe, mas NÃO aprova regras.
APROVADORES = frozenset({SENIOR, GESTOR})
LISTAS_NOMINAIS = (("administradores", ADMIN), ("seniores", SENIOR), ("gestores_governanca", GESTOR))
RE_EMAIL = re.compile(r"^[a-z0-9][a-z0-9._%+\-']{0,63}@[a-z0-9](?:[a-z0-9\-]{0,62}\.)+[a-z]{2,24}$")
RE_SAM = re.compile(r"^[A-Za-z0-9._\-$]{1,64}$")
RE_GRUPO = re.compile(r"^[^\x00-\x1f\\/\"\[\]:;|=,+*?<>]{1,64}$")
RE_SID = re.compile(r"^S-1-5-21(-\d{1,10}){4}$")
MAX_ITENS = 500
MAX_DESCRICAO = 160


class PerfisErro(Exception):
    """Configuração recusada (mensagem em português, sem conteúdo sensível)."""


@dataclass(frozen=True)
class Identidade:
    login: str          # DOMINIO\usuario, como autenticado pelo Windows
    sam: str
    email: str
    nome: str
    perfil: str
    ip: str = ""
    origem: str = ""    # "nominal", "lista de entrada" ou "grupo do AD"; na autorização individual, a origem do registro
    permissoes: frozenset = frozenset()   # permissões funcionais INDIVIDUAIS (só na autorização individual)
    sid: str = ""                         # identificador estável da conta no diretório
    individual: bool = False              # True = autorização individual (MVP 1.2); False = política do MVP 1.1

    @property
    def nivel(self) -> int:
        return NIVEL[self.perfil]

    def pode(self, capacidade: str) -> bool:
        """Capacidade de aprovação ou de decisão de qualidade. Na autorização individual vale SÓ a permissão concedida à
        pessoa (nenhum perfil a dá sozinho); na política do MVP 1.1, o perfil Sênior ou Gestor de Governança."""
        return capacidade in self.permissoes if self.individual else self.perfil in APROVADORES

    @property
    def rotulo(self) -> str:
        """Texto gravado nos campos de autoria (``solicitado_por``, ``criado_por``, ``alterado_por``…)."""
        return (self.email or self.login)[:120]

    def publico(self) -> dict:
        return {"login": self.login, "email": self.email, "nome": self.nome, "perfil": self.perfil,
                "perfil_rotulo": rotulo(self.perfil), "permissoes_individuais": sorted(self.permissoes)}


@dataclass
class Estado:
    valido: bool
    motivo: str = ""
    config: dict = field(default_factory=dict)
    contas: dict = field(default_factory=dict)       # sam minúsculo -> {"perfil", "email", "nome", "sam", "origem"}
    grupos: list = field(default_factory=list)       # [(nome, dn)]
    excluidos: dict = field(default_factory=dict)    # sid -> {"sid", "descricao", "sam", "nome", "ativo", "encontrada"}
    sam_excluidos: set = field(default_factory=set)  # logins (minúsculos) das contas excluídas, conforme a última conferência
    pendencias: list = field(default_factory=list)   # [{"lista", "valor", "motivo"}]
    assinatura: tuple = ()
    resolvido_em: float = 0.0      # última conferência BEM-SUCEDIDA no diretório
    proxima: float = 0.0           # quando conferir de novo
    aviso: str = ""


_trava = threading.RLock()
_estado: Estado | None = None
_membros: dict[str, tuple[dict | None, float, float]] = {}   # sam -> (conta ou None, conferido em, expira em)
INDISPONIVEL = "diretório corporativo indisponível"
ARQ_ULTIMO = "perfis_ultimo_estado.json"
SEM_AUTOR = "não identificado pela aplicação (alteração feita diretamente no servidor)"


def reiniciar() -> None:
    """Esquece o que está em memória (usado pelos testes e depois de gravar a configuração)."""
    global _estado
    with _trava:
        _estado = None
        _membros.clear()


# ------------------------------------------------------------------ leitura e validação do arquivo
def _lista(valor, nome: str, erros: list[str], padrao_re: re.Pattern, minusculas: bool) -> list[str]:
    if valor is None:
        return []
    if not isinstance(valor, list) or len(valor) > MAX_ITENS:
        erros.append(f"'{nome}' deve ser uma lista com até {MAX_ITENS} itens")
        return []
    out: list[str] = []
    for v in valor:
        if not isinstance(v, str):
            erros.append(f"'{nome}' tem item que não é texto")
            continue
        t = v.strip().lower() if minusculas else v.strip()
        if not padrao_re.match(t):
            erros.append(f"'{nome}' tem item em formato inválido")
            continue
        if t.lower() in {x.lower() for x in out}:
            erros.append(f"'{nome}' tem item repetido: {t}")
            continue
        out.append(t)
    return out


def normalizar(bruto) -> tuple[dict, list[str]]:
    """Valida a forma do arquivo. Devolve a configuração normalizada e a lista de erros (vazia = válida na forma)."""
    erros: list[str] = []
    if not isinstance(bruto, dict):
        return {}, ["o arquivo deve ser um objeto JSON"]
    desconhecidas = set(bruto) - {"versao", "administradores", "seniores", "gestores_governanca", "entrada", "exclusoes", "observacao"}
    if desconhecidas:
        erros.append("chaves desconhecidas: " + ", ".join(sorted(str(k)[:30] for k in desconhecidas)))
    if bruto.get("versao", 1) != 1:
        erros.append("'versao' deve ser 1")
    entrada = bruto.get("entrada") or {}
    if not isinstance(entrada, dict) or set(entrada) - {"usuarios", "grupos_ad"}:
        erros.append("'entrada' deve ter só 'usuarios' e 'grupos_ad'")
        entrada = {}
    cfg = {"versao": 1,
           "administradores": _lista(bruto.get("administradores"), "administradores", erros, RE_EMAIL, True),
           "seniores": _lista(bruto.get("seniores"), "seniores", erros, RE_EMAIL, True),
           "gestores_governanca": _lista(bruto.get("gestores_governanca"), "gestores_governanca", erros, RE_EMAIL, True),
           "entrada": {"usuarios": _lista(entrada.get("usuarios"), "entrada.usuarios", erros, RE_EMAIL, True),
                       "grupos_ad": _lista(entrada.get("grupos_ad"), "entrada.grupos_ad", erros, RE_GRUPO, False)}}
    cfg["exclusoes"] = []
    brutas = bruto.get("exclusoes") or []
    if not isinstance(brutas, list) or len(brutas) > MAX_ITENS:
        erros.append(f"'exclusoes' deve ser uma lista com até {MAX_ITENS} itens")
        brutas = []
    for x in brutas:
        if not isinstance(x, dict) or set(x) - {"sid", "descricao"} or not isinstance(x.get("sid"), str) \
                or not isinstance(x.get("descricao", ""), str):
            erros.append("'exclusoes' tem item fora do formato {\"sid\": \"S-1-5-21-…\", \"descricao\": \"…\"}")
            continue
        sid = x["sid"].strip().upper()
        if not RE_SID.match(sid):
            erros.append("'exclusoes' tem SID em formato inválido (esperado o SID de uma conta do domínio, S-1-5-21-…)")
            continue
        if sid in {e["sid"] for e in cfg["exclusoes"]}:
            erros.append(f"'exclusoes' tem SID repetido: {sid}")
            continue
        cfg["exclusoes"].append({"sid": sid, "descricao": x.get("descricao", "").strip()[:MAX_DESCRICAO]})
    nominais = [e for lista, _ in LISTAS_NOMINAIS for e in cfg[lista]]
    ambos = {e for e in nominais if nominais.count(e) > 1}
    if ambos:
        erros.append("e-mail em dois perfis ao mesmo tempo: " + ", ".join(sorted(ambos)))
    if not cfg["administradores"]:
        erros.append("é obrigatório pelo menos um Administrador")
    return cfg, erros


def resolver(cfg: dict) -> Estado:
    """Associa cada e-mail a uma conta do diretório. Levanta ``diretorio.DiretorioErro`` se o diretório não responder."""
    emails = list(dict.fromkeys(cfg["administradores"] + cfg.get("seniores", []) + cfg["gestores_governanca"] + cfg["entrada"]["usuarios"]))
    r = diretorio.consultar(emails=emails, grupos=cfg["entrada"]["grupos_ad"], sids=[e["sid"] for e in cfg.get("exclusoes", [])])
    est = Estado(valido=True, config=cfg, resolvido_em=time.time())
    for e in cfg.get("exclusoes", []):
        achadas = r["sids"].get(e["sid"]) or []
        c = achadas[0] if achadas else {}
        est.excluidos[e["sid"]] = {"sid": e["sid"], "descricao": e["descricao"], "sam": c.get("sam", ""), "nome": c.get("nome", ""),
                                   "ativo": bool(c.get("ativo")) if achadas else None, "encontrada": bool(achadas)}
        if c.get("sam"):
            est.sam_excluidos.add(c["sam"].lower())
        if not achadas:  # a exclusão continua valendo pelo SID; só não foi possível mostrar de quem é
            est.pendencias.append({"lista": "exclusoes", "valor": e["sid"],
                                   "motivo": "nenhuma conta do domínio tem este identificador (a exclusão continua valendo)"})

    def conta_de(email: str, lista: str) -> dict | None:
        achadas = r["emails"].get(email) or []
        ativas = [c for c in achadas if c.get("ativo")]
        if not achadas:
            motivo = "não corresponde a nenhuma conta de usuário do domínio (pode ser lista de distribuição ou caixa compartilhada)"
        elif len(achadas) > 1:
            motivo = f"corresponde a {len(achadas)} contas do domínio (ambíguo)"
        elif not ativas:
            motivo = "a conta do domínio está desabilitada"
        elif not RE_SAM.match(ativas[0].get("sam") or ""):
            motivo = "a conta do domínio tem login em formato inesperado"
        elif (ativas[0].get("sid") or "").upper() in est.excluidos or ativas[0]["sam"].lower() in est.sam_excluidos:
            motivo = "a conta está na lista de exclusões, que prevalece sobre qualquer perfil"
        else:
            return ativas[0]
        est.pendencias.append({"lista": lista, "valor": email, "motivo": motivo})
        return None

    for lista, perfil, origem in (("administradores", ADMIN, "nominal"), ("seniores", SENIOR, "nominal"),
                                  ("gestores_governanca", GESTOR, "nominal"), ("entrada.usuarios", ANALISTA, "lista de entrada")):
        valores = cfg["entrada"]["usuarios"] if lista == "entrada.usuarios" else cfg.get(lista, [])
        for email in valores:
            c = conta_de(email, lista)
            if c is None:
                continue
            chave = c["sam"].lower()
            atual = est.contas.get(chave)
            if atual and NIVEL[atual["perfil"]] >= NIVEL[perfil]:
                continue  # já tem perfil igual ou maior (ex.: gestor que também está na lista de entrada)
            est.contas[chave] = {"perfil": perfil, "email": c.get("email") or email, "nome": c.get("nome") or "", "sam": c["sam"],
                                 "origem": origem}
    for g in cfg["entrada"]["grupos_ad"]:
        dns = r["grupos"].get(g) or []
        if len(dns) == 1:
            est.grupos.append((g, dns[0]))
        else:
            est.pendencias.append({"lista": "entrada.grupos_ad", "valor": g,
                                   "motivo": "grupo não encontrado no domínio" if not dns else "nome corresponde a mais de um grupo"})
    if not any(c["perfil"] == ADMIN for c in est.contas.values()):
        est.valido, est.motivo = False, "nenhum Administrador da configuração corresponde a uma conta habilitada do domínio"
    return est


def _assinatura(caminho: Path) -> tuple:
    try:
        s = caminho.stat()
        return (s.st_mtime_ns, s.st_size)
    except OSError:
        return ()


def _carregar(caminho: Path, assinatura: tuple) -> Estado:
    if not assinatura:
        return Estado(valido=False, motivo="arquivo de perfis ausente ou inacessível", assinatura=assinatura)
    try:
        bruto = json.loads(caminho.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return Estado(valido=False, motivo="arquivo de perfis ilegível (não é JSON válido)", assinatura=assinatura)
    cfg, erros = normalizar(bruto)
    if erros:
        return Estado(valido=False, motivo="arquivo de perfis inválido: " + "; ".join(erros[:5]), config=cfg, assinatura=assinatura)
    try:
        est = resolver(cfg)
    except diretorio.DiretorioErro as e:
        return Estado(valido=False, motivo=f"{INDISPONIVEL}: {e}", config=cfg, assinatura=assinatura)
    est.assinatura = assinatura
    return est


def _dif(antes: list, depois: list) -> dict:
    return {"incluidos": sorted(set(depois) - set(antes)), "removidos": sorted(set(antes) - set(depois))}


def _mudancas(anterior: dict, cfg: dict) -> dict:
    ea, en = (anterior.get("entrada") or {}), (cfg.get("entrada") or {})
    m = {"administradores": _dif(anterior.get("administradores") or [], cfg.get("administradores") or []),
         "seniores": _dif(anterior.get("seniores") or [], cfg.get("seniores") or []),
         "gestores_governanca": _dif(anterior.get("gestores_governanca") or [], cfg.get("gestores_governanca") or []),
         "entrada.usuarios": _dif(ea.get("usuarios") or [], en.get("usuarios") or []),
         "entrada.grupos_ad": _dif(ea.get("grupos_ad") or [], en.get("grupos_ad") or []),
         "exclusoes": _dif([e.get("sid") for e in anterior.get("exclusoes") or []], [e.get("sid") for e in cfg.get("exclusoes") or []])}
    return {k: v for k, v in m.items() if v["incluidos"] or v["removidos"]}


def _sha_do_arquivo(caminho: Path) -> str:
    try:
        return hashlib.sha256(caminho.read_bytes()).hexdigest()
    except OSError:
        return "ausente"


def _guardar_ultimo(sha: str, cfg: dict) -> None:
    try:
        pasta = auditoria.diretorio()
        pasta.mkdir(parents=True, exist_ok=True)
        (pasta / ARQ_ULTIMO).write_text(json.dumps({"sha256": sha, "config": cfg}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _auditar_arquivo(caminho: Path, est: Estado) -> None:
    """Registra na auditoria toda mudança do arquivo de perfis que NÃO passou pela aplicação (edição feita no servidor,
    inclusive com o serviço parado). A aplicação não sabe quem editou o arquivo e não inventa: o autor fica como não
    identificado. O que mudou (e-mails e grupos incluídos e removidos) e a data de modificação do arquivo ficam registrados."""
    sha = _sha_do_arquivo(caminho)
    try:
        ultimo = json.loads((auditoria.diretorio() / ARQ_ULTIMO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        ultimo = None
    if ultimo and ultimo.get("sha256") == sha:
        return
    try:
        quando = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(caminho.stat().st_mtime))
    except OSError:
        quando = ""
    det = {"autor": SEM_AUTOR, "arquivo_modificado_em": quando, "valido": est.valido,
           "origem": "primeiro registro do arquivo de perfis" if ultimo is None else "alteração externa do arquivo de perfis"}
    if ultimo is not None:
        det["mudancas"] = _mudancas(ultimo.get("config") or {}, est.config or {})
    if not est.valido:
        det["motivo"] = est.motivo[:300]
    auditoria.registrar("permissoes.arquivo", alvo=caminho.name, resultado="ok" if est.valido else "falhou", detalhes=det)
    _guardar_ultimo(sha, est.config or {})


def estado() -> Estado:
    """Estado vigente. Relê o arquivo quando ele muda e confere de novo as contas no diretório a cada
    ``ACESSO_DIRETORIO_TTL_S``. Com o diretório fora do ar, a última conferência bem-sucedida vale por no máximo
    ``ACESSO_DIRETORIO_VALIDADE_MAX_S``; depois disso, falha fechada."""
    global _estado
    caminho = configuracao.arquivo_perfis()
    with _trava:
        ass = _assinatura(caminho)
        atual = _estado
        agora = time.time()
        mudou = atual is None or atual.assinatura != ass
        if not mudou and agora < atual.proxima:
            return atual
        novo = _carregar(caminho, ass)
        sem_diretorio = not novo.valido and novo.motivo.startswith(INDISPONIVEL)
        if not mudou and atual.valido and sem_diretorio:
            limite = configuracao.validade_maxima_s()
            if agora - atual.resolvido_em <= limite:
                # mesmo arquivo, diretório fora do ar: a última conferência boa continua valendo, por tempo limitado
                atual.aviso = f"{novo.motivo} — mantida a última conferência válida (vale por até {limite // 60} min sem o diretório)"
                atual.proxima = agora + 60
                log.warning("Controle de acesso: %s.", atual.aviso)
                return atual
            novo.motivo = (f"{INDISPONIVEL} há mais de {limite // 60} min: a última conferência das identidades venceu")
        novo.proxima = agora + (60 if sem_diretorio else configuracao.ttl_diretorio_s())
        if mudou:
            _membros.clear()
            _auditar_arquivo(caminho, novo)
        if novo.valido:
            log.info("Controle de acesso: perfis carregados (%d conta(s) nominal(is), %d grupo(s), %d pendência(s)).",
                     len(novo.contas), len(novo.grupos), len(novo.pendencias))
        else:
            log.error("Controle de acesso em FALHA FECHADA: %s.", novo.motivo)
        _estado = novo
        return novo


# ------------------------------------------------------------------ identificação de um pedido
def separar_login(bruto: str) -> tuple[str, str] | None:
    """``DOMINIO\\usuario`` -> (DOMINIO, usuario). Qualquer outra forma é recusada."""
    partes = (bruto or "").strip().split("\\")
    if len(partes) != 2 or not partes[0] or not RE_SAM.match(partes[1]) or not RE_SAM.match(partes[0]):
        return None
    return partes[0].upper(), partes[1]


def _membro_de_grupo(sam: str, est: Estado) -> dict | None:
    """Conta (``sam``, ``email``, ``nome``) se o login é membro habilitado de algum grupo de entrada; senão ``None``."""
    if not est.grupos:
        return None
    chave = sam.lower()
    agora = time.time()
    with _trava:
        em_cache = _membros.get(chave)
        if em_cache and em_cache[2] > agora:
            return em_cache[0]
    try:
        r = diretorio.consultar(membro={"sam": sam, "dns": [dn for _, dn in est.grupos]})
        conta = (r.get("conta") or {"sam": sam, "email": "", "nome": ""}) if r["membro"] else None
    except diretorio.DiretorioErro as e:
        # diretório fora do ar: quem JÁ foi conferido como membro continua valendo por tempo limitado; os demais, não
        if em_cache and em_cache[0] and agora - em_cache[1] <= configuracao.validade_maxima_s():
            with _trava:
                _membros[chave] = (em_cache[0], em_cache[1], agora + 60)
            return em_cache[0]
        log.warning("Controle de acesso: não foi possível conferir os grupos de um usuário (%s); acesso negado.", e)
        return None
    with _trava:
        _membros[chave] = (conta, agora, agora + configuracao.ttl_grupos_s())
    return conta


def _conta_habilitada(sid: str) -> dict | None:
    """Conta do SID se existir e estiver habilitada (autorização excepcional, fora do grupo). Mesma validade do grupo."""
    chave = "sid:" + sid
    agora = time.time()
    with _trava:
        em_cache = _membros.get(chave)
        if em_cache and em_cache[2] > agora:
            return em_cache[0]
    try:
        achadas = diretorio.consultar(sids=[sid])["sids"].get(sid) or []
        conta = achadas[0] if len(achadas) == 1 and achadas[0].get("ativo") else None
    except diretorio.DiretorioErro as e:
        if em_cache and em_cache[0] and agora - em_cache[1] <= configuracao.validade_maxima_s():
            with _trava:
                _membros[chave] = (em_cache[0], em_cache[1], agora + 60)
            return em_cache[0]
        log.warning("Controle de acesso: não foi possível conferir uma conta no diretório (%s); acesso negado.", e)
        return None
    with _trava:
        _membros[chave] = (conta, agora, agora + configuracao.ttl_grupos_s())
    return conta


def _identificar_individual(dom: str, sam: str, ip: str, est: Estado) -> tuple[Identidade | None, str]:
    """MVP 1.2. Precedência: conta habilitada → sem bloqueio → elegível → autorização individual ativa. O grupo é só
    elegibilidade: sem registro ativo em ``acesso_autorizacoes`` ninguém entra, e nenhum registro vence exclusão,
    conta desabilitada ou falta de elegibilidade. Lido a cada pedido: a revogação vale para o pedido seguinte."""
    from sqlalchemy.exc import SQLAlchemyError

    from . import autorizacoes
    m = _membro_de_grupo(sam, est)                 # só devolve conta HABILITADA e membro (direto ou aninhado)
    try:
        if m:
            sid = (m.get("sid") or "").upper()
            if sid in est.excluidos:
                return None, "conta_excluida"
            if not RE_SID.match(sid):
                return None, "nao_elegivel"
            aut = autorizacoes.por_sid(sid)
            if aut is None:
                return None, "aguardando_concessao"
        else:
            aut = autorizacoes.por_sam_fora_do_grupo(sam) if configuracao.concessao_excepcional() else None
            if aut is None or aut["sid"] in est.excluidos:
                return None, "nao_elegivel"
            m = _conta_habilitada(aut["sid"])
            if m is None or (m.get("sam") or "").lower() != sam.lower():
                return None, "nao_elegivel"
    except SQLAlchemyError:
        log.error("Controle de acesso em FALHA FECHADA: a estrutura de autorizações individuais não está disponível neste banco.")
        return None, "configuracao_invalida"
    if aut["situacao"] != autorizacoes.ATIVA:
        return None, "acesso_revogado"
    return Identidade(f"{dom}\\{m.get('sam') or sam}", m.get("sam") or sam, (m.get("email") or aut["email"] or "").lower(), m.get("nome") or aut["nome"] or "",
                      aut["perfil"], ip, aut["origem"], frozenset(aut["permissoes"]), aut["sid"], True), ""


def identificar(login_bruto: str, ip: str = "") -> tuple[Identidade | None, str]:
    """Identidade e perfil do login autenticado pelo proxy, ou ``(None, motivo)``."""
    est = estado()
    if not est.valido:
        return None, "configuracao_invalida"
    sep = separar_login(login_bruto)
    if sep is None:
        return None, "login_invalido"
    dom, sam = sep
    if dom != configuracao.dominio():
        return None, "dominio_nao_aceito"
    if sam.lower() in est.sam_excluidos:           # a exclusão prevalece sobre perfil individual, lista e grupo
        return None, "conta_excluida"
    if configuracao.autorizacao_individual():      # MVP 1.2: sem retorno à concessão pelo grupo
        return _identificar_individual(dom, sam, ip, est)
    c = est.contas.get(sam.lower())
    if c:
        return Identidade(f"{dom}\\{c['sam']}", c["sam"], c["email"], c["nome"], c["perfil"], ip, c["origem"]), ""
    m = _membro_de_grupo(sam, est)
    if m and (m.get("sid") or "").upper() in est.excluidos:   # conferência pelo SID devolvido pelo diretório agora
        return None, "conta_excluida"
    if m:
        return Identidade(f"{dom}\\{sam}", sam, (m.get("email") or "").lower(), m.get("nome") or "", ANALISTA, ip, "grupo do AD"), ""
    return None, "sem_autorizacao_de_entrada"


# ------------------------------------------------------------------ consulta e gravação (Administrador)
def retrato() -> dict:
    """O que o Administrador vê: a configuração, a conta que cada e-mail resolveu e as pendências. Sem segredos."""
    est = estado()
    cfg = est.config or {"administradores": [], "seniores": [], "gestores_governanca": [], "entrada": {"usuarios": [], "grupos_ad": []}}
    por_email = {c["email"].lower(): c for c in est.contas.values()}

    def linhas(emails: list[str]) -> list[dict]:
        out = []
        for e in emails:
            c = por_email.get(e)
            p = next((x["motivo"] for x in est.pendencias if x["valor"] == e), "")
            out.append({"email": e, "valido": bool(c) and not p, "nome": c["nome"] if c else "",
                        "login": f"{configuracao.dominio()}\\{c['sam']}" if c else "", "pendencia": p})
        return out

    return {"valido": est.valido, "motivo": est.motivo, "aviso": est.aviso,
            "administradores": linhas(cfg.get("administradores", [])),
            "seniores": linhas(cfg.get("seniores", [])),
            "gestores_governanca": linhas(cfg.get("gestores_governanca", [])),
            "aprovadores_de_regras": [ROTULO[p] for p in (SENIOR, GESTOR)],
            "entrada": {"usuarios": linhas(cfg.get("entrada", {}).get("usuarios", [])),
                        "grupos_ad": [{"grupo": g, "valido": any(n == g for n, _ in est.grupos),
                                       "pendencia": next((x["motivo"] for x in est.pendencias if x["valor"] == g), "")}
                                      for g in cfg.get("entrada", {}).get("grupos_ad", [])]},
            "exclusoes": [{"sid": x["sid"], "descricao": x["descricao"], "login": f"{configuracao.dominio()}\\{x['sam']}" if x["sam"] else "",
                           "nome": x["nome"], "encontrada": x["encontrada"], "ativa": x["ativo"]} for x in est.excluidos.values()],
            "diretorio": configuracao.diretorio_tipo(), "analista_automatico": not configuracao.autorizacao_individual(),
            "autorizacao": "individual" if configuracao.autorizacao_individual() else "grupo",
            "precedencia": ["Conta excluída: acesso negado (prevalece sobre tudo)", "Administrador (e-mail individual)",
                            "Sênior (e-mail individual)", "Gestor de Governança (e-mail individual)", "Analista (lista de entrada ou grupo do AD)", "Acesso negado"],
            "gravavel": configuracao.perfis_gravaveis(), "arquivo": configuracao.arquivo_perfis().name,
            "atualizacao_s": configuracao.ttl_diretorio_s(), "validade_sem_diretorio_s": configuracao.validade_maxima_s()}


def salvar(bruto: dict) -> tuple[Estado, dict]:
    """Valida, resolve no diretório e grava a nova configuração. Recusa o que deixaria a aplicação sem Administrador
    válido. Devolve o novo estado e o resumo do que mudou (para a auditoria). Nada é gravado em caso de recusa."""
    if not configuracao.perfis_gravaveis():
        raise PerfisErro("A alteração de perfis pela aplicação está desabilitada: o arquivo de perfis é alterado por um "
                         "administrador diretamente no servidor. Nada foi gravado.")
    cfg, erros = normalizar(bruto)
    if erros:
        raise PerfisErro("Configuração recusada: " + "; ".join(erros[:5]) + ". Nada foi gravado.")
    try:
        novo = resolver(cfg)
    except diretorio.DiretorioErro as e:
        raise PerfisErro(f"Não foi possível conferir os e-mails no diretório corporativo ({e}). Nada foi gravado.") from e
    if not novo.valido:
        raise PerfisErro("Configuração recusada: ela deixaria a aplicação sem nenhum Administrador válido "
                         "(é preciso ao menos um e-mail de Administrador que corresponda a uma conta habilitada). Nada foi gravado.")
    caminho = configuracao.arquivo_perfis()
    with _trava:
        anterior = (estado().config or {})
        texto = json.dumps(cfg, ensure_ascii=False, indent=2) + "\n"
        tmp = caminho.with_name(caminho.name + ".novo")
        try:
            if caminho.exists():
                caminho.with_name(caminho.name + ".anterior").write_bytes(caminho.read_bytes())
            tmp.write_text(texto, encoding="utf-8")
            os.replace(tmp, caminho)
        except OSError as e:
            tmp.unlink(missing_ok=True)
            raise PerfisErro("O serviço não tem permissão para gravar o arquivo de perfis. Nada foi alterado; "
                             "o arquivo pode ser editado por um administrador do servidor.") from e
        _guardar_ultimo(_sha_do_arquivo(caminho), cfg)  # esta mudança tem autor: não é registrada como externa
        reiniciar()
        vigente = estado()
    return vigente, _mudancas(anterior, cfg)
