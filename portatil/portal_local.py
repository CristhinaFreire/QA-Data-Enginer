"""Autenticação LOCAL da versão portátil. Faz, na própria máquina, o papel que o servidor web corporativo faz na instalação
original: identifica o usuário e repassa o pedido ao backend com a identidade e o segredo combinados.

  * escuta só em 127.0.0.1;
  * entrada por conta FICTÍCIA do diretório local + senha local definida na instalação (guardada só como resumo);
  * sessão em memória (cookie HttpOnly, SameSite=Strict), encerrada em /sair ou ao parar a aplicação;
  * descarta qualquer cabeçalho de identidade enviado pelo navegador e grava os do contrato com o backend;
  * publica a aplicação em /qa-carga/, como na instalação original.
Não é um mecanismo de autenticação corporativa: serve ao uso local, por quem instalou o pacote.
"""
from __future__ import annotations

import html
import http.client
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from comum import DOMINIO, PREFIXO, conferir_senha, contas

COOKIE = "qa_local_sessao"
DURACAO_S = 8 * 3600
DESCARTAR = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers", "transfer-encoding", "upgrade",
             "x-usuario", "x-forwarded-for", "x-forwarded-user", "x-forwarded-host", "x-local-token"}
PAGINA = """<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>QA Local - entrada local</title><style>
body{{font-family:Segoe UI,Arial,sans-serif;background:#f3f5f8;color:#1c2733;margin:0;display:flex;min-height:100vh;align-items:center;justify-content:center}}
main{{background:#fff;border:1px solid #d5dbe3;border-radius:10px;padding:28px 32px;width:min(440px,92vw)}}
h1{{font-size:20px;margin:0 0 4px}} p{{font-size:13px;line-height:1.45;color:#4a5868;margin:6px 0 14px}}
label{{display:block;font-size:13px;font-weight:600;margin:14px 0 4px}}
select,input{{width:100%;box-sizing:border-box;padding:9px;font-size:14px;border:1px solid #b9c2cd;border-radius:6px;background:#fff;color:inherit}}
button{{margin-top:20px;width:100%;padding:10px;font-size:15px;font-weight:600;border:0;border-radius:6px;background:#1f4e79;color:#fff;cursor:pointer}}
.erro{{background:#fdecea;border:1px solid #f1b5ae;color:#8a1f14;padding:8px 10px;border-radius:6px;font-size:13px}}
.nota{{font-size:12px;color:#5c6a79;margin-top:16px}}</style></head><body><main>
<h1>Engenharia de Dados | QA Local</h1>
<p>Versão portátil para execução local. As contas abaixo são <strong>fictícias</strong> e os dados são <strong>sintéticos</strong>.</p>
{erro}<form method="post" action="/entrar" autocomplete="off">
<label for="conta">Conta local</label><select id="conta" name="conta">{opcoes}</select>
<label for="senha">Senha local (definida na instalação)</label><input id="senha" name="senha" type="password" required autofocus>
<button type="submit">Entrar</button></form>
<p class="nota">A autenticação é local a este computador. Para trocar de conta, acesse <code>/sair</code>.</p></main></body></html>"""


class Sessoes:
    def __init__(self):
        self._itens: dict[str, tuple[str, float]] = {}
        self._trava = threading.Lock()

    def criar(self, sam: str) -> str:
        t = secrets.token_urlsafe(32)
        with self._trava:
            self._itens[t] = (sam, time.time() + DURACAO_S)
        return t

    def usuario(self, token: str | None) -> str | None:
        if not token:
            return None
        with self._trava:
            item = self._itens.get(token)
            if not item:
                return None
            if item[1] < time.time():
                del self._itens[token]
                return None
            return item[0]

    def encerrar(self, token: str | None) -> None:
        with self._trava:
            self._itens.pop(token or "", None)


def fabrica(porta_backend: int, segredo: str, sessoes: Sessoes, token_controle: str, ao_parar):
    class Portal(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "QACargasLocal"
        sys_version = ""

        # ------------------------------------------------------------ respostas próprias
        def _resposta(self, status: int, corpo: bytes = b"", tipo: str = "text/html; charset=utf-8", extra: dict | None = None):
            self.send_response(status)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(corpo)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Connection", "close")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(corpo)
            self.close_connection = True

        def _redirecionar(self, destino: str, extra: dict | None = None):
            self._resposta(302, b"", extra={"Location": destino, **(extra or {})})

        def _cookie(self) -> str | None:
            for parte in (self.headers.get("Cookie") or "").split(";"):
                nome, _, valor = parte.strip().partition("=")
                if nome == COOKIE:
                    return valor
            return None

        def _pagina_entrada(self, erro: str = "", status: int = 200):
            opcoes = "".join(f'<option value="{html.escape(c["sam"])}">{html.escape(c["nome"])} - {html.escape(c["sam"])}</option>' for c in contas())
            bloco = f'<div class="erro">{html.escape(erro)}</div>' if erro else ""
            self._resposta(status, PAGINA.format(erro=bloco, opcoes=opcoes).encode("utf-8"))

        def _mesma_origem(self) -> bool:
            origem = self.headers.get("Origin")
            if not origem:
                return True
            return urlsplit(origem).netloc.lower() == (self.headers.get("Host") or "").lower()

        # ------------------------------------------------------------ roteamento
        def _atender(self):
            caminho, _, consulta = self.path.partition("?")
            n = int(self.headers.get("Content-Length") or 0)
            corpo = self.rfile.read(n) if n else b""
            if caminho == "/__local/parar":
                if self.command == "POST" and secrets.compare_digest(self.headers.get("X-Local-Token") or "", token_controle):
                    self._resposta(200, b'{"parando": true}', "application/json")
                    threading.Thread(target=ao_parar, daemon=True).start()
                else:
                    self._resposta(403, b'{"erro": "recusado"}', "application/json")
                return
            if caminho == "/entrar":
                if self.command == "POST":
                    return self._entrar(corpo)
                return self._pagina_entrada()
            if caminho == "/sair":
                sessoes.encerrar(self._cookie())
                return self._redirecionar("/entrar", {"Set-Cookie": f"{COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict"})
            if caminho in ("", "/", PREFIXO):
                return self._redirecionar(PREFIXO + "/" + ("?" + consulta if consulta else ""))
            if not caminho.startswith(PREFIXO + "/"):
                return self._resposta(404, "Página não encontrada.".encode("utf-8"), "text/plain; charset=utf-8")
            sam = sessoes.usuario(self._cookie())
            if not sam:
                if self.command == "GET" and "text/html" in (self.headers.get("Accept") or ""):
                    return self._redirecionar("/entrar")
                return self._resposta(401, json.dumps({"detail": "Sessão local encerrada. Entre novamente em /entrar."}).encode("utf-8"), "application/json")
            self._encaminhar(sam, self.path[len(PREFIXO):], corpo)

        def _entrar(self, corpo: bytes):
            if not self._mesma_origem():
                return self._resposta(403, "Origem recusada.".encode("utf-8"), "text/plain; charset=utf-8")
            campos = parse_qs(corpo.decode("utf-8", "replace"))
            sam = (campos.get("conta") or [""])[0]
            senha = (campos.get("senha") or [""])[0]
            valida = sam in {c["sam"] for c in contas()}
            if not (conferir_senha(senha) and valida):
                time.sleep(1.0)
                return self._pagina_entrada("Conta ou senha local incorreta.", 401)
            token = sessoes.criar(sam)
            self._redirecionar(PREFIXO + "/", {"Set-Cookie": f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict"})

        def _encaminhar(self, sam: str, caminho: str, corpo: bytes):
            cab = {}
            for k, v in self.headers.items():
                kl = k.lower()
                if kl in DESCARTAR or kl == "host" or (kl.startswith("x-qa-") and kl != "x-qa-csrf"):
                    continue
                if kl == "cookie":   # a sessão local não é repassada ao backend
                    v = "; ".join(p.strip() for p in v.split(";") if p.strip().partition("=")[0] != COOKIE)
                    if not v:
                        continue
                cab[k] = v
            cab.update({"X-QA-Segredo": segredo, "X-QA-Usuario": f"{DOMINIO}\\{sam}", "X-QA-IP": self.client_address[0],
                        "X-QA-Host": self.headers.get("Host", ""), "Connection": "close"})
            con = http.client.HTTPConnection("127.0.0.1", porta_backend, timeout=900)
            try:
                con.request(self.command, caminho, body=corpo or None, headers=cab)
                r = con.getresponse()
                dados = r.read()
                self.send_response(r.status)
                for k, v in r.getheaders():
                    if k.lower() not in DESCARTAR and k.lower() != "content-length":
                        self.send_header(k, v)
                self.send_header("Content-Length", str(len(dados)))
                self.send_header("Connection", "close")
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(dados)
            except OSError as e:
                self._resposta(502, f"Aplicação indisponível ({type(e).__name__}).".encode("utf-8"), "text/plain; charset=utf-8")
            finally:
                con.close()
            self.close_connection = True

        do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = do_PATCH = do_OPTIONS = _atender

        def log_message(self, *a):  # sem registro de pedidos: nada de senha ou cookie em arquivo
            pass
    return Portal


def criar(porta: int, porta_backend: int, segredo: str, token_controle: str, ao_parar) -> ThreadingHTTPServer:
    servidor = ThreadingHTTPServer(("127.0.0.1", porta), fabrica(porta_backend, segredo, Sessoes(), token_controle, ao_parar))
    servidor.daemon_threads = True
    return servidor
