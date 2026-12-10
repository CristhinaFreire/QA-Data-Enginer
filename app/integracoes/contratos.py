class IntegracaoErro(Exception):
    def __init__(self, mensagem: str, codigo: str = "indisponivel", status: int = 503):
        super().__init__(mensagem); self.codigo = codigo; self.status = status
def normalizar_nome(valor: str) -> str: return " ".join((valor or "").split()).casefold()
