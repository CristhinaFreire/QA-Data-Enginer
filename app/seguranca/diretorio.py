"""Diretório corporativo: associação entre login do Windows, e-mail e grupos. SOMENTE LEITURA.

``ad``       consulta o Active Directory com um script PowerShell fixo (``consulta_ad.ps1``, DirectorySearcher), em processo
             separado e com as credenciais da conta que executa o serviço. O pedido vai por stdin (base64): nenhum dado
             do usuário entra na linha de comando. Não há escrita no diretório.
``simulado`` arquivo JSON com contas FICTÍCIAS, para desenvolvimento e testes.

A referência dos perfis é o e-mail (atributo ``mail``). Login, UPN e e-mail não são presumidos iguais: a associação é
sempre a que o diretório informa, e um e-mail só vale quando corresponde a exatamente uma conta habilitada.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
from pathlib import Path

from . import configuracao

SCRIPT_AD = Path(__file__).with_name("consulta_ad.ps1")
TEMPO_LIMITE_S = 30


class DiretorioErro(Exception):
    """O diretório não respondeu. Quem chama decide (em geral: falha fechada)."""


def _powershell() -> str:
    raiz = os.environ.get("SystemRoot") or r"C:\Windows"
    return str(Path(raiz) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")


def _consultar_ad(pedido: dict) -> dict:
    entrada = base64.b64encode(json.dumps(pedido, ensure_ascii=False).encode("utf-8"))
    try:
        p = subprocess.run([_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT_AD)],
                           input=entrada, capture_output=True, timeout=TEMPO_LIMITE_S, check=False,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as e:
        raise DiretorioErro(f"consulta ao Active Directory não executou ({type(e).__name__})") from e
    saida = p.stdout.decode("ascii", "replace").strip()
    if not saida.startswith("OK:"):
        motivo = ""
        if saida.startswith("ERRO:"):
            try:
                motivo = base64.b64decode(saida[5:]).decode("utf-8", "replace")[:80]
            except ValueError:
                motivo = ""
        raise DiretorioErro(f"consulta ao Active Directory falhou ({motivo or 'sem resposta'})")
    try:
        return json.loads(base64.b64decode(saida[3:]).decode("utf-8"))
    except ValueError as e:
        raise DiretorioErro("resposta do Active Directory ilegível") from e


def _consultar_simulado(pedido: dict) -> dict:
    try:
        dados = json.loads(configuracao.diretorio_arquivo().read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise DiretorioErro(f"diretório simulado indisponível ({type(e).__name__})") from e
    contas = dados.get("contas") or []
    resp = {"emails": {}, "grupos": {}, "sids": {}, "membro": False, "dominio": "simulado"}
    for e in pedido.get("emails") or []:
        resp["emails"][e] = [{"sam": c["sam"], "upn": c.get("upn", ""), "email": c.get("email", ""), "nome": c.get("nome", ""),
                              "ativo": bool(c.get("ativo", True)), "sid": c.get("sid", "")}
                             for c in contas if (c.get("email") or "").lower() == e.lower()]
    for s in pedido.get("sids") or []:
        resp["sids"][s] = [{"sam": c["sam"], "email": c.get("email", ""), "nome": c.get("nome", ""), "ativo": bool(c.get("ativo", True)),
                            "sid": c.get("sid", ""), "classe": "user"} for c in contas if c.get("sid") == s]
    existentes = {g.lower() for g in dados.get("grupos") or []} | {g.lower() for c in contas for g in c.get("grupos") or []}
    for g in pedido.get("grupos") or []:
        resp["grupos"][g] = [f"CN={g},OU=simulado"] if g.lower() in existentes else []
    def _conta(c: dict, dns_grupos: set[str]) -> dict:
        return {"sam": c["sam"], "upn": c.get("upn", ""), "email": c.get("email", ""), "nome": c.get("nome", ""),
                "ativo": bool(c.get("ativo", True)), "sid": c.get("sid", ""),
                "direto": any(f"cn={g},ou=simulado".lower() in dns_grupos for g in c.get("grupos") or [])}

    ms = pedido.get("membros") or {}
    if ms.get("dns"):
        dns = {d.lower() for d in ms["dns"]}
        resp["membros"] = [x for x in (_conta(c, dns) for c in contas) if x["direto"]]
    pq = pedido.get("pesquisa") or {}
    if (pq.get("texto") or "").strip():
        t = pq["texto"].strip().lower()
        resp["pesquisa"] = [_conta(c, set()) for c in contas
                            if t in (c.get("nome") or "").lower() or (c.get("email") or "").lower().startswith(t) or c["sam"].lower().startswith(t)][:20]
    m = pedido.get("membro") or {}
    if m.get("sam"):
        dns = {d.lower() for d in m.get("dns") or []}
        for c in contas:
            if c["sam"].lower() == m["sam"].lower() and c.get("ativo", True):
                resp["membro"] = any(f"cn={g},ou=simulado".lower() in dns for g in c.get("grupos") or [])
                if resp["membro"]:
                    resp["conta"] = {"sam": c["sam"], "email": c.get("email", ""), "nome": c.get("nome", ""), "sid": c.get("sid", "")}
    return resp


def consultar(emails: list[str] | None = None, grupos: list[str] | None = None, membro: dict | None = None,
              sids: list[str] | None = None, membros: dict | None = None, pesquisa: dict | None = None) -> dict:
    """Devolve ``{"emails": {email: [contas]}, "grupos": {nome: [dn]}, "sids": {sid: [contas]}, "membro": bool}``.
    Conta = ``{"sam", "upn", "email", "nome", "ativo", "sid"}``. Levanta ``DiretorioErro`` se o diretório não responder."""
    pedido = {"emails": list(emails or []), "grupos": list(grupos or []), "sids": list(sids or []), "membro": membro or {},
              "membros": membros or {}, "pesquisa": pesquisa or {}}   # MVP 1.2: lista de membros e pesquisa por nome ou e-mail (leitura)
    r = _consultar_simulado(pedido) if configuracao.diretorio_tipo() == "simulado" else _consultar_ad(pedido)
    r.setdefault("emails", {})
    r.setdefault("grupos", {})
    r.setdefault("sids", {})
    for k in ("emails", "grupos", "sids"):  # PowerShell serializa lista de um elemento como objeto: normaliza
        r[k] = {nome: (v if isinstance(v, list) else [v]) for nome, v in (r[k] or {}).items()}
    for k in ("membros", "pesquisa"):
        v = r.get(k)
        r[k] = [x for x in (v if isinstance(v, list) else ([v] if isinstance(v, dict) else [])) if isinstance(x, dict) and x.get("sam")]
    r["membro"] = bool(r.get("membro"))
    r["conta"] = r.get("conta") if r["membro"] and isinstance(r.get("conta"), dict) else None
    return r
