"""Prévia da carga inicial de governança (E1) — SOMENTE LEITURA.

Abre o banco em modo somente leitura (mode=ro), monta o plano e grava dois arquivos na pasta de saída:
    previa_governanca.json   plano completo, com hash
    previa_governanca.md     resumo legível
Não cria tabela, não grava no banco, não aprova nem publica nada. Pode ser repetida à vontade: sobre o mesmo
banco, o hash do plano é sempre o mesmo.

Uso (na raiz da cópia de desenvolvimento):
    python tools/governanca_previa.py --banco data/qa_local_qa.db --saida relatorios_e1
    python tools/governanca_previa.py --banco data/qa_local_qa.db --saida relatorios_e1 --conferir relatorios_e1/previa_governanca.json
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from app.governanca import previa  # noqa: E402


def resumo_md(p: dict, banco: Path) -> str:
    r, v = p["resumo"], p["verificacoes"]
    linhas = ["# Prévia da carga inicial de governança (E1)", "",
              f"**Modo:** {p['modo']} · **Banco lido (somente leitura):** `{banco}` · **Hash do plano:** `{p['hash_plano']}`", "",
              "## Resumo", "", "| Item | Valor |", "|---|---|"]
    for k, val in r.items():
        linhas.append(f"| {k.replace('_', ' ')} | {json.dumps(val, ensure_ascii=False) if isinstance(val, dict) else val} |")
    linhas += ["", "## Verificações", "", "| Verificação | Resultado |", "|---|---|"]
    linhas += [f"| {k.replace('_', ' ')} | {'OK' if ok else 'FALHOU'} |" for k, ok in v.items()]
    linhas += ["", "## Regras: situação institucional e do validador", "",
               "| Regra | Status institucional | Status legado | Habilitada | Validador | Situação do validador |", "|---|---|---|---|---|---|"]
    val = {x["regra_id"]: x for x in p["plano"]["regras_validadores"]}
    for g in p["plano"]["regras_governanca"]:
        x = val[g["regra_id"]]
        linhas.append(f"| {g['codigo']} | {g['status_institucional']} | {g['status_legado']} | "
                      f"{'sim' if g['habilitada_diagnostico'] else 'não'} | {', '.join(x['validadores']) or '—'} | {x['situacao']} |")
    return "\n".join(linhas) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--banco", required=True)
    ap.add_argument("--saida", required=True)
    ap.add_argument("--conferir", help="prévia anterior (JSON): confere que o hash do plano não mudou")
    a = ap.parse_args(argv)
    banco = Path(a.banco).resolve()
    if not banco.is_file():
        print(f"ERRO: banco não encontrado: {banco}")
        return 2
    conn = sqlite3.connect(f"file:{banco.as_posix()}?mode=ro", uri=True)
    try:
        p = previa.montar(conn)
    finally:
        conn.close()
    saida = Path(a.saida)
    saida.mkdir(parents=True, exist_ok=True)
    anterior = json.loads(Path(a.conferir).read_text(encoding="utf-8"))["hash_plano"] if a.conferir else None
    (saida / "previa_governanca.json").write_text(json.dumps(p, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    (saida / "previa_governanca.md").write_text(resumo_md(p, banco), encoding="utf-8")
    falhas = [k for k, ok in p["verificacoes"].items() if not ok]
    print(f"Regras: {p['resumo']['regras']} | eventos com hash: {p['resumo']['eventos_com_hash']} | hash do plano: {p['hash_plano']}")
    print("Situação dos validadores: " + json.dumps(p["resumo"]["regras_por_situacao_do_validador"], ensure_ascii=False))
    print("Verificações: " + ("todas OK" if not falhas else "FALHARAM: " + ", ".join(falhas)))
    if anterior is not None:
        print("Idempotência (hash igual ao da prévia anterior): " + ("SIM" if anterior == p["hash_plano"] else "NÃO"))
        if anterior != p["hash_plano"]:
            return 1
    return 1 if falhas else 0


if __name__ == "__main__":
    raise SystemExit(main())
