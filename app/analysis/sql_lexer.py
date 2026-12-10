"""Léxico SQL/PL-SQL Oracle (sem dependências externas).

Produz uma versão "limpa" do texto, em que comentários e literais de string são
substituídos por espaços (preservando quebras de linha e posições). Assim todas as
análises por expressão regular trabalham sobre código real, e as posições continuam
válidas para recuperar evidências no texto original.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_Q_PARES = {"[": "]", "{": "}", "(": ")", "<": ">"}


@dataclass
class ProblemaLexico:
    codigo: str
    mensagem: str
    linha: int


@dataclass
class TextoLimpo:
    original: str
    limpo: str
    literais: list[tuple[int, int]] = field(default_factory=list)  # (ini, fim) de strings
    problemas: list[ProblemaLexico] = field(default_factory=list)

    def linha_de(self, pos: int) -> int:
        return self.original.count("\n", 0, pos) + 1


def _blank(s: str) -> str:
    return "".join("\n" if c == "\n" else " " for c in s)


def limpar(texto: str) -> TextoLimpo:
    out: list[str] = []
    literais: list[tuple[int, int]] = []
    problemas: list[ProblemaLexico] = []
    i, n = 0, len(texto)
    linha = lambda p: texto.count("\n", 0, p) + 1  # noqa: E731
    while i < n:
        c = texto[i]
        nx = texto[i + 1] if i + 1 < n else ""
        if c == "-" and nx == "-":
            fim = texto.find("\n", i)
            fim = n if fim == -1 else fim
            out.append(_blank(texto[i:fim]))
            i = fim
        elif c == "/" and nx == "*":
            fim = texto.find("*/", i + 2)
            if fim == -1:
                problemas.append(ProblemaLexico("LEX-COMENTARIO", "Comentário de bloco /* sem fechamento */", linha(i)))
                out.append(_blank(texto[i:]))
                i = n
            else:
                out.append(_blank(texto[i:fim + 2]))
                i = fim + 2
        elif c in "qQ" and nx == "'" and i + 2 < n and (i == 0 or not (texto[i - 1].isalnum() or texto[i - 1] == "_")):
            delim = texto[i + 2]
            fecha = _Q_PARES.get(delim, delim) + "'"
            fim = texto.find(fecha, i + 3)
            if fim == -1:
                problemas.append(ProblemaLexico("LEX-STRING", "Literal q'...' sem fechamento", linha(i)))
                out.append(_blank(texto[i:]))
                i = n
            else:
                literais.append((i, fim + 2))
                out.append("'" + _blank(texto[i + 1:fim + 1]) + "'")
                i = fim + 2
        elif c == "'":
            j = i + 1
            while True:
                j = texto.find("'", j)
                if j == -1:
                    break
                if j + 1 < n and texto[j + 1] == "'":
                    j += 2
                    continue
                break
            if j == -1:
                problemas.append(ProblemaLexico("LEX-STRING", "Literal de string sem aspa de fechamento", linha(i)))
                out.append(_blank(texto[i:]))
                i = n
            else:
                literais.append((i, j + 1))
                out.append("'" + _blank(texto[i + 1:j]) + "'")
                i = j + 1
        elif c == '"':
            fim = texto.find('"', i + 1)
            if fim == -1 or "\n" in texto[i:fim]:
                problemas.append(ProblemaLexico("LEX-IDENT", "Identificador entre aspas duplas sem fechamento", linha(i)))
                fim = n - 1 if fim == -1 else fim
            out.append(texto[i:fim + 1])
            i = fim + 1
        else:
            out.append(c)
            i += 1
    return TextoLimpo(texto, "".join(out), literais, problemas)


# ------------------------------------------------------------------ Comandos
_PLSQL_INICIO = re.compile(
    r"^\s*(CREATE\s+(OR\s+REPLACE\s+)?(EDITIONABLE\s+|NONEDITIONABLE\s+)?"
    r"(PROCEDURE|FUNCTION|PACKAGE|TRIGGER|TYPE)\b|DECLARE\b|BEGIN\b)",
    re.IGNORECASE,
)
_BARRA = re.compile(r"^[ \t]*/[ \t]*$", re.MULTILINE)


@dataclass
class Comando:
    original: str
    limpo: str
    inicio: int  # posição no texto completo
    linha: int
    plsql: bool


def dividir_comandos(tl: TextoLimpo) -> list[Comando]:
    """Divide um script em comandos: `;` para SQL e `/` em linha isolada para PL/SQL."""
    limpo, original = tl.limpo, tl.original
    comandos: list[Comando] = []
    pos, n = 0, len(limpo)
    while pos < n:
        m = re.compile(r"\S").search(limpo, pos)
        if not m:
            break
        ini = m.start()
        if limpo[ini] == "/" and _BARRA.match(limpo, limpo.rfind("\n", 0, ini) + 1):
            pos = ini + 1
            continue
        resto = limpo[ini:]
        if _PLSQL_INICIO.match(resto):
            b = _BARRA.search(limpo, ini)
            fim = b.start() if b else n
            prox = b.end() if b else n
            plsql = True
        else:
            j = limpo.find(";", ini)
            b = _BARRA.search(limpo, ini)
            if b and (j == -1 or b.start() < j):
                fim, prox = b.start(), b.end()
            elif j == -1:
                fim, prox = n, n
            else:
                fim, prox = j, j + 1
            plsql = False
        texto_o = original[ini:fim].rstrip()
        texto_l = limpo[ini:fim].rstrip()
        if texto_l.strip():
            comandos.append(Comando(texto_o, texto_l, ini, tl.linha_de(ini), plsql))
        pos = prox
    return comandos


def dividir_topo(texto: str, sep: str = ",") -> list[tuple[str, int]]:
    """Divide por separador apenas no nível 0 de parênteses. Retorna (parte, offset)."""
    partes, nivel, ini = [], 0, 0
    for i, c in enumerate(texto):
        if c == "(":
            nivel += 1
        elif c == ")":
            nivel -= 1
        elif c == sep and nivel == 0:
            partes.append((texto[ini:i], ini))
            ini = i + 1
    partes.append((texto[ini:], ini))
    return partes


def fecha_parentese(texto: str, abre: int) -> int:
    """Dado o índice de '(', devolve o índice do ')' correspondente ou -1."""
    nivel = 0
    for i in range(abre, len(texto)):
        if texto[i] == "(":
            nivel += 1
        elif texto[i] == ")":
            nivel -= 1
            if nivel == 0:
                return i
    return -1
