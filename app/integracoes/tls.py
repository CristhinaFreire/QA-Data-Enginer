"""Verificação TLS das integrações HTTP de leitura.

A validação do certificado é sempre feita (CERT_REQUIRED e verificação do nome do host). Este módulo apenas escolhe a
loja de certificados confiáveis: a do sistema operacional (Windows, via ``truststore``), que é necessária em redes
corporativas com certificado de inspeção. Não existe modo de desligar a verificação, nem por configuração nem por parâmetro.
"""
from __future__ import annotations

import ssl

from .contratos import IntegracaoErro


def contexto_tls_sistema() -> ssl.SSLContext:
    """Contexto TLS que usa os certificados confiáveis do sistema (``truststore``).

    Levanta ``IntegracaoErro`` (código ``configuracao``) se o pacote não estiver instalado: sem ele, a conexão corporativa
    falharia com erro de certificado e a plataforma não deve cair silenciosamente em outra loja de certificados.
    """
    try:
        import truststore
    except ImportError as e:
        raise IntegracaoErro("Pacote truststore ausente no ambiente Python do projeto (instale requirements.txt). "
                             "Sem ele a verificação TLS corporativa não é possível.", "configuracao") from e
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
