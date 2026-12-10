"""Provedor de IA desacoplado.

- `none` (padrão): nenhuma chamada externa.
- `anthropic`: Claude via API HTTP. Só é usado se LLM_AUTORIZADO_DADOS_CORPORATIVOS=true,
  pois os prompts podem conter metadados de objetos corporativos.
Para trocar de provedor, implementar `ProvedorLLM` e registrar em `obter_provedor`.
"""
from __future__ import annotations

import os
from typing import Protocol

from ..config import Settings, get_settings


class ProvedorLLM(Protocol):
    nome: str

    def disponivel(self) -> tuple[bool, str]: ...

    def completar(self, sistema: str, mensagem: str, max_tokens: int = 800) -> str: ...


class ProvedorNulo:
    nome = "none"

    def disponivel(self) -> tuple[bool, str]:
        return False, "IA desabilitada (LLM_PROVIDER=none)."

    def completar(self, sistema: str, mensagem: str, max_tokens: int = 800) -> str:
        raise RuntimeError("Provedor de IA desabilitado")


class ProvedorAnthropic:
    nome = "anthropic"
    URL = "https://api.anthropic.com/v1/messages"

    def __init__(self, s: Settings):
        self.s = s

    def disponivel(self) -> tuple[bool, str]:
        if not os.getenv(self.s.llm_api_key_env):
            return False, f"Variável {self.s.llm_api_key_env} não definida."
        if not self.s.llm_autorizado_dados_corporativos:
            return False, "Envio de dados corporativos a serviço externo não autorizado (LLM_AUTORIZADO_DADOS_CORPORATIVOS=false)."
        return True, f"Claude ({self.s.llm_model}) habilitado."

    def completar(self, sistema: str, mensagem: str, max_tokens: int = 800) -> str:
        ok, motivo = self.disponivel()
        if not ok:
            raise RuntimeError(motivo)
        import httpx
        r = httpx.post(self.URL, timeout=60, headers={
            "x-api-key": os.environ[self.s.llm_api_key_env], "anthropic-version": "2023-06-01",
            "content-type": "application/json"},
            json={"model": self.s.llm_model, "max_tokens": max_tokens, "system": sistema,
                  "messages": [{"role": "user", "content": mensagem}]})
        r.raise_for_status()
        return "".join(b.get("text", "") for b in r.json().get("content", []))


def obter_provedor(s: Settings | None = None) -> ProvedorLLM:
    s = s or get_settings()
    if s.llm_provider == "anthropic":
        return ProvedorAnthropic(s)
    return ProvedorNulo()
