"""Reexecuta a verificação automática das regras APROVADAS cuja verificação não está vigente.

Quando a aplicação é atualizada, o código dos validadores muda e as verificações registradas deixam de valer (a regra sai
do QA até ser verificada de novo). Esta ferramenta faz isso de uma vez, depois da implantação, sem exigir nada dos
aprovadores: para cada regra com aprovação vigente e sem verificação vigente, executa a verificação e grava o resultado
no histórico da regra (evento novo; nada é alterado nem apagado).

Uso (na raiz do projeto, com o servidor PARADO):
    python tools/reverificar_regras.py            # só lista o que seria verificado
    python tools/reverificar_regras.py --aplicar  # executa e grava
Opcional: --banco caminho\\para\\qa_local_qa.db
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.governanca import cadastro, elegibilidade  # noqa: E402
from app.models import Regra  # noqa: E402

QUEM = "aplicação (reverificação automática)"


def pendentes(db: Session) -> list[Regra]:
    out = []
    for r in db.scalars(select(Regra).order_by(Regra.codigo)):
        eventos = cadastro._eventos(db, r)
        h = cadastro.hash_atual(r)
        aprovada = any((e["snapshot"] or {}).get("hash_conteudo") == h for e in elegibilidade.aprovacoes_vigentes(eventos))
        if aprovada and not elegibilidade.validacao_do_conteudo(eventos, h, elegibilidade.assinatura_do_validador(r.verificacao))["vigente"]:
            out.append(r)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--banco", help="arquivo SQLite (padrão: configuração)")
    a = ap.parse_args(argv)
    url = f"sqlite:///{Path(a.banco).resolve().as_posix()}" if a.banco else get_settings().database_url
    eng = create_engine(url)
    try:
        with Session(eng) as db:
            alvo = pendentes(db)
            print(f"Banco: {url}")
            print(f"Regras aprovadas sem verificação vigente: {len(alvo)}")
            for r in alvo:
                if not a.aplicar:
                    print(f"  {r.codigo} v{r.versao}: seria verificada")
                    continue
                res = cadastro.registrar_validacao_tecnica(db, r, QUEM, None, automatica=True)
                print(f"  {r.codigo} v{r.versao}: {res['titulo']}" + (f" — {res['motivo']}" if res["motivo"] else ""))
            if a.aplicar:
                db.commit()
            else:
                print("Nada foi gravado. Para executar, repita com --aplicar.")
    finally:
        eng.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
