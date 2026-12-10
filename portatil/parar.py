"""Encerra a versão portátil em execução nesta pasta. Não encerra nenhum outro programa: pede à própria aplicação que pare,
usando o código de controle gravado por ela em execucao\\controle.json."""
from __future__ import annotations

import json
import os
import socket
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import comum  # noqa: E402


def em_uso(porta: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", porta)) == 0


def main() -> int:
    if not comum.ARQ_CONTROLE.is_file():
        print("A aplicação não está em execução nesta pasta (nada a encerrar).")
        return 0
    c = json.loads(comum.ARQ_CONTROLE.read_text(encoding="utf-8"))
    porta = int(c["porta"])
    if not em_uso(porta):
        print("A aplicação já estava encerrada.")
        try:
            comum.ARQ_CONTROLE.unlink()
        except OSError:
            pass
        return 0
    pedido = urllib.request.Request(f"http://127.0.0.1:{porta}/__local/parar", data=b"", method="POST", headers={"X-Local-Token": c["token"]})
    try:
        urllib.request.urlopen(pedido, timeout=10).read()
    except urllib.error.HTTPError as e:
        print(f"A aplicação recusou o pedido (HTTP {e.code}). A porta {porta} pode estar em uso por outra instância: nada foi encerrado.")
        return 1
    except OSError as e:
        print(f"Sem resposta da aplicação ({type(e).__name__}).")
        return 1
    for _ in range(40):
        if not em_uso(porta):
            print("Aplicação encerrada.")
            return 0
        time.sleep(0.5)
    print("O encerramento foi pedido, mas a porta ainda está em uso. Feche a janela do INICIAR.bat.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
