"""Preparação local, chamada pelo INSTALAR.bat depois de instalar as dependências.

  * confere a versão do Python e as bibliotecas;
  * gera o segredo local de comunicação (único desta instalação; não faz parte do pacote);
  * define a senha local (guardada só como resumo PBKDF2);
  * confere o banco de dados (integridade e esquema). Se o banco não existir, cria um novo com dados sintéticos.
Uso:  python -B portatil\\preparar.py [--redefinir-senha]
"""
from __future__ import annotations

import getpass
import os
import secrets
import sqlite3
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import comum  # noqa: E402

MIN_SENHA = 8


def ler_senha() -> str:
    if sys.stdin is None or not sys.stdin.isatty():           # instalação automatizada: uma linha na entrada padrão
        senha = (sys.stdin.readline() if sys.stdin else "").rstrip("\r\n").lstrip("﻿")   # alguns consoles põem uma marca no início
        if len(senha) < MIN_SENHA:
            raise SystemExit(f"ERRO: a senha local precisa de pelo menos {MIN_SENHA} caracteres.")
        return senha
    print("")
    print("Defina a SENHA LOCAL desta instalação. Ela será pedida na entrada, junto com a conta fictícia escolhida.")
    while True:
        s1 = getpass.getpass(f"  Senha local (mínimo de {MIN_SENHA} caracteres; não aparece ao digitar): ")
        if len(s1) < MIN_SENHA:
            print("  Senha curta demais.")
            continue
        if s1 != getpass.getpass("  Repita a senha: "):
            print("  As senhas não conferem.")
            continue
        return s1


def main() -> int:
    if sys.version_info[:2] != (3, 13) or sys.maxsize < 2**32:
        print(f"ERRO: é necessário o Python 3.13 de 64 bits (encontrado: {sys.version.split()[0]}).")
        return 1
    faltam = []
    for modulo in ("fastapi", "uvicorn", "sqlalchemy", "pydantic", "multipart", "yaml", "pypdf", "docx", "openpyxl", "reportlab", "PIL", "httpx", "truststore"):
        try:
            __import__(modulo)
        except Exception as e:  # noqa: BLE001
            faltam.append(f"{modulo} ({type(e).__name__})")
    if faltam:
        print("ERRO: bibliotecas ausentes ou com defeito: " + ", ".join(faltam))
        return 1
    print("Python e bibliotecas: ok.")

    comum.CONFIG.mkdir(parents=True, exist_ok=True)
    if not comum.ARQ_SEGREDO.is_file():
        comum.ARQ_SEGREDO.write_text(secrets.token_hex(32), encoding="utf-8")
        print("Segredo local de comunicação: gerado.")
    else:
        print("Segredo local de comunicação: já existia; mantido.")

    if not comum.BANCO.is_file():
        print("Banco de dados ausente: criando um novo, com dados sintéticos...")
        r = subprocess.run([sys.executable, "-B", os.path.join(os.path.dirname(os.path.abspath(__file__)), "semear_dados_sinteticos.py")], cwd=comum.RAIZ)
        if r.returncode != 0:
            return 1
    con = sqlite3.connect(comum.BANCO.as_uri() + "?mode=ro", uri=True)
    try:
        integridade = con.execute("PRAGMA integrity_check").fetchone()[0]
        versao = con.execute("PRAGMA user_version").fetchone()[0]
    finally:
        con.close()
    if integridade != "ok" or versao != comum.ESQUEMA_ESPERADO:
        print(f"ERRO: banco de dados inválido (integridade: {integridade}; esquema: {versao}; esperado: {comum.ESQUEMA_ESPERADO}).")
        return 1
    print(f"Banco de dados: íntegro, esquema {versao}.")

    if "--redefinir-senha" in sys.argv or not comum.ARQ_SENHA.is_file():
        comum.gravar_senha(ler_senha())
        print("Senha local: definida.")
    else:
        print("Senha local: já definida; mantida. Para trocar: .venv\\Scripts\\python.exe -B portatil\\preparar.py --redefinir-senha")
    print("")
    print("Instalação concluída. Use INICIAR.bat.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
