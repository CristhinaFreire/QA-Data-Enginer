"""Auditoria das integrações (arquivo JSONL, uma linha por evento, somente acréscimo).

Sem mudança de banco nesta etapa: os eventos ficam em ``AUDITORIA_DIR`` (padrão ``data/auditoria``), um arquivo
por mês. Cada evento registra módulo, operação, modo, usuário, alvo, resultado, duração e detalhes HIGIENIZADOS
(nunca segredos, tokens, conteúdo de documentos ou resultados de dados de negócio). A proposta de migração 0070
(``docs/integracoes/``) leva estes eventos para uma tabela consultável, se aprovada.
"""
from __future__ import annotations

import json
import os
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from ..config import BASE_DIR
from .contratos import higienizar

_trava = threading.Lock()


def diretorio() -> Path:
    return Path(os.getenv("AUDITORIA_DIR", str(BASE_DIR / "data" / "auditoria")))


def _arquivo(quando: datetime) -> Path:
    return diretorio() / f"integracoes-{quando:%Y%m}.jsonl"


def registrar(modulo: str, operacao: str, *, resultado: str = "ok", modo: str = "", usuario: str = "", alvo: str = "",
              duracao_ms: int | None = None, detalhes: dict | None = None) -> dict:
    agora = datetime.now(timezone.utc)
    ev = {"em": agora.isoformat(timespec="seconds"), "modulo": modulo, "operacao": operacao, "modo": modo,
          "usuario": usuario, "alvo": str(alvo)[:300], "resultado": resultado, "duracao_ms": duracao_ms,
          "detalhes": higienizar(detalhes or {})}
    try:
        caminho = _arquivo(agora)
        caminho.parent.mkdir(parents=True, exist_ok=True)
        linha = json.dumps(ev, ensure_ascii=False, default=str)
        with _trava, open(caminho, "a", encoding="utf-8") as f:
            f.write(linha + "\n")
    except OSError:
        pass  # auditoria nunca derruba a operação; a falha aparece na central (sem eventos recentes)
    return ev


@contextmanager
def operacao(modulo: str, nome: str, *, modo: str = "", usuario: str = "", alvo: str = ""):
    """Mede e registra uma operação. ``det`` (dict) pode ser preenchido pelo chamador."""
    det: dict = {}
    t0 = time.perf_counter()
    try:
        yield det
    except Exception as e:
        det.setdefault("erro", f"{type(e).__name__}: {e}"[:500])
        det.setdefault("codigo", getattr(e, "codigo", "erro"))
        registrar(modulo, nome, resultado="erro", modo=modo, usuario=usuario, alvo=alvo,
                  duracao_ms=int((time.perf_counter() - t0) * 1000), detalhes=det)
        raise
    registrar(modulo, nome, resultado=det.pop("_resultado", "ok"), modo=modo, usuario=usuario, alvo=alvo,
              duracao_ms=int((time.perf_counter() - t0) * 1000), detalhes=det)


def listar(limite: int = 50, modulo: str | None = None, operacao_nome: str | None = None) -> list[dict]:
    """Eventos mais recentes primeiro (lê os dois arquivos mensais mais recentes)."""
    pasta = diretorio()
    if not pasta.is_dir():
        return []
    eventos: list[dict] = []
    for arq in sorted(pasta.glob("integracoes-*.jsonl"), reverse=True)[:2]:
        try:
            linhas = arq.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for linha in reversed(linhas):
            try:
                ev = json.loads(linha)
            except ValueError:
                continue
            if (modulo and ev.get("modulo") != modulo) or (operacao_nome and ev.get("operacao") != operacao_nome):
                continue
            eventos.append(ev)
            if len(eventos) >= limite:
                return eventos
    return eventos


def ultima(modulo: str, operacao_nome: str) -> dict | None:
    r = listar(1, modulo, operacao_nome)
    return r[0] if r else None
