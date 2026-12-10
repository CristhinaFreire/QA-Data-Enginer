"""Camada ASGI que aplica identidade, entrada, perfil, proteção contra CSRF e auditoria a TODO pedido.

Com ``ACESSO_MODO=desligado`` não faz nada. Com ``ligado``:

  * ``GET /api/saude`` responde sem identidade (monitoramento local); todo o resto exige o segredo do proxy;
  * a identidade é o login que o proxy autenticado grava em ``X-QA-Usuario`` (ele SOBRESCREVE o que o cliente mandar);
    ``X-Usuario`` e qualquer outro cabeçalho do navegador não são identidade;
  * gravações exigem ``X-QA-CSRF`` (valor que só a própria página consegue ler) e origem do mesmo site;
  * o resultado de cada gravação, cada acesso e cada recusa vai para a auditoria.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import threading
import time
from datetime import date
from html import escape
from urllib.parse import urlsplit

from . import auditoria, configuracao, downloads, perfis, politica

log = logging.getLogger("qa_cargas.acesso")

CAB_SEGREDO, CAB_USUARIO, CAB_IP, CAB_HOST, CAB_CSRF = b"x-qa-segredo", b"x-qa-usuario", b"x-qa-ip", b"x-qa-host", b"x-qa-csrf"
LIVRES = {"/api/saude"}
CHAVE_ESCOPO = "qa_identidade"
CHAVE_AUDITADO = "qa_auditado"
MIN_SEGREDO = 32

_trava = threading.Lock()
_segredo_cache: tuple[tuple, bytes] = ((), b"")
_vistos_hoje: tuple[date, set] = (date.min, set())
_recusas_recentes: dict[tuple, float] = {}

MOTIVOS = {
    "sem_segredo": (401, "Acesso direto não permitido. Use o endereço publicado da aplicação."),
    "segredo_nao_configurado": (503, "Controle de acesso sem segredo configurado. A aplicação está fechada até a correção."),
    "sem_usuario": (401, "O servidor de publicação não informou o usuário autenticado."),
    "configuracao_invalida": (503, "Controle de acesso com configuração inválida. A aplicação está fechada até a correção pelo administrador."),
    "login_invalido": (403, "Identidade recebida em formato não reconhecido."),
    "dominio_nao_aceito": (403, "Sua conta não pertence ao domínio aceito por esta aplicação."),
    "sem_autorizacao_de_entrada": (403, "Sua conta não está autorizada a acessar esta aplicação. Solicite o acesso à administração do QA Local."),
    "aguardando_concessao": (403, "Sua conta é elegível, mas ainda não recebeu a concessão individual de acesso a esta aplicação. "
                                  "Solicite o acesso à administração do QA Local."),
    "acesso_revogado": (403, "O acesso desta conta a esta aplicação foi revogado. Procure a administração do QA Local."),
    "nao_elegivel": (403, "Sua conta não é elegível para acessar esta aplicação. Procure a administração do QA Local."),
    "conta_excluida": (403, "Esta conta não está autorizada a acessar esta aplicação: ela consta na lista de contas excluídas. "
                            "Use a sua conta individual ou procure a administração do QA Local."),
    "perfil_insuficiente": (403, "Seu perfil não permite esta operação. Nada foi gravado."),
    "csrf": (403, "Pedido recusado: não partiu da própria aplicação (proteção contra requisição forjada). Recarregue a página e tente de novo. Nada foi gravado."),
}


def segredo() -> bytes:
    """Segredo compartilhado com o proxy, lido de arquivo (relido quando muda). Vazio = não configurado."""
    global _segredo_cache
    caminho = configuracao.arquivo_segredo()
    try:
        s = caminho.stat()
        ass = (str(caminho), s.st_mtime_ns, s.st_size)
    except OSError:
        return b""
    with _trava:
        if _segredo_cache[0] == ass:
            return _segredo_cache[1]
    try:
        valor = caminho.read_bytes().strip()
    except OSError:
        return b""
    if len(valor) < MIN_SEGREDO:
        valor = b""
    with _trava:
        _segredo_cache = (ass, valor)
    return valor


def token_csrf(login: str) -> str:
    """Valor que a página recebe em ``/api/acesso/eu`` e devolve em toda gravação. Outro site não consegue lê-lo."""
    return hmac.new(segredo(), b"csrf|" + login.lower().encode("utf-8"), hashlib.sha256).hexdigest()


def _cab(scope) -> dict[bytes, bytes]:
    return {k.lower(): v for k, v in scope.get("headers") or []}


def _texto(v: bytes | None) -> str:
    return (v or b"").decode("latin-1").strip()


def _mesma_origem(cab: dict[bytes, bytes]) -> bool:
    sfs = _texto(cab.get(b"sec-fetch-site")).lower()
    if sfs and sfs not in ("same-origin", "none"):
        return False
    origem = _texto(cab.get(b"origin"))
    if not origem:
        return True  # sem Origin (cliente que não é navegador): o token continua obrigatório
    if origem == "null":
        return False
    esperado = (_texto(cab.get(CAB_HOST)) or _texto(cab.get(b"host"))).lower()
    return bool(esperado) and urlsplit(origem).netloc.lower() == esperado


def _primeiro_do_dia(sam: str) -> bool:
    global _vistos_hoje
    hoje = date.today()
    with _trava:
        if _vistos_hoje[0] != hoje:
            _vistos_hoje = (hoje, set())
        if sam.lower() in _vistos_hoje[1]:
            return False
        _vistos_hoje[1].add(sam.lower())
        return True


def _recusa_repetida(chave: tuple) -> bool:
    """Evita uma linha de auditoria por arquivo estático quando alguém sem acesso abre a página."""
    agora = time.time()
    with _trava:
        for k in [k for k, t in _recusas_recentes.items() if agora - t > 60]:
            _recusas_recentes.pop(k, None)
        if chave in _recusas_recentes:
            return True
        _recusas_recentes[chave] = agora
        return False


async def _responder(send, status: int, mensagem: str, html: bool, login: str = "") -> None:
    if html:
        corpo = ("<!doctype html><html lang='pt-BR'><meta charset='utf-8'>"
                 "<meta name='viewport' content='width=device-width, initial-scale=1'><title>QA Local — acesso</title>"
                 "<body style='font-family:Segoe UI,Arial,sans-serif;max-width:640px;margin:12vh auto;padding:0 24px;color:#1d2733'>"
                 "<h1 style='font-size:20px'>Engenharia de Dados | QA Local</h1>"
                 f"<p>{escape(mensagem)}</p>"
                 + (f"<p style='color:#5b6878'>Conta identificada: <b>{escape(login)}</b></p>" if login else "")
                 + "</body></html>").encode("utf-8")
        tipo = b"text/html; charset=utf-8"
    else:
        corpo = json.dumps({"detail": mensagem}, ensure_ascii=False).encode("utf-8")
        tipo = b"application/json; charset=utf-8"
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", tipo), (b"content-length", str(len(corpo)).encode()), (b"cache-control", b"no-store")]})
    await send({"type": "http.response.body", "body": corpo})


class CamadaDeAcesso:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not configuracao.ligado():
            if scope["type"] == "websocket" and configuracao.ligado():
                await send({"type": "websocket.close", "code": 1008})
                return
            await self.app(scope, receive, send)
            return
        caminho, metodo = scope.get("path") or "/", (scope.get("method") or "GET").upper()
        if caminho in LIVRES and metodo in ("GET", "HEAD"):
            await self.app(scope, receive, send)
            return
        cab = _cab(scope)
        eh_api = caminho.startswith("/api/")
        html = not eh_api and metodo == "GET"
        ip = _texto(cab.get(CAB_IP))[:60]
        # pedido de arquivo (download ou exportação): toda tentativa fica na auditoria, inclusive as negadas
        dl = downloads.classificar(metodo, caminho[4:], scope.get("query_string") or b"") if eh_api else None

        async def recusar(motivo: str, ident: perfis.Identidade | None = None, login: str = "", minimo: str = "", op: str = ""):
            status, msg = MOTIVOS[motivo]
            quem = ident.login if ident else login
            # recusas de ENTRADA repetidas (uma por arquivo da pagina) viram uma linha; recusas de perfil e CSRF ficam todas
            if dl is not None or ident is not None or not _recusa_repetida((quem.lower(), motivo, "api" if eh_api else "pagina")):
                auditoria.registrar((dl.operacao if dl else op) or "entrada", login=quem, email=ident.email if ident else "", nome=ident.nome if ident else "",
                                    perfil=ident.perfil if ident else "", ip=ip, metodo=metodo, alvo=caminho, resultado="recusado",
                                    http=status, detalhes={**(dl.detalhes if dl else {}), "motivo": motivo, "perfil_exigido": minimo})
            await _responder(send, status, msg, html, quem if motivo in ("sem_autorizacao_de_entrada", "conta_excluida", "aguardando_concessao",
                                                                         "acesso_revogado", "nao_elegivel") else "")

        seg = segredo()
        if not seg:
            log.error("Controle de acesso ligado sem segredo do proxy configurado: aplicação fechada.")
            await recusar("segredo_nao_configurado")
            return
        if not hmac.compare_digest(cab.get(CAB_SEGREDO, b""), seg):
            await recusar("sem_segredo")
            return
        login = _texto(cab.get(CAB_USUARIO))
        if not login:
            await recusar("sem_usuario")
            return
        ident, motivo = perfis.identificar(login, ip)
        if ident is None:
            await recusar(motivo, login=login[:150])
            return

        minimo, operacao, _ = politica.classificar(metodo, caminho[4:]) if eh_api else (perfis.ANALISTA, "pagina", True)
        if not politica.permitido(ident.perfil, minimo, ident):
            await recusar("perfil_insuficiente", ident, minimo=minimo, op=operacao)
            return
        gravacao = metodo not in politica.SEGUROS
        if gravacao and not (hmac.compare_digest(cab.get(CAB_CSRF, b""), token_csrf(ident.login).encode("ascii")) and _mesma_origem(cab)):
            await recusar("csrf", ident, op=operacao)
            return

        scope[CHAVE_ESCOPO] = ident
        dados = {"login": ident.login, "email": ident.email, "nome": ident.nome, "perfil": ident.perfil, "ip": ip}
        if _primeiro_do_dia(ident.sam) or (caminho == "/" and metodo == "GET"):
            auditoria.registrar("acesso", metodo=metodo, alvo=caminho, detalhes={"origem": ident.origem}, **dados)
        if dl is not None:
            await downloads.acompanhar(self.app, scope, receive, send, dl, dados, _responder)
            return
        if not gravacao:
            await self.app(scope, receive, send)
            return

        status = {"codigo": 0}

        async def enviar(mensagem):
            if mensagem["type"] == "http.response.start":
                status["codigo"] = mensagem["status"]
            await send(mensagem)

        try:
            await self.app(scope, receive, enviar)
        finally:
            c = status["codigo"]
            if not scope.get(CHAVE_AUDITADO):  # a rota que registra o próprio evento (com detalhes) marca o pedido
                auditoria.registrar(operacao, metodo=metodo, alvo=caminho, http=c or None,
                                    resultado="ok" if 200 <= c < 400 else ("recusado" if c in (401, 403) else "falhou"), **dados)
