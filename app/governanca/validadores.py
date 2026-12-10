"""Registro dos validadores que EXISTEM no código e vínculo de cada regra com o seu validador.

Só lê: ``TIPOS_VERIFICACAO`` (motor), ``CRITERIOS`` (nomenclatura) e ``VERIFICACOES`` (diagnósticos). Não altera
nem executa nenhum deles, e não muda o que os agentes fazem.

Situação do validador PARA UMA REGRA (eixo independente do status institucional):

  inexistente   a regra aponta para um tipo, critério ou diagnóstico que o código não tem;
  parcial       existe, mas cobre só parte do que o texto da regra pede (apontamento com origem registrada);
  implementado  existe e não há apontamento de cobertura parcial;
  calibrado     implementado + evidência objetiva de calibração para ESTA versão do código do validador.

``calibrado`` nunca é atribuído por omissão: exige um registro de calibração completo e coerente. Hoje não
existe nenhum, portanto nenhuma regra sai como calibrada.
"""
from __future__ import annotations

import hashlib
import inspect
import re
from dataclasses import asdict, dataclass
from pathlib import Path

import yaml

SITUACOES = ("inexistente", "parcial", "implementado", "calibrado")
ARQUIVO_AUDITORIA = Path(__file__).parent / "dados" / "auditoria_20261123.yaml"
CAMPOS_CALIBRACAO = ("validador", "hash_codigo", "conjunto_referencia", "avaliados", "falsos_positivos",
                     "falsos_negativos", "evidencia_hash", "conclusao", "responsavel", "data")


@dataclass(frozen=True)
class Validador:
    chave: str
    origem: str            # motor | criterio | diagnostico
    descricao: str
    modulo: str
    funcao: str
    hash_codigo: str       # SHA-256 do código-fonte da função (finais de linha normalizados)
    entrada_necessaria: str

    def dict(self) -> dict:
        return asdict(self)


def _hash_fonte(fn) -> str:
    fonte = inspect.getsource(fn).replace("\r\n", "\n")
    return hashlib.sha256(fonte.encode("utf-8")).hexdigest()


def codigos_do_diagnostico(codigo: str) -> list[str]:
    """Expande o código declarado de uma verificação: 'DIAG-SQL-002/003', 'DIAG-MOD-002..006', 'DIAG-ODI'."""
    m = re.match(r"^(.*-)(\d+)\.\.(\d+)$", codigo)
    if m:
        larg = len(m.group(2))
        return [f"{m.group(1)}{n:0{larg}d}" for n in range(int(m.group(2)), int(m.group(3)) + 1)]
    m = re.match(r"^(.*-)(\d+(?:/\d+)+)$", codigo)
    if m:
        return [m.group(1) + n for n in m.group(2).split("/")]
    return [codigo]


def registro() -> dict[str, Validador]:
    """Todos os validadores do código, por chave estável."""
    from ..analysis import diagnosticos
    from ..rules import engine, nomenclatura

    out: dict[str, Validador] = {}
    h_motor = _hash_fonte(engine.avaliar)
    for tipo, spec in engine.TIPOS_VERIFICACAO.items():
        if tipo == "nomenclatura_padrao":
            continue  # um validador por critério (abaixo)
        out[f"motor:{tipo}"] = Validador(
            chave=f"motor:{tipo}", origem="motor", descricao=spec["descricao"], modulo="app/rules/engine.py",
            funcao="avaliar", hash_codigo=h_motor, entrada_necessaria=engine.requisito({"tipo": tipo, "alvo": []}))
    req_nom = engine.requisito({"tipo": "nomenclatura_padrao"})
    for crit, fn in nomenclatura.CRITERIOS.items():
        doc = (inspect.getdoc(fn) or "").strip().splitlines()
        out[f"motor:nomenclatura_padrao:{crit}"] = Validador(
            chave=f"motor:nomenclatura_padrao:{crit}", origem="criterio",
            descricao=doc[0] if doc else f"Critério de nomenclatura '{crit}'", modulo="app/rules/nomenclatura.py",
            funcao=fn.__name__, hash_codigo=_hash_fonte(fn), entrada_necessaria=req_nom)
    for v in diagnosticos.VERIFICACOES:
        out[f"diag:{v.codigo}"] = Validador(
            chave=f"diag:{v.codigo}", origem="diagnostico", descricao=v.titulo, modulo="app/analysis/diagnosticos.py",
            funcao=v.fn.__name__, hash_codigo=_hash_fonte(v.fn), entrada_necessaria=v.requer)
    return out


def diagnostico_de(codigo: str, reg: dict[str, Validador]) -> str | None:
    """Chave do diagnóstico que emite o código informado (ex.: DIAG-PLSQL-001 → diag:DIAG-PLSQL-001/002)."""
    cod = (codigo or "").upper()
    for chave in reg:
        if not chave.startswith("diag:"):
            continue
        declarado = chave[5:]
        if cod in codigos_do_diagnostico(declarado) or cod.startswith(declarado + "-"):
            return chave
    return None


def validadores_da_regra(verificacao: dict | None, reg: dict[str, Validador]) -> tuple[list[str], str]:
    """Chaves dos validadores que a regra usa e, se algum faltar, o motivo."""
    v = verificacao or {}
    tipo = v.get("tipo")
    if not tipo:
        return [], "regra sem tipo de verificação"
    if tipo == "nomenclatura_padrao":
        chave = f"motor:nomenclatura_padrao:{v.get('criterio')}"
        return ([chave], "") if chave in reg else ([], f"critério de nomenclatura inexistente: {v.get('criterio')}")
    chave = f"motor:{tipo}"
    if chave not in reg:
        return [], f"tipo de verificação inexistente no motor: {tipo}"
    if tipo == "builtin":
        diag = diagnostico_de(str(v.get("verificacao", "")), reg)
        if diag is None:
            return [chave], f"diagnóstico inexistente: {v.get('verificacao')}"
        return [chave, diag], ""
    return [chave], ""


def apontamentos_auditoria() -> dict:
    """Apontamentos opcionais de calibração; a instalação local não depende de arquivo externo."""
    if not ARQUIVO_AUDITORIA.is_file():
        return {"correspondencias": {}, "apontamentos": {}, "validadores": {}}
    return yaml.safe_load(ARQUIVO_AUDITORIA.read_text(encoding="utf-8")) or {}


def calibracao_valida(cal: dict, validador: Validador) -> bool:
    """Evidência objetiva: todos os campos, mesmo código do validador, conclusão 'apto' e erros medidos."""
    if not isinstance(cal, dict) or any(cal.get(k) in (None, "") for k in CAMPOS_CALIBRACAO):
        return False
    try:
        medidos = int(cal["avaliados"]) > 0 and int(cal["falsos_positivos"]) >= 0 and int(cal["falsos_negativos"]) >= 0
    except (TypeError, ValueError):
        return False
    return (medidos and cal["validador"] == validador.chave and cal["hash_codigo"] == validador.hash_codigo
            and cal["conclusao"] == "apto" and re.fullmatch(r"[0-9a-f]{64}", str(cal["evidencia_hash"])) is not None)


def situacao_da_regra(codigo: str, verificacao: dict | None, reg: dict[str, Validador],
                      cobertura_parcial: dict | None = None, calibracoes: list[dict] | None = None) -> dict:
    """Situação do validador para a regra, com a cobertura e a limitação conhecida."""
    chaves, falta = validadores_da_regra(verificacao, reg)
    if falta:
        return {"validadores": chaves, "situacao": "inexistente", "cobertura": "nenhuma", "limitacao": falta,
                "origem_apontamento": "código"}
    parcial = (cobertura_parcial or {}).get(codigo)
    if parcial:
        return {"validadores": chaves, "situacao": "parcial", "cobertura": "parcial",
                "limitacao": parcial.get("limitacao", ""), "origem_apontamento": "auditoria de 23/11/2026 (não conferido por pessoa)"}
    cals = calibracoes or []
    calibrado = all(any(calibracao_valida(c, reg[k]) for c in cals) for k in chaves)
    return {"validadores": chaves, "situacao": "calibrado" if calibrado else "implementado", "cobertura": "total",
            "limitacao": "", "origem_apontamento": "calibração registrada" if calibrado else "código"}
