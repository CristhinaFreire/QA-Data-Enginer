from pathlib import Path
from ..config import BASE_DIR
def diretorio() -> Path:
    p = BASE_DIR / "data" / "auditoria"; p.mkdir(parents=True, exist_ok=True); return p
