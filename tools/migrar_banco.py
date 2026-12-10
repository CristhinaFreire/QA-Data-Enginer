"""Migração EXPLÍCITA do banco da plataforma (a partir da 0.6.0).

Uso (na raiz do projeto, com o servidor PARADO):
    python tools/migrar_banco.py               # verifica: versão atual, migrações pendentes, consistência
    python tools/migrar_banco.py --aplicar     # backup automático + aplica pendentes + verificações
    python tools/migrar_banco.py --reverter    # recusa se houver importação confirmada; senão backup + reverte
Opcional: --banco caminho\\para\\qa_local_qa.db  (padrão: o da configuração/.env desta pasta)
Recusa qualquer banco dentro da pasta da baseline qa-cargas_v0.5.0.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from app import migracoes
from app.config import get_settings


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--aplicar", action="store_true")
    g.add_argument("--reverter", action="store_true")
    ap.add_argument("--banco", help="arquivo SQLite (padrão: configuração)")
    a = ap.parse_args(argv)
    url = f"sqlite:///{Path(a.banco).resolve().as_posix()}" if a.banco else get_settings().database_url
    try:
        if a.aplicar:
            r = migracoes.aplicar(url)
        elif a.reverter:
            r = migracoes.reverter(url, raiz_storage=get_settings().storage_dir)
        else:
            r = migracoes.verificar(url)
    except migracoes.MigracaoErro as e:
        print(f"ERRO: {e}")
        return 2
    print(f"Banco: {r.banco}")
    print(f"Ação: {r.acao} | versão do esquema: {r.versao_antes} -> {r.versao_depois}")
    if r.backup:
        print(f"Backup: {r.backup}")
    for x in r.aplicadas:
        print(f"Aplicada: {x}")
    for x in r.pendentes:
        print(f"Pendente: {x}")
    for x in r.problemas:
        print(f"PROBLEMA: {x}")
    return 0 if r.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
