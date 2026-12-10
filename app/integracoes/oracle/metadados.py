"""Fonte de metadados Oracle da 0.7.0 — somente leitura, com auditoria de cada consulta.

Compatível com o protocolo ``FonteMetadadosOracle`` da 0.5.0 (``disponivel``/``colunas_tabela``).
Cada consulta registra: ambiente, esquema, objeto, modelo de consulta, linhas, duração e momento.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone

from .. import auditoria, configuracao
from ..contratos import IntegracaoErro
from . import seguranca, transportes
from . import simulado as sim


def agora_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class FonteOracle:
    def __init__(self, cfg: configuracao.ConfigOracle | None = None, transporte=None, usuario: str = ""):
        self.cfg = cfg or configuracao.oracle()
        from ..escopo import ORACLE_NO_ESCOPO, exigir_oracle
        if self.cfg.modo == "ativo" and not ORACLE_NO_ESCOPO:
            exigir_oracle()                 # fora do escopo: nenhum acesso real, mesmo com configuração explícita
        if self.cfg.modo == "desabilitado":
            raise IntegracaoErro("Integração Oracle desabilitada (ORACLE_MODO=desabilitado).", "desabilitado")
        if self.cfg.modo == "ativo":
            pend = self.cfg.pendencias()
            if pend:
                raise IntegracaoErro("Oracle sem configuração completa: " + ", ".join(pend), "configuracao")
        self.simulado = self.cfg.modo == "simulado"
        self.t = transporte or transportes.criar(self.cfg)
        self.usuario = usuario
        self._cache: dict = {}
        self.consultas: list[dict] = []      # trilha de evidências desta execução

    # ------------------------------------------------------------------ configuração efetiva
    def ambientes(self) -> list[str]:
        return list(self.cfg.ambientes)

    def esquemas(self, ambiente: str) -> tuple[str, ...]:
        amb = self.cfg.ambientes.get(ambiente)
        if not amb:
            raise IntegracaoErro(f"Ambiente {ambiente} não configurado (ORACLE_AMBIENTES).", "entrada")
        if amb.esquemas:
            return amb.esquemas
        return sim.ESQUEMAS if self.simulado else ()

    def disponivel(self) -> tuple[bool, str]:
        return True, f"Oracle ({'simulado' if self.simulado else self.cfg.transporte}) — somente metadados."

    # ------------------------------------------------------------------ execução
    def consultar(self, ambiente: str, nome_consulta: str, **binds) -> list[dict]:
        esquemas = self.esquemas(ambiente)
        c, limpos = seguranca.preparar(nome_consulta, binds, esquemas)
        chave = (ambiente, c.nome, tuple(sorted(limpos.items())))
        if chave in self._cache:
            return self._cache[chave]
        t0 = time.perf_counter()
        quando = agora_iso()
        alvo = f"{ambiente}:{limpos.get('dono', '')}.{limpos.get('nome', '*')}"
        try:
            brutas = self.t.executar(ambiente, c, limpos, self.cfg.max_linhas)
        except IntegracaoErro as e:
            auditoria.registrar("oracle", "consulta_metadados", resultado="erro", modo=self.cfg.modo, usuario=self.usuario,
                                alvo=alvo, duracao_ms=int((time.perf_counter() - t0) * 1000),
                                detalhes={"consulta": c.nome, "codigo": e.codigo, "erro": str(e)})
            raise
        linhas, truncado = seguranca.limitar(brutas, self.cfg.max_linhas, self.cfg.max_bytes)
        reg = {"ambiente": ambiente, "esquema": limpos.get("dono"), "objeto": limpos.get("nome"), "consulta": c.nome,
               "linhas": len(linhas), "truncado": truncado, "consultado_em": quando,
               "duracao_ms": int((time.perf_counter() - t0) * 1000)}
        self.consultas.append(reg)
        auditoria.registrar("oracle", "consulta_metadados", modo=self.cfg.modo, usuario=self.usuario, alvo=alvo,
                            duracao_ms=reg["duracao_ms"], detalhes={k: reg[k] for k in ("consulta", "linhas", "truncado")})
        self._cache[chave] = linhas
        return linhas

    def testar(self, ambiente: str) -> dict:
        info = self.t.testar(ambiente)
        contagens = {}
        for dono in self.esquemas(ambiente):
            r = self.consultar(ambiente, "contar_objetos", dono=dono)
            contagens[dono] = (r[0] if r else {}).get("QTD", 0)
        return {**info, "ambiente": ambiente, "objetos_por_esquema": contagens}

    # ------------------------------------------------------------------ alto nível
    def localizar(self, ambiente: str, nome: str, dono: str | None = None) -> list[dict]:
        donos = [dono] if dono else list(self.esquemas(ambiente))
        achados = []
        for d in donos:
            achados += self.consultar(ambiente, "objeto", dono=d, nome=nome)
        return achados

    def descrever(self, ambiente: str, dono: str, nome: str, tipo: str) -> dict:
        d = {"ambiente": ambiente, "esquema": dono, "nome": nome, "tipo": tipo}
        if tipo in ("TABLE", "VIEW", "MATERIALIZED VIEW"):
            d["colunas"] = self.consultar(ambiente, "colunas", dono=dono, nome=nome)
        if tipo == "TABLE":
            d["restricoes"] = self.consultar(ambiente, "restricoes", dono=dono, nome=nome)
        if tipo in ("VIEW", "MATERIALIZED VIEW", "PROCEDURE", "FUNCTION", "PACKAGE"):
            d["dependencias"] = self.consultar(ambiente, "dependencias", dono=dono, nome=nome)
        if tipo == "VIEW" and self.cfg.ler_definicao_views:
            r = self.consultar(ambiente, "definicao_view", dono=dono, nome=nome)
            d["definicao"] = (r[0].get("TEXT") or "")[:20000] if r else None
        return d

    def nomes(self, ambiente: str, dono: str) -> list[str]:
        return [r["OBJECT_NAME"] for r in self.consultar(ambiente, "nomes_esquema", dono=dono)]

    def colunas_tabela(self, ambiente: str, esquema: str, tabela: str) -> list[dict]:   # protocolo 0.5.0
        return self.consultar(ambiente, "colunas", dono=esquema, nome=tabela)

    def fechar(self):
        self.t.fechar()
