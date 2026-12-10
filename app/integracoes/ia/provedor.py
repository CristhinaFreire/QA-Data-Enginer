"""Provedor de IA da 0.7.0 com três modos: desabilitado, simulado e ativo.

* ``desabilitado`` — comportamento atual: nada é enviado a lugar nenhum.
* ``simulado`` — respostas CONTROLADAS geradas localmente a partir das evidências (sem modelo), para testes e
  demonstração. ``IA_SIMULADO_CENARIO`` injeta respostas defeituosas (json_invalido, objeto_inventado,
  sem_evidencia, evidencia_inexistente, incompleta, erro) para exercitar as validações.
* ``ativo`` — reutiliza ``app.integrations.llm.ProvedorAnthropic`` (0.5.0), que só opera com a chave definida e
  ``LLM_AUTORIZADO_DADOS_CORPORATIVOS=true``. A ativação real depende de autorização institucional.
Nenhum modo substitui o QA determinístico, aprova regras ou altera artefatos.
"""
from __future__ import annotations

import json
import re

from ...config import get_settings
from ...integrations.llm import ProvedorAnthropic
from .. import configuracao


class ProvedorIndisponivel:
    externo = False

    def __init__(self, modo: str, motivo: str):
        self.nome, self.modelo, self.modo, self.motivo = "nenhum", None, modo, motivo

    def disponivel(self) -> tuple[bool, str]:
        return False, self.motivo

    def completar(self, sistema: str, mensagem: str, max_tokens: int = 3000) -> str:
        raise RuntimeError(self.motivo)


class ProvedorAtivo:
    externo = True

    def __init__(self, cfg: configuracao.ConfigIA):
        self.cfg, self.modo, self.nome, self.modelo = cfg, "ativo", cfg.provedor, cfg.modelo
        self._p = ProvedorAnthropic(get_settings())

    def disponivel(self) -> tuple[bool, str]:
        pend = self.cfg.pendencias()
        if pend:
            return False, "IA ativa sem configuração/autorização completa: " + ", ".join(pend)
        return self._p.disponivel()

    def completar(self, sistema: str, mensagem: str, max_tokens: int = 3000) -> str:
        return self._p.completar(sistema, mensagem, max_tokens=max_tokens)


IDENT = re.compile(r"\b[A-Z][A-Z0-9]*_[A-Z0-9_]{2,}\b")
REGRA = re.compile(r"\b(RN\d{2,3})\s*[:\-–]\s*(.+)")
TERMO = re.compile(r'["“«`]([^"”»`\n]{2,60})["”»`]')


class ProvedorSimulado:
    """Gera itens a partir das evidências recebidas — determinístico e sem conhecimento externo."""
    externo = False

    def __init__(self, cenario: str = "normal"):
        self.nome, self.modelo, self.modo, self.cenario = "simulado", "simulado-v1", "simulado", cenario

    def disponivel(self) -> tuple[bool, str]:
        return True, "IA simulada (respostas controladas, sem modelo)."

    def completar(self, sistema: str, mensagem: str, max_tokens: int = 3000) -> str:
        if self.cenario == "erro":
            raise RuntimeError("Falha simulada do provedor de IA.")
        if self.cenario == "json_invalido":
            return "Não consegui produzir JSON desta vez."
        m = re.search(r"<evidencias>\s*(\[.*\])\s*</evidencias>", mensagem, re.S)
        evid = json.loads(m.group(1)) if m else []
        mr = re.search(r"<regras>\s*(\[.*\])\s*</regras>", mensagem, re.S)
        if mr:   # análise contextual das regras aprovadas (integracoes/ia/contextual.py)
            return json.dumps(self._contextual(json.loads(mr.group(1)), evid), ensure_ascii=False)
        itens: list[dict] = []
        if any(e.get("tipo", "").startswith("jira_") for e in evid):
            itens = self._resumo_projeto(evid)
        sql_texto = " ".join(e["texto"] for e in evid if e["tipo"] in ("sql", "odi")).upper()
        regras_vistas: set[str] = set()
        for e in evid:
            if e["tipo"] == "documento":
                for rid, texto in REGRA.findall(e["texto"])[:6]:
                    if rid in regras_vistas:
                        continue
                    regras_vistas.add(rid)
                    itens.append({"tipo": "fato", "categoria": "regra_negocio", "texto": f"{rid}: {texto.strip()[:220]}",
                                  "evidencias": [e["id"]], "objetos": IDENT.findall(texto)[:5]})
                    citados = [o for o in IDENT.findall(texto) if o not in sql_texto]
                    if citados and sql_texto:
                        itens.append({"tipo": "hipotese", "categoria": "requisito_x_sql",
                                      "texto": f"A regra {rid} cita {', '.join(citados[:3])}, mas nenhum SQL/ODI do projeto "
                                               "referencia esse(s) objeto(s); a regra pode não estar implementada.",
                                      "evidencias": [e["id"]], "objetos": citados[:3]})
            elif e["tipo"] == "oracle" and e.get("classificacao") == "divergencia":
                itens.append({"tipo": "inferencia", "categoria": "correlacao",
                              "texto": f"O dicionário do banco diverge da documentação em {e.get('objeto')}: a documentação "
                                       "provavelmente está desatualizada ou o objeto foi alterado sem registro.",
                              "evidencias": [e["id"]], "objetos": [e.get("objeto")] if e.get("objeto") else []})
            elif e["tipo"] == "achado" and e.get("classificacao") in ("erro_comprovado", "nao_conforme", "alerta"):
                itens.append({"tipo": "inferencia", "categoria": "explicacao",
                              "texto": f"O achado determinístico “{e['texto'][:160]}” deve ser tratado antes da homologação.",
                              "evidencias": [e["id"]], "objetos": []})
        itens = itens[:25]
        if self.cenario == "objeto_inventado" and evid:
            itens.append({"tipo": "fato", "categoria": "correlacao", "texto": "A carga grava em DW_DEMO.TB_INVENTADA_XYZ.",
                          "evidencias": [evid[0]["id"]], "objetos": ["DW_DEMO.TB_INVENTADA_XYZ"]})
        if self.cenario == "sem_evidencia":
            itens.append({"tipo": "fato", "categoria": "inconsistencia", "texto": "A carga é executada duas vezes por dia.",
                          "evidencias": [], "objetos": []})
        if self.cenario == "evidencia_inexistente":
            itens.append({"tipo": "fato", "categoria": "correlacao", "texto": "Há um job de reprocessamento semanal.",
                          "evidencias": ["E999"], "objetos": []})
        resp = {"itens": itens, "limitacoes": ["Interpretação SIMULADA: respostas controladas, sem modelo de IA."]}
        if self.cenario == "incompleta":
            resp = {"limitacoes": ["resposta truncada"]}
        return json.dumps(resp, ensure_ascii=False)


    def _contextual(self, regras: list[dict], evid: list[dict]) -> dict:
        """Resposta CONTROLADA para a análise contextual: procura, nos arquivos recebidos, os termos escritos entre aspas na
        orientação de cada regra. Não há modelo nem conhecimento externo; serve para homologar o fluxo, não o julgamento."""
        itens, situacao = [], []
        for r in regras:
            termos = [t.strip() for t in TERMO.findall(r.get("orientacao") or "") if t.strip()]
            if not termos:
                situacao.append({"regra": r["codigo"], "resultado": "nao_avaliada",
                                 "motivo": "o provedor simulado só reconhece termos escritos entre aspas na orientação da regra"})
                continue
            achados = 0
            for e in evid:
                for termo in termos:
                    m = re.search(r"\s+".join(re.escape(p) for p in termo.split()), e["texto"], re.I)
                    if not m or achados >= 3:
                        continue
                    ini = e["texto"].rfind("\n", 0, m.start()) + 1
                    fim = e["texto"].find("\n", m.end())
                    linha = " ".join(e["texto"][ini:fim if fim != -1 else len(e["texto"])].split())[:200]
                    itens.append({"regra": r["codigo"], "tipo": "inferencia", "categoria": "inconsistencia",
                                  "texto": f"Possível ocorrência do ponto de atenção da regra: «{termo}».", "trecho": linha,
                                  "evidencias": [e["id"]], "objetos": [],
                                  "impacto": "A avaliar: o trecho pode indicar o problema descrito na orientação da regra.",
                                  "falta_confirmar": "Revisão do trecho por uma pessoa, considerando o contexto da carga."})
                    achados += 1
            situacao.append({"regra": r["codigo"], "resultado": "indicio" if achados else "sem_indicio", "motivo": ""})
        if self.cenario == "regra_inexistente" and evid:
            itens.append({"regra": "XX-INEXISTENTE-999", "tipo": "fato", "categoria": "inconsistencia", "texto": "Apontamento sobre uma regra que não foi enviada.",
                          "trecho": evid[0]["texto"][:40], "evidencias": [evid[0]["id"]], "objetos": []})
        if self.cenario == "trecho_inventado" and evid and regras:
            itens.append({"regra": regras[0]["codigo"], "tipo": "fato", "categoria": "inconsistencia", "texto": "Apontamento com trecho que não está no arquivo.",
                          "trecho": "trecho que nao existe em nenhum arquivo analisado", "evidencias": [evid[0]["id"]], "objetos": []})
        if self.cenario == "incompleta":
            return {"limitacoes": ["resposta truncada"]}
        return {"itens": itens, "regras": situacao,
                "limitacoes": ["Análise contextual SIMULADA: sem modelo de IA. O provedor simulado só procura, nos arquivos, os termos "
                               "escritos entre aspas na orientação de cada regra."]}

    @staticmethod
    def _resumo_projeto(evid: list[dict]) -> list[dict]:
        """v0.8.0 — resumo do projeto a partir de METADADOS do JIRA (sem conhecimento externo)."""
        execucao = [e for e in evid if e["tipo"] == "jira_issue" and "(Em andamento)" in e["texto"]]
        itens: list[dict] = []
        por_epico: dict[str, list[str]] = {}
        for e in execucao:
            m = re.search(r"épico (\S+)", e["texto"])
            por_epico.setdefault(m.group(1) if m else "—", []).append(e["id"])
        com_epico = {k: v for k, v in por_epico.items() if k != "—"}
        if com_epico:
            ep, ids = max(com_epico.items(), key=lambda x: len(x[1]))
            itens.append({"tipo": "inferencia", "categoria": "explicacao",
                          "texto": f"O trabalho em execução concentra-se na etapa {ep} ({len(ids)} issue(s) em andamento).",
                          "evidencias": ids[:6]})
        revisao = [e["id"] for e in execucao if re.search(r"status [^|]*revis", e["texto"], re.I)]
        if revisao:
            itens.append({"tipo": "hipotese", "categoria": "inconsistencia",
                          "texto": f"{len(revisao)} issue(s) em revisão podem estar aguardando validação ou homologação; "
                                   "confirmar com a equipe.", "evidencias": revisao[:6]})
        sem_epico = por_epico.get("—", [])
        if sem_epico:
            itens.append({"tipo": "hipotese", "categoria": "recomendacao",
                          "texto": f"{len(sem_epico)} issue(s) em andamento sem épico podem não estar associadas a uma etapa "
                                   "do projeto.", "evidencias": sem_epico[:6]})
        if not execucao:
            proj = next((e["id"] for e in evid if e["tipo"] == "jira_projeto"), None)
            itens.append({"tipo": "hipotese", "categoria": "explicacao",
                          "texto": "Não há issues em andamento: o projeto pode estar pausado, concluído ou aguardando início.",
                          "evidencias": [proj] if proj else []})
        return itens


def obter(cfg: configuracao.ConfigIA | None = None):
    cfg = cfg or configuracao.ia()
    if cfg.modo == "simulado":
        return ProvedorSimulado(cfg.cenario_simulado)
    if cfg.modo == "ativo":
        return ProvedorAtivo(cfg)
    return ProvedorIndisponivel("desabilitado", "IA desabilitada (IA_MODO=desabilitado).")
