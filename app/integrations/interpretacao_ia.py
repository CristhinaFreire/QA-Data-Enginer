"""Interpretação documental assistida por IA (opcional) orientada pela skill `qa_local-oracle-odi`.

Fluxo:
  1. A análise documental determinística (`analysis/documental.py`) SEMPRE executa.
  2. Se o provedor de IA estiver disponível — chave definida E LLM_AUTORIZADO_DADOS_CORPORATIVOS=true —
     o texto dos documentos é enviado ao Claude com as instruções da skill como prompt de sistema.
  3. O retorno (JSON) é mesclado como COMPLEMENTO: itens novos recebem `fonte_interpretacao="ia"`.
     A IA nunca gera achado de conformidade técnica nem altera classificações do QA.
Sem autorização, nenhuma chamada externa é feita e a limitação é registrada no log e na tela.

A skill é procurada em `SKILLS_DIR/<nome>/SKILL.md` (padrão: ./skills/qa_local-oracle-odi/SKILL.md).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from ..config import Settings, get_settings
from .llm import ProvedorLLM, obter_provedor

INSTRUCOES_SAIDA = """Você recebe documentos de um projeto de engenharia de dados (Oracle/ODI) da QA Local.
Extraia SOMENTE o que estiver escrito nos documentos; não invente objetos nem regras.
Responda apenas com JSON válido, sem texto adicional, no formato:
{"objetivo": "", "sistemas_origem": [], "sistemas_destino": [],
 "objetos": [{"nome": "", "tipo": "TABELA|VIEW|MAPPING_ODI|PACKAGE|PROCEDURE|VARIAVEL_ODI|COLUNA|ESQUEMA"}],
 "regras": [{"id": "", "texto": ""}], "transformacoes": [""], "requisitos": [""], "dependencias": [""],
 "lacunas": [""]}"""


@dataclass
class SkillInfo:
    nome: str
    caminho: str
    encontrada: bool
    conteudo: str = ""

    def publico(self) -> dict:
        return {"nome": self.nome, "caminho": self.caminho, "encontrada": self.encontrada, "tamanho": len(self.conteudo)}


def carregar_skill(s: Settings | None = None) -> SkillInfo:
    s = s or get_settings()
    caminho = Path(s.skills_dir) / s.skill_documental / "SKILL.md"
    if caminho.is_file():
        return SkillInfo(s.skill_documental, str(caminho), True, caminho.read_text(encoding="utf-8")[:60000])
    return SkillInfo(s.skill_documental, str(caminho), False)


def situacao(s: Settings | None = None, provedor: ProvedorLLM | None = None) -> dict:
    s = s or get_settings()
    prov = provedor or obter_provedor(s)
    ok, motivo = prov.disponivel()
    skill = carregar_skill(s)
    return {"disponivel": ok, "motivo": motivo, "provedor": prov.nome, "skill": skill.publico(),
            "modo": "deterministico+ia" if ok else "deterministico"}


def _json(texto: str) -> dict:
    m = re.search(r"\{.*\}", texto, re.S)
    if not m:
        raise ValueError("Resposta da IA sem JSON")
    return json.loads(m.group(0))


def complementar(doc: dict, textos: list[tuple[str, str]], provedor: ProvedorLLM | None = None,
                 s: Settings | None = None) -> tuple[dict, dict]:
    """Retorna (doc complementado, registro de uso). Nunca levanta exceção."""
    s = s or get_settings()
    prov = provedor or obter_provedor(s)
    info = situacao(s, prov)
    if not info["disponivel"]:
        info["utilizada"] = False
        return doc, info
    skill = carregar_skill(s)
    sistema = (skill.conteudo + "\n\n" if skill.encontrada else "") + INSTRUCOES_SAIDA
    corpo = "\n\n".join(f"### Documento: {nome}\n{texto[:40000]}" for nome, texto in textos)[:120000]
    try:
        r = _json(prov.completar(sistema, corpo, max_tokens=4000))
    except Exception as e:  # falha de IA não compromete a análise determinística
        info.update({"utilizada": False, "erro": f"{type(e).__name__}: {e}"})
        return doc, info
    doc = dict(doc)
    nomes = {o["nome"] for o in doc.get("objetos", [])}
    novos = [{"nome": o["nome"].upper(), "tipo": o.get("tipo", "IDENTIFICADOR"), "esquema": "", "confianca": "ia",
              "linhas": [], "secoes": [], "papeis": [], "fontes": [], "fonte_interpretacao": "ia"}
             for o in r.get("objetos", []) if isinstance(o, dict) and o.get("nome") and o["nome"].upper() not in nomes]
    doc["objetos"] = doc.get("objetos", []) + novos
    if not doc.get("objetivo") and r.get("objetivo"):
        doc["objetivo"] = r["objetivo"]
    textos_regras = {x["texto"] for x in doc.get("regras", [])}
    doc["regras"] = doc.get("regras", []) + [{"id": x.get("id") or "IA", "texto": x["texto"], "fonte": "ia", "fonte_interpretacao": "ia"}
                                             for x in r.get("regras", []) if isinstance(x, dict) and x.get("texto") and x["texto"] not in textos_regras]
    for chave in ("transformacoes", "dependencias"):
        existentes = {x["texto"] for x in doc.get(chave, [])}
        doc[chave] = doc.get(chave, []) + [{"texto": t, "fonte": "ia", "fonte_interpretacao": "ia"}
                                           for t in r.get(chave, []) if isinstance(t, str) and t not in existentes]
    doc["lacunas_ia"] = [t for t in r.get("lacunas", []) if isinstance(t, str)]
    info.update({"utilizada": True, "objetos_adicionados": len(novos)})
    return doc, info
