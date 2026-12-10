"""Contratos comuns aos quatro módulos de integração."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher

MODULOS = ("jira", "sharepoint", "ia", "oracle")
NOMES = {"jira": "JIRA", "sharepoint": "SharePoint", "ia": "Inteligência Artificial", "oracle": "Oracle (metadados)"}
MODOS = ("desabilitado", "simulado", "ativo")
# estados exibidos na central de integrações
ESTADOS = ("desabilitado", "simulado", "configurado", "conectado", "erro")

# extensões priorizadas na descoberta (mesma prioridade da importação local)
PRIORIDADE_1 = {".md", ".sql", ".xml"}
SUPORTADAS = PRIORIDADE_1 | {".txt", ".csv", ".json", ".yaml", ".yml", ".pdf", ".docx", ".xlsx", ".zip", ".pls", ".pks",
                             ".pkb", ".prc", ".fnc", ".trg", ".vw", ".ddl"}


class IntegracaoErro(Exception):
    """Erro tratado de um provedor. ``codigo`` é estável e aparece na tela e na auditoria."""

    STATUS = {"configuracao": 503, "desabilitado": 503, "autenticacao": 502, "sem_permissao": 403, "nao_encontrado": 404,
              "limite": 429, "indisponivel": 503, "bloqueado": 403, "entrada": 422, "resposta_invalida": 502,
              "acima_do_limite": 413, "fora_do_escopo": 503, "esquema": 503}

    def __init__(self, mensagem: str, codigo: str = "indisponivel", status: int | None = None):
        super().__init__(mensagem)
        self.codigo = codigo
        self.status = status or self.STATUS.get(codigo, 502)


@dataclass
class Candidato:
    """Item descoberto numa fonte remota. Só metadados: nada é baixado na descoberta."""
    id: str                       # identificador dentro da descoberta (c1, c2…)
    fonte: str                    # jira | sharepoint
    tipo_item: str                # issue | anexo | arquivo
    id_externo: str               # chave/ID no sistema de origem
    chave_origem: str             # identidade estável usada no versionamento (prefixada pela fonte)
    nome: str
    caminho: str                  # caminho de exibição e dentro do pacote de revisão
    url_web: str = ""
    tamanho: int | None = None
    versao_externa: str = ""      # eTag/cTag (SharePoint), data de atualização (issue) ou id (anexo)
    modificado_em: str | None = None
    extensao: str = ""
    situacao: str = "disponivel"  # disponivel | nao_suportado | acima_do_limite | sem_permissao | bloqueado
    motivo: str = ""
    sugestao: str = "incluir"     # sugestão; nada é selecionado automaticamente
    correspondencia: dict = field(default_factory=dict)   # {criterio, evidencia, confianca}
    metadados: dict = field(default_factory=dict)
    simulado: bool = False

    @property
    def selecionavel(self) -> bool:
        return self.situacao in ("disponivel", "nao_suportado")

    def publico(self) -> dict:
        d = asdict(self)
        d["selecionavel"] = self.selecionavel
        return d


def extensao(nome: str) -> str:
    return ("." + nome.rsplit(".", 1)[-1].lower()) if "." in nome else ""


def avaliar_formato(nome: str, tamanho: int | None, limite_bytes: int) -> tuple[str, str, str]:
    """(situacao, motivo, sugestao) a partir do nome e do tamanho."""
    ext = extensao(nome)
    if tamanho is not None and tamanho > limite_bytes:
        return "acima_do_limite", f"{tamanho / 1048576:.1f} MB excede o limite de {limite_bytes // 1048576} MB por arquivo", "excluir"
    if ext in PRIORIDADE_1:
        return "disponivel", "prioridade 1 (Markdown, SQL, XML ODI)", "incluir"
    if ext in SUPORTADAS:
        return "disponivel", "formato suportado", "incluir"
    return "nao_suportado", "formato sem extrator; se incluído, o original é preservado como no Upload", "excluir"


def normalizar_nome(texto: str) -> str:
    t = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def semelhanca(a: str, b: str) -> float:
    a, b = normalizar_nome(a), normalizar_nome(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    ta, tb = set(a.split()), set(b.split())
    jac = len(ta & tb) / max(1, len(ta | tb))
    return round(max(jac, SequenceMatcher(None, a, b).ratio()), 2)


def confianca(score: float) -> str:
    return "alta" if score >= 0.8 else "media" if score >= 0.5 else "baixa"


SENSIVEIS = re.compile(r"(token|secret|segredo|senha|password|authorization|cookie|api[_-]?key|assertion)", re.I)


def higienizar(obj):
    """Remove valores de chaves sensíveis antes de registrar ou exibir."""
    if isinstance(obj, dict):
        return {k: ("***" if SENSIVEIS.search(str(k)) and not str(k).endswith("_env") else higienizar(v)) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [higienizar(v) for v in obj]
    return obj
