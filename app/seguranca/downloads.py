"""Auditoria de downloads e exportações (evolução E1, autorizada pela responsável em 04/12/2026).

Toda rota que entrega arquivo está em ``ROTAS`` (``tests/test_acesso_downloads.py`` percorre as rotas da aplicação e
falha se alguma ficar de fora). Para cada pedido a uma dessas rotas a camada de acesso grava, no MESMO arquivo e formato
da auditoria de acessos (``acessos-AAAAMM.jsonl``), eventos com a operação ``download.*`` e um destes resultados:

  ``solicitado``       o pedido chegou de um usuário autorizado; gravado ANTES de qualquer leitura ou geração do arquivo.
                       Se este registro não puder ser gravado, o arquivo NÃO é entregue (503);
  ``disponibilizado``  o servidor concluiu o envio do arquivo (resposta 2xx, corpo inteiro entregue à conexão).
                       NÃO afirma que o usuário recebeu ou abriu o arquivo: isso o backend não tem como comprovar;
  ``falhou``           o arquivo não foi gerado, não existe, ou o envio foi interrompido;
  ``recusado``         o pedido foi negado (sem entrada, perfil insuficiente, ou análise avulsa de outra pessoa).

Quem, quando, de onde: os campos normais da auditoria. O quê: ``detalhes`` com projeto, identificador do artefato ou
documento, versão e origem, preenchidos pela rota (``api.deps.descrever_download``). Nunca conteúdo de arquivo, corpo de
requisição, cabeçalho, segredo ou token. Leitura na tela (texto exibido na página) não é download e não entra aqui.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs

from . import auditoria

log = logging.getLogger("qa_cargas.acesso")

PREFIXO = "download."
SOLICITADO, DISPONIBILIZADO, FALHOU, RECUSADO = "solicitado", "disponibilizado", "falhou", "recusado"
CHAVE_DETALHES = "qa_download"          # dict que a rota preenche com o que está sendo entregue
CHAVE_NEGADO = "qa_download_negado"     # a rota marca quando responde 404 por falta de visibilidade (avulsa de outra pessoa)
SEM_REGISTRO = ("Não foi possível registrar este pedido na auditoria; por isso o arquivo não foi entregue. "
                "Tente de novo e, se persistir, avise a administração do QA Local.")
VERDADEIROS = ("1", "true", "on", "yes")
N = r"(\d+)"

# (caminho depois de /api, operação, nome do identificador que vem no caminho, parâmetro que precisa ser verdadeiro)
ROTAS: list[tuple[str, str, str, str]] = [
    (rf"/artefatos/{N}/original", "download.artefato", "artefato_id", ""),
    (rf"/analises/{N}/documentacao\.docx", "download.documentacao_word", "analise_id", ""),
    # o texto exibido na tela usa a mesma rota sem o parâmetro; só o pedido de arquivo (?download=true) é download
    (rf"/analises/{N}/documentacao", "download.documentacao_markdown", "analise_id", "download"),
    (rf"/analises/{N}/relatorio-integrado", "download.relatorio_integrado", "analise_id", ""),
    (rf"/qualidade/avaliacoes/{N}/parecer\.pdf", "download.parecer_pdf", "avaliacao_id", ""),
    (rf"/qualidade/avaliacoes/{N}/matriz\.xlsx", "download.matriz_excel", "avaliacao_id", ""),
    (rf"/qualidade/pareceres/{N}/arquivo\.pdf", "download.parecer_emitido_pdf", "parecer_id", ""),
    (rf"/qualidade/pareceres/{N}/arquivo\.xlsx", "download.matriz_emitida_excel", "parecer_id", ""),
    (r"/regras/exportar", "download.regras_yaml", "", ""),
    (r"/administracao/painel/exportar", "download.painel_administrativo_excel", "", ""),   # MVP 1.2: só indicadores agregados
    (r"/nomenclatura/modelo-declaracao", "download.modelo_declaracao", "", ""),
]
_COMPILADAS = [(re.compile(rf"^{p}/?$"), op, chave, param) for p, op, chave, param in ROTAS]


@dataclass(frozen=True)
class Download:
    operacao: str
    detalhes: dict = field(default_factory=dict)


def classificar(metodo: str, caminho_api: str, consulta: bytes | str = b"") -> Download | None:
    """``Download`` quando o pedido é de arquivo; ``None`` para qualquer outra consulta."""
    if metodo.upper() != "GET":
        return None
    for rx, op, chave, param in _COMPILADAS:
        m = rx.match(caminho_api)
        if not m:
            continue
        if param:
            texto = consulta.decode("latin-1") if isinstance(consulta, bytes) else consulta
            if (parse_qs(texto).get(param) or [""])[-1].strip().lower() not in VERDADEIROS:
                return None
        return Download(op, {chave: int(m.group(1))} if chave else {})
    return None


async def acompanhar(app, scope, receive, send, dl: Download, dados: dict, responder) -> None:
    """Registra a solicitação, deixa a aplicação responder e registra o desfecho. ``dados`` é a identidade autenticada."""
    base = {"metodo": "GET", "alvo": scope.get("path") or "", **dados}
    try:
        auditoria.registrar(dl.operacao, resultado=SOLICITADO, detalhes=dict(dl.detalhes), obrigatorio=True, **base)
    except OSError:
        log.error("Auditoria indisponível: download recusado para não entregar arquivo sem registro (%s).", dl.operacao)
        await responder(send, 503, SEM_REGISTRO, False)
        return

    est = {"status": 0, "bytes": 0, "completo": False}

    async def enviar(mensagem):
        tipo = mensagem["type"]
        if tipo == "http.response.start":
            est["status"] = mensagem["status"]
        await send(mensagem)
        if tipo == "http.response.body":          # contado só depois de entregue à conexão
            est["bytes"] += len(mensagem.get("body") or b"")
            if not mensagem.get("more_body"):
                est["completo"] = True
        elif tipo == "http.response.pathsend":    # o servidor envia o arquivo direto do disco: tamanho não observado aqui
            est["bytes"], est["completo"] = None, True

    erro = False
    try:
        await app(scope, receive, enviar)
    except BaseException:
        erro = True
        raise
    finally:
        det = {**dl.detalhes, **(scope.get(CHAVE_DETALHES) or {})}
        c = est["status"]
        if scope.get(CHAVE_NEGADO) or c in (401, 403):
            resultado, det["motivo"] = RECUSADO, "sem permissão para ver este projeto, análise ou documento"
        elif not erro and 200 <= c < 300 and est["completo"]:
            resultado, det["bytes"] = DISPONIBILIZADO, est["bytes"]
        else:
            resultado = FALHOU
            det["motivo"] = ("erro ao gerar ou ler o arquivo" if erro or c == 0 or c >= 500
                             else "envio interrompido antes do fim" if 200 <= c < 300
                             else "arquivo ou registro não encontrado" if c == 404
                             else "arquivo indisponível para este pedido")
        auditoria.registrar(dl.operacao, resultado=resultado, http=c or None, detalhes=det, **base)
