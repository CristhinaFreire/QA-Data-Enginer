from io import BytesIO
from zipfile import ZipFile

import pytest

from app.analysis.etl_parser import OdiFormatoInvalido, analisar_export
from app.analysis.sql_parser import analisar_script
from app.importacao.pacote import Limites, PacoteErro, ler_pacote_zip, normalizar_caminho


def limites() -> Limites:
    return Limites(
        max_pacote_bytes=2_000_000,
        max_arquivo_bytes=1_000_000,
        max_itens=20,
        max_descompactado_bytes=1_500_000,
    )


def zip_bytes(nome: str, conteudo: bytes) -> bytes:
    buf = BytesIO()
    with ZipFile(buf, "w") as z:
        z.writestr(nome, conteudo)
    return buf.getvalue()


def test_sql_parser_preserves_objects_and_commands() -> None:
    resultado = analisar_script("CREATE TABLE DIM_EXEMPLO (ID INTEGER); SELECT ID FROM DIM_EXEMPLO;")
    assert resultado.total_comandos == 2
    assert any(x.get("nome") == "DIM_EXEMPLO" for x in resultado.objetos)


def test_etl_parser_rejects_entity_declarations() -> None:
    with pytest.raises(OdiFormatoInvalido):
        analisar_export('<!DOCTYPE x [<!ENTITY e SYSTEM "file:///tmp/segredo">]><x/>')


def test_zip_rejects_traversal_and_accepts_safe_file() -> None:
    caminho, motivo = normalizar_caminho("../fora.txt")
    assert caminho == "../fora.txt"
    assert motivo and ".." in motivo
    itens = ler_pacote_zip(zip_bytes("entrada.sql", b"SELECT 1;"), limites())
    assert itens[0].problema is None
    assert itens[0].sha256
    inseguro = ler_pacote_zip(zip_bytes("../fora.sql", b"SELECT 1;"), limites())
    assert inseguro[0].problema == "inseguro"


def test_zip_enforces_global_size_limit() -> None:
    with pytest.raises(PacoteErro):
        ler_pacote_zip(zip_bytes("entrada.sql", b"x" * 40), Limites(10, 100, 20, 10))
