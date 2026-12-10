"""Auditoria de acessos e operações: ``AUDITORIA_DIR/acessos-AAAAMM.jsonl`` (uma linha por evento, só acréscimo).

Mesmo diretório e mesmo formato de arquivo da auditoria de integrações que a aplicação já mantém. Cada linha tem data e
hora, identidade autenticada, perfil, IP, operação, alvo e resultado. Nunca corpo de requisição, conteúdo de arquivo,
cabeçalhos, segredo do proxy ou token. A auditoria nunca derruba a operação.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

from ..integracoes.auditoria import diretorio

_trava = threading.Lock()
CAMPOS_DETALHE = ("motivo", "perfil_exigido", "mudancas", "origem", "autor", "arquivo_modificado_em", "valido",
                  # downloads e exportações (seguranca/downloads.py): o QUE foi pedido, nunca o conteúdo
                  "projeto_id", "projeto", "avulsa", "artefato_id", "analise_id", "avaliacao_id", "parecer_id", "documento",
                  "versao", "origem_do_arquivo", "bytes",
                  # Gestão de Acessos (MVP 1.2): quem foi afetado e o que mudou; nunca o corpo da requisição
                  "usuario_afetado", "antes", "depois", "justificativa", "confirmacao_fontes")
RESULTADOS = ("ok", "recusado", "falhou", "solicitado", "disponibilizado")
OP_DOWNLOAD = "download."


def _arquivo(quando: datetime) -> Path:
    return diretorio() / f"acessos-{quando:%Y%m}.jsonl"


def registrar(operacao: str, *, login: str = "", email: str = "", nome: str = "", perfil: str = "", ip: str = "",
              metodo: str = "", alvo: str = "", resultado: str = "ok", http: int | None = None, detalhes: dict | None = None,
              obrigatorio: bool = False) -> dict:
    """``obrigatorio``: levanta ``OSError`` quando a linha não pôde ser gravada (usado antes de entregar um arquivo)."""
    agora = datetime.now(timezone.utc)
    det = {k: v for k, v in (detalhes or {}).items() if k in CAMPOS_DETALHE}
    ev = {"em": agora.isoformat(timespec="seconds"), "operacao": operacao, "login": login[:150], "email": email[:150],
          "nome": nome[:150], "perfil": perfil, "ip": ip[:60], "metodo": metodo, "alvo": str(alvo)[:300], "resultado": resultado,
          "http": http, "detalhes": det}
    try:
        caminho = _arquivo(agora)
        caminho.parent.mkdir(parents=True, exist_ok=True)
        linha = json.dumps(ev, ensure_ascii=False, default=str)
        with _trava, open(caminho, "a", encoding="utf-8") as f:
            f.write(linha + "\n")
    except OSError:
        if obrigatorio:
            raise
    return ev


def _ler(meses: int) -> list[dict]:
    pasta = diretorio()
    if not pasta.is_dir():
        return []
    eventos: list[dict] = []
    for arq in sorted(pasta.glob("acessos-*.jsonl"), reverse=True)[:max(1, meses)]:
        try:
            linhas = arq.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for linha in reversed(linhas):
            try:
                eventos.append(json.loads(linha))
            except ValueError:
                continue
    return eventos


def listar(limite: int = 200, usuario: str = "", operacao: str = "", resultado: str = "", de: str = "", ate: str = "",
           meses: int = 3) -> list[dict]:
    """Eventos mais recentes primeiro. ``usuario`` casa com login ou e-mail (parte do texto); ``de``/``ate`` em AAAA-MM-DD."""
    u = usuario.strip().lower()
    out = []
    for ev in _ler(meses):
        dia = (ev.get("em") or "")[:10]
        if (u and u not in (ev.get("login") or "").lower() and u not in (ev.get("email") or "").lower()) \
                or (operacao and not (ev.get("operacao") or "").startswith(operacao)) \
                or (resultado and ev.get("resultado") != resultado) or (de and dia < de) or (ate and dia > ate):
            continue
        out.append(ev)
        if len(out) >= limite:
            break
    return out


def resumo_por_usuario(meses: int = 3) -> list[dict]:
    """Último acesso, última atividade e contagens de cada identidade autenticada."""
    por: dict[str, dict] = {}
    for ev in _ler(meses):  # do mais recente para o mais antigo
        chave = (ev.get("login") or "").lower()
        if not chave:
            continue
        r = por.setdefault(chave, {"login": ev.get("login"), "email": ev.get("email"), "nome": ev.get("nome"),
                                   "perfil": ev.get("perfil"), "ultima_atividade": ev.get("em"), "ultimo_ip": ev.get("ip"),
                                   "ultimo_acesso": None, "acessos": 0, "gravacoes": 0, "recusas": 0, "downloads": 0})
        if ev.get("operacao") == "acesso":
            r["acessos"] += 1
            r["ultimo_acesso"] = r["ultimo_acesso"] or ev.get("em")
        elif ev.get("resultado") == "recusado":
            r["recusas"] += 1
        elif (ev.get("operacao") or "").startswith(OP_DOWNLOAD):   # só os arquivos que o servidor terminou de enviar
            r["downloads"] += ev.get("resultado") == "disponibilizado"
        else:
            r["gravacoes"] += 1
    return sorted(por.values(), key=lambda x: x["ultima_atividade"] or "", reverse=True)
