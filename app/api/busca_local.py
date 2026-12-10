"""Busca local somente-leitura em diretórios escolhidos pela usuária."""
from __future__ import annotations

from pathlib import Path
from fastapi import APIRouter, HTTPException, Query

router = APIRouter(tags=["Busca local"])
_RAIZES: list[Path] = []
_EXTENSOES = {".md", ".txt", ".sql", ".py", ".json", ".yaml", ".yml", ".xml", ".csv", ".html"}

def _raiz_segura(p: str) -> Path:
    path = Path(p).expanduser().resolve()
    if not path.exists() or not path.is_dir():
        raise HTTPException(422, f"Diretório inexistente: {p}")
    return path

@router.get("/busca-local/raizes")
def listar_raizes():
    return {"raizes": [str(p) for p in _RAIZES]}

@router.post("/busca-local/raizes")
def adicionar_raiz(path: str = Query(min_length=1, max_length=1000)):
    raiz = _raiz_segura(path)
    if raiz not in _RAIZES:
        _RAIZES.append(raiz)
    return {"raizes": [str(p) for p in _RAIZES]}

@router.delete("/busca-local/raizes")
def remover_raiz(path: str = Query(min_length=1, max_length=1000)):
    raiz = Path(path).expanduser().resolve()
    if raiz in _RAIZES:
        _RAIZES.remove(raiz)
    return {"raizes": [str(p) for p in _RAIZES]}

@router.get("/busca-local")
def buscar(q: str = Query(min_length=2, max_length=200), limite: int = Query(50, ge=1, le=200)):
    termo = q.casefold()
    resultados = []
    for raiz in tuple(_RAIZES):
        try:
            itens = raiz.rglob("*")
        except OSError:
            continue
        for item in itens:
            if len(resultados) >= limite:
                break
            if not item.is_file() or item.suffix.casefold() not in _EXTENSOES:
                continue
            try:
                texto = item.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if termo in texto.casefold() or termo in item.name.casefold():
                linhas = [i + 1 for i, linha in enumerate(texto.splitlines()) if termo in linha.casefold()][:5]
                resultados.append({"arquivo": str(item), "nome": item.name, "linhas": linhas})
    return {"consulta": q, "resultados": resultados, "somente_leitura": True}
