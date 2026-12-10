"""Configuração do controle de acesso, só por variáveis de ambiente (lidas a cada uso; o ``.env`` é carregado por
``get_settings``). Nenhum valor secreto fica em variável: o segredo do proxy e os perfis ficam em arquivos de ``segredos/``."""
from __future__ import annotations

import os
from pathlib import Path

from ..config import BASE_DIR, get_settings


def _env(nome: str, padrao: str = "") -> str:
    get_settings()  # garante o carregamento do .env
    return (os.getenv(nome) or padrao).strip()


def ligado() -> bool:
    """``desligado`` (padrão, ausente ou vazio) = comportamento da baseline. Qualquer outro valor liga o controle:
    um valor digitado errado nunca deixa a aplicação aberta por engano."""
    return _env("ACESSO_MODO", "desligado").lower() != "desligado"


def arquivo_perfis() -> Path:
    return Path(_env("ACESSO_PERFIS_ARQUIVO", str(BASE_DIR / "segredos" / "perfis_acesso.json")))


def arquivo_segredo() -> Path:
    return Path(_env("ACESSO_SEGREDO_ARQUIVO", str(BASE_DIR / "segredos" / "segredo_proxy.txt")))


def dominio() -> str:
    """Nome NetBIOS do domínio aceito no login repassado pelo proxy (``DOMINIO\\usuario``)."""
    return _env("ACESSO_DOMINIO", "SISTEMAQA Local").upper()


def diretorio_tipo() -> str:
    """``ad`` (padrão): Active Directory, consulta somente leitura. ``simulado``: arquivo de contas fictícias, só para
    desenvolvimento e testes; a interface mostra que o diretório é simulado."""
    t = _env("ACESSO_DIRETORIO", "ad").lower()
    return "simulado" if t == "simulado" else "ad"


def diretorio_arquivo() -> Path:
    return Path(_env("ACESSO_DIRETORIO_ARQUIVO", str(BASE_DIR / "segredos" / "diretorio_simulado.json")))


def _segundos(nome: str, padrao: int, minimo: int) -> int:
    try:
        return max(minimo, int(_env(nome, str(padrao))))
    except ValueError:
        return padrao


def ttl_diretorio_s() -> int:
    """De quanto em quanto tempo as contas nominais são conferidas de novo no diretório. Padrão: 5 minutos."""
    return _segundos("ACESSO_DIRETORIO_TTL_S", 300, 30)


def ttl_grupos_s() -> int:
    """De quanto em quanto tempo a participação de cada usuário nos grupos de entrada é conferida. Padrão: 5 minutos."""
    return _segundos("ACESSO_GRUPOS_TTL_S", 300, 30)


def validade_maxima_s() -> int:
    """Com o diretório FORA DO AR, por quanto tempo a última conferência bem-sucedida continua valendo. Depois disso a
    identidade deixa de ser aceita (falha fechada) até que possa ser conferida de novo: ninguém fica autorizado
    indefinidamente por dados antigos. Padrão: 15 minutos."""
    return _segundos("ACESSO_DIRETORIO_VALIDADE_MAX_S", 900, 60)


def autorizacao_individual() -> bool:
    """Política de autorização (MVP 1.2). ``individual`` (padrão, e também qualquer valor não reconhecido): o grupo de entrada
    é só ELEGIBILIDADE e ninguém entra sem autorização individual ativa em ``acesso_autorizacoes``. ``grupo``: a política
    do MVP 1.1 (o grupo autoriza sozinho), aceita só quando escrita explicitamente — nunca é adotada por omissão ou erro
    de digitação, de modo que não existe retorno automático à concessão pelo grupo."""
    return _env("ACESSO_AUTORIZACAO", "individual").lower() != "grupo"


def concessao_excepcional() -> bool:
    """Concessão a contas FORA do grupo de elegibilidade. Padrão: desabilitada, até a aprovação da política corporativa."""
    return _env("ACESSO_CONCESSAO_EXCEPCIONAL", "desabilitada").lower() == "habilitada"


def ttl_membros_s() -> int:
    """Validade da lista de membros do grupo de elegibilidade usada pela tela administrativa. Padrão: 10 minutos."""
    return _segundos("ACESSO_MEMBROS_TTL_S", 600, 30)


def perfis_gravaveis() -> bool:
    """A aplicação pode gravar o arquivo de perfis? Padrão: NÃO (a tela é só consulta; o arquivo é alterado por um
    administrador no servidor, e a alteração é registrada na auditoria como feita fora da aplicação)."""
    return _env("ACESSO_PERFIS_GRAVACAO", "desabilitada").lower() == "habilitada"
