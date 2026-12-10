"""Armazenamento de arquivos originais.

Interface mínima para permitir troca futura (ex.: volume de rede, blob storage)
sem alterar agentes ou rotas. Os originais nunca são modificados.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .config import get_settings

_INSEGURO = re.compile(r"[^A-Za-z0-9._\-]+")


def nome_seguro(nome: str) -> str:
    base = Path(nome.replace("\\", "/")).name or "arquivo"
    limpo = _INSEGURO.sub("_", base).strip("._") or "arquivo"
    return limpo[:180]


class LocalStorage:
    def __init__(self, raiz: Path | None = None):
        self.raiz = Path(raiz or get_settings().storage_dir)
        self.raiz.mkdir(parents=True, exist_ok=True)

    def salvar(self, projeto_id: int, artefato_uid: str, nome: str, conteudo: bytes) -> tuple[str, str]:
        """Grava o original e devolve (caminho_relativo, sha256)."""
        sha = hashlib.sha256(conteudo).hexdigest()
        rel = Path(f"projeto_{projeto_id}") / artefato_uid / nome_seguro(nome)
        destino = (self.raiz / rel).resolve()
        if self.raiz.resolve() not in destino.parents:
            raise ValueError("Caminho de armazenamento inválido")
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(conteudo)
        return rel.as_posix(), sha

    def salvar_derivado(self, caminho_relativo: str, conteudo: bytes) -> str:
        """Grava um arquivo gerado pela plataforma (ex.: documentação .docx de uma análise)."""
        destino = self.caminho_absoluto(caminho_relativo)
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(conteudo)
        return caminho_relativo

    def ler(self, caminho_relativo: str) -> bytes:
        return self.caminho_absoluto(caminho_relativo).read_bytes()

    def caminho_absoluto(self, caminho_relativo: str) -> Path:
        p = (self.raiz / caminho_relativo).resolve()
        if self.raiz.resolve() not in p.parents:
            raise ValueError("Caminho fora do armazenamento")
        return p

    def remover(self, caminho_relativo: str) -> None:
        p = self.caminho_absoluto(caminho_relativo)
        if p.exists():
            p.unlink()
        try:
            p.parent.rmdir()
        except OSError:
            pass


_storage: LocalStorage | None = None


def get_storage() -> LocalStorage:
    global _storage
    if _storage is None:
        _storage = LocalStorage()
    return _storage


def reset_storage(raiz: Path | None = None) -> None:
    global _storage
    _storage = LocalStorage(raiz) if raiz else None
