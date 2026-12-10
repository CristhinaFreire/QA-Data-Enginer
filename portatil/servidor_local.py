"""Inicia a versão portátil: backend (127.0.0.1, porta interna) e autenticação local (127.0.0.1, porta do navegador).

Uso (pelo INICIAR.bat):  .venv\\Scripts\\python.exe -B portatil\\servidor_local.py [--porta 8765] [--sem-navegador]
Um único processo. Para encerrar: PARAR.bat, ou Ctrl+C nesta janela.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import secrets
import socket
import sqlite3
import sys
import threading
import time
import urllib.request
import webbrowser
from logging.handlers import RotatingFileHandler

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import comum  # noqa: E402


def porta_livre(porta: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", porta)) != 0


def falhar(mensagem: str) -> int:
    print("ERRO: " + mensagem)
    return 1


def main() -> int:
    ap = argparse.ArgumentParser(description="QA Local - execução local")
    ap.add_argument("--porta", type=int, default=None)
    ap.add_argument("--sem-navegador", action="store_true")
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except (AttributeError, ValueError):
        pass
    porta, porta_backend = comum.portas(a.porta)

    for arq, o_que in ((comum.ARQ_SEGREDO, "segredo local"), (comum.ARQ_SENHA, "senha local"), (comum.BANCO, "banco de dados"),
                       (comum.ARQ_DIRETORIO, "diretório local"), (comum.ARQ_PERFIS, "perfis locais")):
        if not arq.is_file():
            return falhar(f"{o_que} ausente ({arq.name}). Execute INSTALAR.bat antes de iniciar.")
    if comum.ARQ_CONTROLE.is_file():
        try:
            anterior = json.loads(comum.ARQ_CONTROLE.read_text(encoding="utf-8"))
            if not porta_livre(int(anterior.get("porta", 0))):
                return falhar(f"a aplicação já parece estar em execução em http://127.0.0.1:{anterior['porta']}{comum.PREFIXO}/ . Use PARAR.bat.")
        except (OSError, ValueError):
            pass
    for p in (porta, porta_backend):
        if not porta_livre(p):
            return falhar(f"a porta {p} está em uso por outro programa. Inicie com outra porta: INICIAR.bat 8865")
    con = sqlite3.connect(comum.BANCO.as_uri() + "?mode=ro", uri=True)
    try:
        versao = con.execute("PRAGMA user_version").fetchone()[0]
    finally:
        con.close()
    if versao != comum.ESQUEMA_ESPERADO:
        return falhar(f"o banco está no esquema {versao}; esta versão espera {comum.ESQUEMA_ESPERADO}.")

    comum.aplicar_ambiente()
    os.chdir(comum.RAIZ)
    sys.path.insert(0, str(comum.RAIZ))
    for pasta in (comum.EXECUCAO, comum.LOGS, comum.DADOS / "storage", comum.DADOS / "auditoria", comum.DADOS / "integracoes"):
        pasta.mkdir(parents=True, exist_ok=True)
    registro = RotatingFileHandler(comum.LOGS / "aplicacao.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8")
    registro.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[registro])

    import uvicorn
    servidor = uvicorn.Server(uvicorn.Config("app.main:app", host="127.0.0.1", port=porta_backend, log_config=None, access_log=False))
    fio_backend = threading.Thread(target=servidor.run, name="backend", daemon=True)
    fio_backend.start()
    limite = time.time() + 90
    pronto = False
    while time.time() < limite and fio_backend.is_alive():
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{porta_backend}/api/saude", timeout=3) as r:
                if r.status == 200:
                    pronto = True
                    break
        except OSError:
            time.sleep(0.5)
    if not pronto:
        servidor.should_exit = True
        return falhar("o backend não respondeu. Veja logs\\aplicacao.log.")

    import portal_local
    parar = threading.Event()
    token = secrets.token_urlsafe(32)
    portal = portal_local.criar(porta, porta_backend, comum.ARQ_SEGREDO.read_text(encoding="utf-8").strip(), token, parar.set)
    threading.Thread(target=portal.serve_forever, name="portal", daemon=True).start()
    comum.ARQ_CONTROLE.write_text(json.dumps({"porta": porta, "porta_backend": porta_backend, "pid": os.getpid(), "token": token,
                                              "iniciado_em": time.strftime("%Y-%m-%dT%H:%M:%S")}, indent=1), encoding="utf-8")
    endereco = f"http://127.0.0.1:{porta}{comum.PREFIXO}/"
    print("")
    print("QA Local de Engenharia de Dados - execução local")
    print("  Endereço:  " + endereco)
    print("  Para encerrar: PARAR.bat (ou Ctrl+C nesta janela).")
    print("")
    if not a.sem_navegador:
        try:
            webbrowser.open(endereco)
        except Exception:  # noqa: BLE001
            pass
    try:
        while not parar.wait(1.0):
            if not fio_backend.is_alive():
                print("O backend encerrou inesperadamente. Veja logs\\aplicacao.log.")
                break
    except KeyboardInterrupt:
        pass
    print("Encerrando...")
    portal.shutdown()
    servidor.should_exit = True
    fio_backend.join(timeout=20)
    try:
        comum.ARQ_CONTROLE.unlink()
    except OSError:
        pass
    print("Aplicação encerrada.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
