def versao_esquema(_db=None) -> int: return 0
def situacao_origens(_db=None, consequencia: str = "") -> dict:
    return {"versao": 0, "origem_rastreavel": False, "motivo": "Somente artefatos locais são aceitos nesta versão."}
