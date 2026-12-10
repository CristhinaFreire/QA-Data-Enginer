"""Fontes locais: arquivos enviados e diretórios selecionados em modo somente leitura."""
class FonteErro(Exception):
    def __init__(self, mensagem: str, status: int = 400): super().__init__(mensagem); self.status = status
INDISPONIVEL = "Fontes externas não fazem parte desta versão local."
def versao_esquema(_db=None): return 0
def disponivel(_db=None): return False
def contagem(_db, ids): return {i: {"local": 0} for i in ids}
def listar(_db, _pid, _incluir=False): return []
def historico(_db, _pid): return []
def sugestoes(_db, _pid): return []
def propostas_da_importacao(_db, _sessao): return []
def registrar_da_importacao(_db, _sessao, _projeto, _usuario): return []
def projetos_relacionados(_db, _pid, _fid): return []
def _fonte(_db, _pid, _fid): return None
def vinculo_origem_ativo(*_args, **_kwargs): return False
