"""Transportes de acesso ao dicionário de dados Oracle.

* ``TransporteSimulado`` — catálogo SINTÉTICO em memória (esquema DW_DEMO dos exemplos), com divergências
  propositais; DBGED simula indisponibilidade. Nunca abre conexão.
* ``TransporteOracledb`` — python-oracledb (modo thin), usuário de leitura do dicionário por ambiente
  (``ORACLE_<AMB>_DSN/_USUARIO/_SENHA_ENV``). Transação ``READ ONLY``, ``call_timeout``, limite de linhas.
  O pacote ``oracledb`` NÃO é dependência obrigatória: sem ele o transporte se declara indisponível.
* ``TransporteMCP`` — cliente JSON-RPC mínimo para um servidor MCP Oracle em HTTP ("streamable HTTP") já
  operado pela equipe (ex.: o servidor local em ``~/oracle-mcp-server``). O servidor MCP disponível na sessão do
  Claude NÃO é reutilizado: o backend precisa do próprio endpoint e credenciais. A ferramenta do servidor recebe
  apenas SQL dos modelos fixos, com identificadores validados.
"""
from __future__ import annotations

import json
import time
from urllib.parse import urlsplit

import httpx

from ..configuracao import ConfigOracle, segredo
from ..contratos import IntegracaoErro
from .consultas import Consulta
from .seguranca import sql_com_literais


class TransporteSimulado:
    nome = "simulado"
    INDISPONIVEIS = {"DBGED"}

    def __init__(self):
        from . import simulado
        self.cat = simulado.CATALOGO

    def testar(self, ambiente: str) -> dict:
        self._ambiente(ambiente)
        return {"servidor": "simulado", "versao": "Oracle 19c (simulado)"}

    def _ambiente(self, ambiente: str):
        if ambiente in self.INDISPONIVEIS:
            raise IntegracaoErro(f"Ambiente {ambiente} indisponível (simulação de falha de conexão).", "indisponivel")

    def executar(self, ambiente: str, c: Consulta, binds: dict, max_linhas: int) -> list[dict]:
        self._ambiente(ambiente)
        dono, nome = binds.get("dono"), binds.get("nome")
        objs = self.cat.get(dono, {})
        o = objs.get(nome) if nome else None
        if c.nome == "contar_objetos":
            return [{"QTD": len(objs)}]
        if c.nome == "nomes_esquema":
            return [{"OBJECT_NAME": n, "OBJECT_TYPE": x["tipo"]} for n, x in objs.items()][:max_linhas + 1]
        if c.nome == "objeto":
            return [{"OWNER": dono, "OBJECT_NAME": nome, "OBJECT_TYPE": o["tipo"], "STATUS": o.get("status", "VALID"),
                     "LAST_DDL_TIME": "2026-10-01T00:00:00"}] if o else []
        if not o:
            return []
        if c.nome == "colunas":
            return [{"COLUMN_NAME": col[0], "DATA_TYPE": col[1], "CHAR_LENGTH": col[2], "DATA_PRECISION": col[3],
                     "DATA_SCALE": col[4], "NULLABLE": col[5], "COLUMN_ID": i} for i, col in enumerate(o.get("colunas", []), 1)]
        if c.nome == "restricoes":
            return [{"CONSTRAINT_NAME": r[0], "CONSTRAINT_TYPE": r[1], "R_OWNER": None, "R_CONSTRAINT_NAME": r[3] if len(r) > 3 else None,
                     "COLUMN_NAME": col, "POSITION": i} for r in o.get("restricoes", []) for i, col in enumerate(r[2], 1)]
        if c.nome == "dependencias":
            return [{"REFERENCED_OWNER": d[0], "REFERENCED_NAME": d[1], "REFERENCED_TYPE": d[2]} for d in o.get("dependencias", [])]
        if c.nome == "definicao_view":
            return [{"TEXT_LENGTH": len(o.get("texto", "")), "TEXT": o.get("texto", "")}] if o["tipo"] == "VIEW" else []
        return []

    def fechar(self):
        pass


class TransporteOracledb:
    nome = "oracledb"

    def __init__(self, cfg: ConfigOracle):
        self.cfg = cfg
        self._conexoes: dict = {}

    def _conectar(self, ambiente: str):
        if ambiente in self._conexoes:
            return self._conexoes[ambiente]
        try:
            import oracledb  # noqa: PLC0415 — dependência opcional, só no modo ativo
        except ImportError as e:
            raise IntegracaoErro("Pacote python-oracledb não instalado no ambiente da aplicação.", "configuracao") from e
        amb = self.cfg.ambientes.get(ambiente)
        if not amb:
            raise IntegracaoErro(f"Ambiente {ambiente} não configurado.", "configuracao")
        pend = amb.pendencias("oracledb")
        if pend:
            raise IntegracaoErro(f"Ambiente {ambiente} sem configuração completa: " + ", ".join(pend), "configuracao")
        try:
            conn = oracledb.connect(user=amb.usuario, password=segredo(amb.senha_env), dsn=amb.dsn)
        except Exception as e:  # erro do driver: não propaga detalhes de conexão
            raise IntegracaoErro(f"Falha ao conectar em {ambiente}: {type(e).__name__}.", "indisponivel") from e
        conn.call_timeout = self.cfg.timeout_s * 1000
        cur = conn.cursor()
        cur.execute("SET TRANSACTION READ ONLY")   # comando fixo; qualquer DML posterior falha no próprio banco
        cur.close()
        self._conexoes[ambiente] = conn
        return conn

    def testar(self, ambiente: str) -> dict:
        conn = self._conectar(ambiente)
        return {"servidor": "oracledb", "versao": getattr(conn, "version", "")}

    def executar(self, ambiente: str, c: Consulta, binds: dict, max_linhas: int) -> list[dict]:
        conn = self._conectar(ambiente)
        cur = conn.cursor()
        try:
            cur.arraysize = min(500, max_linhas + 1)
            cur.execute(c.sql, binds)
            cols = [d[0] for d in cur.description or []]
            return [dict(zip(cols, (v.read() if hasattr(v, "read") else v for v in linha), strict=False))
                    for linha in cur.fetchmany(max_linhas + 1)]
        except Exception as e:
            raise IntegracaoErro(f"Consulta de metadados falhou em {ambiente}: {type(e).__name__}.", "indisponivel") from e
        finally:
            cur.close()

    def fechar(self):
        for conn in self._conexoes.values():
            try:
                conn.rollback()
                conn.close()
            except Exception:  # noqa: BLE001
                pass
        self._conexoes.clear()


class TransporteMCP:
    nome = "mcp"
    PROTOCOLO = "2025-06-18"

    def __init__(self, cfg: ConfigOracle, transporte_http: httpx.BaseTransport | None = None):
        self.cfg = cfg
        p = urlsplit(cfg.mcp_url)
        local = p.hostname in ("localhost", "127.0.0.1", "::1")
        if not cfg.mcp_url or (p.scheme != "https" and not local):
            raise IntegracaoErro("ORACLE_MCP_URL deve ser http://localhost:… (servidor local) ou https://.", "configuracao")
        self.http = httpx.Client(timeout=cfg.timeout_s + 5, transport=transporte_http)
        self.sessao: str | None = None
        self._id = 0
        self.ferramentas: list[str] = []

    def _rpc(self, metodo: str, params: dict | None = None, notificacao: bool = False):
        self._id += 1
        corpo = {"jsonrpc": "2.0", "method": metodo, **({"params": params} if params is not None else {})}
        if not notificacao:
            corpo["id"] = self._id
        h = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
             "MCP-Protocol-Version": self.PROTOCOLO}
        if self.sessao:
            h["Mcp-Session-Id"] = self.sessao
        if self.cfg.mcp_token_env and segredo(self.cfg.mcp_token_env):
            h["Authorization"] = f"Bearer {segredo(self.cfg.mcp_token_env)}"
        try:
            r = self.http.post(self.cfg.mcp_url, json=corpo, headers=h)
        except httpx.HTTPError as e:
            raise IntegracaoErro(f"Servidor MCP Oracle inacessível: {type(e).__name__}.", "indisponivel") from e
        if r.status_code in (401, 403):
            raise IntegracaoErro("Servidor MCP Oracle recusou a autenticação.", "autenticacao")
        if r.status_code >= 400:
            raise IntegracaoErro(f"Servidor MCP Oracle respondeu {r.status_code}.", "indisponivel")
        self.sessao = r.headers.get("Mcp-Session-Id", self.sessao)
        if notificacao:
            return None
        dados = r.text
        if "text/event-stream" in r.headers.get("Content-Type", ""):
            msgs = [linha[5:].strip() for linha in dados.splitlines() if linha.startswith("data:")]
            dados = next((m for m in reversed(msgs) if m), "{}")
        try:
            resp = json.loads(dados)
        except ValueError as e:
            raise IntegracaoErro("Resposta do servidor MCP não é JSON-RPC válido.", "resposta_invalida") from e
        if resp.get("error"):
            raise IntegracaoErro(f"Servidor MCP: {resp['error'].get('message', 'erro')}", "indisponivel")
        return resp.get("result") or {}

    def _iniciar(self):
        if self.sessao is not None or self.ferramentas:
            return
        self._rpc("initialize", {"protocolVersion": self.PROTOCOLO, "capabilities": {},
                                 "clientInfo": {"name": "qa-cargas", "version": "0.7.0"}})
        self._rpc("notifications/initialized", None, notificacao=True)
        self.ferramentas = [t.get("name") for t in (self._rpc("tools/list", {}).get("tools") or [])]
        if self.cfg.mcp_ferramenta not in self.ferramentas:
            raise IntegracaoErro(f"Ferramenta {self.cfg.mcp_ferramenta!r} não exposta pelo servidor MCP "
                                 f"(disponíveis: {', '.join(self.ferramentas[:15]) or 'nenhuma'}).", "configuracao")

    def testar(self, ambiente: str) -> dict:
        self._iniciar()
        return {"servidor": "mcp", "ferramentas": self.ferramentas[:30], "ferramenta_usada": self.cfg.mcp_ferramenta}

    def executar(self, ambiente: str, c: Consulta, binds: dict, max_linhas: int) -> list[dict]:
        self._iniciar()
        args = {self.cfg.mcp_argumento_sql: sql_com_literais(c, binds)}
        if self.cfg.mcp_argumento_ambiente:
            args[self.cfg.mcp_argumento_ambiente] = ambiente
        t0 = time.perf_counter()
        r = self._rpc("tools/call", {"name": self.cfg.mcp_ferramenta, "arguments": args})
        if r.get("isError"):
            raise IntegracaoErro("A ferramenta MCP retornou erro na consulta de metadados.", "indisponivel")
        if time.perf_counter() - t0 > self.cfg.timeout_s:
            raise IntegracaoErro("Consulta MCP excedeu o tempo limite.", "indisponivel")
        linhas = r.get("structuredContent")
        if linhas is None:
            texto = "".join(x.get("text", "") for x in r.get("content") or [] if x.get("type") == "text")
            try:
                linhas = json.loads(texto)
            except ValueError as e:
                raise IntegracaoErro("Resultado MCP não está em JSON (configure a ferramenta para devolver linhas em JSON).",
                                     "resposta_invalida") from e
        if isinstance(linhas, dict):
            if "rows" in linhas and "columns" in linhas:
                linhas = [dict(zip(linhas["columns"], x, strict=False)) for x in linhas["rows"]]
            else:
                linhas = linhas.get("rows") or linhas.get("result") or []
        if not isinstance(linhas, list) or any(not isinstance(x, dict) for x in linhas):
            raise IntegracaoErro("Resultado MCP em formato inesperado.", "resposta_invalida")
        return [{str(k).upper(): v for k, v in x.items()} for x in linhas[: max_linhas + 1]]

    def fechar(self):
        self.http.close()


def criar(cfg: ConfigOracle, transporte_http=None):
    if cfg.modo == "simulado":
        return TransporteSimulado()
    from ..escopo import exigir_oracle
    exigir_oracle()                         # fora do escopo: transportes reais (oracledb/MCP) não são criados
    if cfg.transporte == "mcp":
        return TransporteMCP(cfg, transporte_http)
    return TransporteOracledb(cfg)
