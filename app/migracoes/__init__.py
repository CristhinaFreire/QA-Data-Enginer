"""Migrações explícitas e versionadas do banco (a partir da 0.6.0).

Regras:
* As tabelas da 0.5.0 continuam sendo criadas por ``create_all`` (baseline, versão de esquema 0).
* Toda mudança posterior é uma migração numerada em ``app/migracoes/sql/NNNN_nome.sql``, aplicada só por
  ``aplicar()`` (``tools/migrar_banco.py --aplicar``) — nunca automaticamente ao subir a aplicação.
* A versão aplicada fica em ``PRAGMA user_version``; o conteúdo esperado é conferido por uma impressão
  digital do esquema (``impressao_esquema``), que detecta qualquer alteração manual nos objetos gerenciados.
* Antes de aplicar ou reverter: backup do arquivo; depois: integridade, chaves estrangeiras, tabelas
  existentes idênticas (estrutura e dados) e consistência das tabelas novas. Falhou? Desfaz.
* Bancos dentro da pasta da 0.5.0 (baseline congelada) são recusados.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

DIR_SQL = Path(__file__).resolve().parent / "sql"
MARCADOR_BASELINE = "qa-cargas_v0.5.0"

TABELAS_BASE = ("projetos", "artefatos", "objetos_tecnicos", "analises", "achados", "regras", "regras_versoes", "descobertas")


@dataclass(frozen=True)
class Migracao:
    versao: int
    nome: str
    tabelas: tuple[str, ...]

    @property
    def arquivo(self) -> Path:
        return DIR_SQL / f"{self.versao:04d}_{self.nome}.sql"

    @property
    def arquivo_reversao(self) -> Path:
        return DIR_SQL / f"{self.versao:04d}_{self.nome}_reverter.sql"

    def sql(self) -> str:
        return self.arquivo.read_text(encoding="utf-8")

    def checksum(self) -> str:
        return hashlib.sha256(self.arquivo.read_bytes()).hexdigest()


MIGRACOES: tuple[Migracao, ...] = (
    Migracao(60, "importacao", ("importacoes", "importacao_itens", "artefato_origens")),
    Migracao(61, "escopo_analise", ("lotes_avulsos", "analise_artefatos")),
    Migracao(62, "fontes_projeto", ("projeto_fontes", "projeto_fonte_eventos")),
    Migracao(63, "qualidade_conformidade", ("qualidade_politicas", "qualidade_avaliacoes", "qualidade_revisoes", "qualidade_pareceres")),
    Migracao(64, "gestao_acessos", ("acesso_autorizacoes", "acesso_autorizacao_eventos")),
)
VERSAO_ATUAL = MIGRACOES[-1].versao
TABELAS_GERENCIADAS = frozenset(t for m in MIGRACOES for t in m.tabelas)


class MigracaoErro(RuntimeError):
    pass


@dataclass
class Relatorio:
    banco: str
    versao_antes: int = 0
    versao_depois: int = 0
    acao: str = "verificar"
    backup: str | None = None
    aplicadas: list[str] = field(default_factory=list)
    pendentes: list[str] = field(default_factory=list)
    problemas: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problemas


# ------------------------------------------------------------------ utilitários
def caminho_sqlite(url: str) -> Path:
    if not url.startswith("sqlite:///"):
        raise MigracaoErro("Migrações automáticas só para SQLite nesta versão; PostgreSQL usará Alembic (ver docs).")
    p = url.replace("sqlite:///", "", 1)
    if not p or p == ":memory:":
        raise MigracaoErro("Banco em memória não é migrável.")
    return Path(p)


def proteger_baseline(caminho: Path) -> None:
    alvo = str(caminho.resolve()).replace("\\", "/").lower()
    if MARCADOR_BASELINE in alvo:
        raise MigracaoErro(f"Recusado: o banco está na pasta da baseline {MARCADOR_BASELINE} (congelada).")


def conectar(caminho: Path) -> sqlite3.Connection:
    if not caminho.is_file():
        raise MigracaoErro(f"Banco não encontrado: {caminho}")
    conn = sqlite3.connect(str(caminho), isolation_level=None, timeout=5)
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def versao_esquema(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def dividir_sql(script: str) -> list[str]:
    """Divide o script em comandos completos (respeita BEGIN...END de gatilhos)."""
    comandos, atual = [], ""
    for linha in script.splitlines(keepends=True):
        if linha.strip().startswith("--") and not atual.strip():
            continue
        atual += linha
        if sqlite3.complete_statement(atual):
            if atual.strip():
                comandos.append(atual.strip())
            atual = ""
    if atual.strip():
        raise MigracaoErro("Script de migração termina com comando incompleto.")
    return comandos


def _norm_sql(sql: str | None) -> str:
    return re.sub(r"\s+", " ", sql or "").strip()


def estado_tabelas(conn: sqlite3.Connection, tabelas=TABELAS_BASE) -> dict:
    """Estrutura (DDL, índices, gatilhos) e hash dos dados de cada tabela existente."""
    out = {}
    for t in tabelas:
        ddl = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone()
        if not ddl:
            continue
        objs = conn.execute("SELECT type, name, sql FROM sqlite_master WHERE tbl_name=? AND type IN ('index','trigger') "
                            "ORDER BY type, name", (t,)).fetchall()
        linhas = conn.execute(f'SELECT * FROM "{t}" ORDER BY 1').fetchall()
        h = hashlib.sha256(json.dumps(linhas, default=str).encode()).hexdigest()
        out[t] = {"ddl": _norm_sql(ddl[0]), "objetos": [(a, b, _norm_sql(c)) for a, b, c in objs], "linhas": len(linhas), "hash": h}
    return out


def impressao_esquema(conn: sqlite3.Connection) -> dict:
    """Impressão digital dos objetos gerenciados pelas migrações (tabelas, índices, gatilhos)."""
    rows = conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_master WHERE tbl_name IN (%s) ORDER BY type, name"
                        % ",".join("?" * len(TABELAS_GERENCIADAS)), tuple(sorted(TABELAS_GERENCIADAS))).fetchall()
    return {f"{t}:{n}": _norm_sql(s) for t, n, _, s in rows if s}


def esquema_esperado(versao: int = VERSAO_ATUAL) -> dict:
    """Aplica as migrações sobre um baseline vazio em memória e devolve a impressão digital resultante."""
    from sqlalchemy import create_engine

    from .. import models  # noqa: F401  (registra os modelos)
    from ..db import Base

    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng, tables=tabelas_baseline(Base.metadata))
    raw = eng.raw_connection()
    try:
        conn = raw.driver_connection
        conn.isolation_level = None
        for m in MIGRACOES:
            if m.versao <= versao:
                for cmd in dividir_sql(m.sql()):
                    conn.execute(cmd)
        return impressao_esquema(conn)
    finally:
        raw.close()
        eng.dispose()


def tabelas_baseline(metadata) -> list:
    """Tabelas criadas por create_all: todas, exceto as gerenciadas por migração."""
    return [t for t in metadata.sorted_tables if t.name not in TABELAS_GERENCIADAS]


def backup(caminho: Path, motivo: str) -> Path:
    destino_dir = caminho.parent / "backups"
    destino_dir.mkdir(parents=True, exist_ok=True)
    destino = destino_dir / f"{caminho.stem}_{motivo}_{datetime.now():%Y%m%d_%H%M%S_%f}.db"
    src = sqlite3.connect(f"file:{caminho.as_posix()}?mode=ro", uri=True)
    dst = sqlite3.connect(str(destino))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    chk = sqlite3.connect(str(destino))
    try:
        if chk.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise MigracaoErro("Backup gerado não passou no integrity_check.")
    finally:
        chk.close()
    return destino


def restaurar(backup_path: Path, caminho: Path) -> None:
    src = sqlite3.connect(str(backup_path))
    dst = sqlite3.connect(str(caminho))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


# ------------------------------------------------------------------ consistência das tabelas novas
CONSULTAS_CONSISTENCIA = {
    "origem com projeto diferente do artefato":
        "SELECT o.id FROM artefato_origens o JOIN artefatos a ON a.id = o.artefato_id WHERE a.projeto_id <> o.projeto_id",
    "versão anterior de outra identidade ou fora de sequência":
        "SELECT o.id FROM artefato_origens o JOIN artefato_origens p ON p.id = o.versao_anterior_id "
        "WHERE p.projeto_id <> o.projeto_id OR p.fonte <> o.fonte OR p.chave_origem <> o.chave_origem "
        "OR p.numero_versao <> o.numero_versao - 1",
    "versão 1 com anterior":
        "SELECT id FROM artefato_origens WHERE numero_versao = 1 AND versao_anterior_id IS NOT NULL",
    "ciclo na cadeia de versões":
        "WITH RECURSIVE cadeia(inicio, atual, passos) AS ("
        " SELECT id, versao_anterior_id, 1 FROM artefato_origens WHERE versao_anterior_id IS NOT NULL"
        " UNION ALL SELECT c.inicio, o.versao_anterior_id, c.passos + 1 FROM cadeia c"
        " JOIN artefato_origens o ON o.id = c.atual WHERE o.versao_anterior_id IS NOT NULL AND c.passos < 100000)"
        " SELECT DISTINCT inicio FROM cadeia WHERE atual = inicio",
    "item com artefato de outro projeto":
        "SELECT it.id FROM importacao_itens it JOIN importacoes i ON i.id = it.importacao_id "
        "JOIN artefatos a ON a.id = it.artefato_id WHERE a.projeto_id IS NOT i.projeto_id",
    "origem de sessão de outro projeto":
        "SELECT o.id FROM artefato_origens o JOIN importacoes i ON i.id = o.importacao_id WHERE i.projeto_id IS NOT o.projeto_id",
    "importação confirmada sem projeto e com origens":
        "SELECT i.id FROM importacoes i WHERE i.estado = 'confirmada' AND i.projeto_id IS NULL "
        "AND EXISTS (SELECT 1 FROM artefato_origens o WHERE o.importacao_id = i.id)",
}


def consistencia(conn: sqlite3.Connection) -> list[str]:
    if versao_esquema(conn) < 60:
        return []
    problemas = []
    for nome, sql in CONSULTAS_CONSISTENCIA.items():
        ids = [r[0] for r in conn.execute(sql).fetchall()]
        if ids:
            problemas.append(f"{nome}: ids {ids[:20]}")
    return problemas


# ------------------------------------------------------------------ operações
def verificar(url: str) -> Relatorio:
    caminho = caminho_sqlite(url)
    conn = conectar(caminho)
    try:
        v = versao_esquema(conn)
        rel = Relatorio(banco=str(caminho), versao_antes=v, versao_depois=v)
        rel.pendentes = [f"{m.versao:04d}_{m.nome}" for m in MIGRACOES if m.versao > v]
        if v > VERSAO_ATUAL:
            rel.problemas.append(f"Versão de esquema {v} é mais nova que a desta aplicação ({VERSAO_ATUAL}).")
        elif v > 0:
            if impressao_esquema(conn) != esquema_esperado(v):
                rel.problemas.append("Esquema dos objetos gerenciados difere do esperado para a versão "
                                     f"{v} (alteração manual?).")
            rel.problemas += consistencia(conn)
        else:
            existentes = [t for t in TABELAS_GERENCIADAS
                          if conn.execute("SELECT 1 FROM sqlite_master WHERE name=?", (t,)).fetchone()]
            if existentes:
                rel.problemas.append(f"Tabelas gerenciadas existem sem versão registrada: {sorted(existentes)}")
        return rel
    finally:
        conn.close()


def aplicar(url: str, *, _falhar_apos_comando: int | None = None, _falhar_pos_commit: bool = False) -> Relatorio:
    """Aplica as migrações pendentes. Os parâmetros com _ simulam falhas (só testes)."""
    caminho = caminho_sqlite(url)
    proteger_baseline(caminho)
    pre = verificar(url)
    if pre.problemas:
        raise MigracaoErro("Banco não está apto: " + "; ".join(pre.problemas))
    rel = Relatorio(banco=str(caminho), versao_antes=pre.versao_antes, acao="aplicar")
    pendentes = [m for m in MIGRACOES if m.versao > pre.versao_antes]
    if not pendentes:
        rel.versao_depois = pre.versao_antes
        return rel
    bkp = backup(caminho, f"antes_v{pendentes[-1].versao}")
    rel.backup = str(bkp)
    conn = conectar(caminho)
    try:
        antes = estado_tabelas(conn)
        conn.execute("BEGIN IMMEDIATE")
        try:
            n = 0
            for m in pendentes:
                for cmd in dividir_sql(m.sql()):
                    conn.execute(cmd)
                    n += 1
                    if _falhar_apos_comando is not None and n >= _falhar_apos_comando:
                        raise MigracaoErro("Falha simulada durante a migração.")
                conn.execute(f"PRAGMA user_version = {int(m.versao)}")
                rel.aplicadas.append(f"{m.versao:04d}_{m.nome} (sha256 {m.checksum()[:12]})")
            _validar_pos(conn, antes, pendentes[-1].versao)
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        if _falhar_pos_commit or conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            conn.close()
            restaurar(bkp, caminho)
            raise MigracaoErro("Verificação após gravar falhou; banco restaurado do backup.")
        rel.versao_depois = versao_esquema(conn)
        _registrar_log(caminho, rel)
        return rel
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _validar_pos(conn: sqlite3.Connection, antes: dict, versao: int) -> None:
    if conn.execute("PRAGMA foreign_key_check").fetchall():
        raise MigracaoErro("foreign_key_check encontrou violações.")
    if estado_tabelas(conn) != antes:
        raise MigracaoErro("Tabelas existentes mudaram durante a migração.")
    if impressao_esquema(conn) != esquema_esperado(versao):
        raise MigracaoErro("Esquema resultante difere do esperado.")
    if consistencia(conn):
        raise MigracaoErro("Consistência das tabelas novas falhou.")


def bloqueios_reversao(conn: sqlite3.Connection, raiz_storage: Path | None = None) -> list[str]:
    """Motivos que impedem reverter a 0060 sem perder rastreabilidade de importações já confirmadas."""
    if versao_esquema(conn) < 60:
        return []
    motivos = []
    n_conf = conn.execute("SELECT COUNT(*) FROM importacoes WHERE estado = 'confirmada'").fetchone()[0]
    n_orig = conn.execute("SELECT COUNT(*) FROM artefato_origens").fetchone()[0]
    if n_conf:
        motivos.append(f"{n_conf} importação(ões) confirmada(s)")
    if n_orig:
        motivos.append(f"{n_orig} origem(ns) de artefato registrada(s)")
    if raiz_storage is not None and any((raiz_storage / "_importacoes").glob("*/confirmacao.json")):
        motivos.append("confirmação inacabada pendente de reconciliação")
    if versao_esquema(conn) >= 61:  # 0061: o histórico de escopo das análises não pode ser perdido
        n_lotes = conn.execute("SELECT COUNT(*) FROM lotes_avulsos").fetchone()[0]
        n_escopo = conn.execute("SELECT COUNT(DISTINCT analise_id) FROM analise_artefatos").fetchone()[0]
        if n_lotes:
            motivos.append(f"{n_lotes} agrupamento(s) de análise avulsa")
        if n_escopo:
            motivos.append(f"{n_escopo} análise(s) com escopo registrado")
    if versao_esquema(conn) >= 62:  # 0062: o histórico dos vínculos de fontes não pode ser perdido
        n_fontes = conn.execute("SELECT COUNT(*) FROM projeto_fontes").fetchone()[0]
        if n_fontes:
            motivos.append(f"{n_fontes} vínculo(s) de fonte registrado(s)")
    if versao_esquema(conn) >= 63:  # 0063: políticas, avaliações, revisões e pareceres não podem ser perdidos
        for tabela, rotulo in (("qualidade_politicas", "política(s) do Quality Gate"), ("qualidade_avaliacoes", "avaliação(ões) de qualidade"),
                               ("qualidade_revisoes", "revisão(ões) humana(s)"), ("qualidade_pareceres", "parecer(es) emitido(s)")):
            n = conn.execute(f"SELECT COUNT(*) FROM {tabela}").fetchone()[0]
            if n:
                motivos.append(f"{n} {rotulo}")
    if versao_esquema(conn) >= 64:  # 0064: a política de acesso e o histórico administrativo não podem ser perdidos
        for tabela, rotulo in (("acesso_autorizacoes", "autorização(ões) individual(is) de acesso"), ("acesso_autorizacao_eventos", "evento(s) administrativo(s) de acesso")):
            n = conn.execute(f"SELECT COUNT(*) FROM {tabela}").fetchone()[0]
            if n:
                motivos.append(f"{n} {rotulo}")
    return motivos


def reverter(url: str, *, raiz_storage: Path | None = None) -> Relatorio:
    """Reverte todas as migrações (volta ao esquema da baseline). RECUSA se houver importação confirmada, origem
    registrada, agrupamento avulso ou escopo de análise registrado (não há opção de forçar)."""
    caminho = caminho_sqlite(url)
    proteger_baseline(caminho)
    conn = conectar(caminho)
    try:
        v = versao_esquema(conn)
        rel = Relatorio(banco=str(caminho), versao_antes=v, acao="reverter")
        if v < 60:
            rel.versao_depois = v
            return rel
        motivos = bloqueios_reversao(conn, raiz_storage)
        if motivos:
            raise MigracaoErro("Reversão recusada para não perder importações confirmadas nem o histórico das análises: " + "; ".join(motivos)
                               + ". Exclua os projetos importados pela aplicação ou restaure um backup manualmente.")
        antes = estado_tabelas(conn)
    finally:
        conn.close()
    bkp = backup(caminho, "antes_reverter_v60")
    rel.backup = str(bkp)
    conn = conectar(caminho)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            if bloqueios_reversao(conn, raiz_storage):  # reconfere dentro da transação (concorrência)
                raise MigracaoErro("Reversão recusada: surgiram importações confirmadas.")
            for m in reversed([m for m in MIGRACOES if m.versao <= v]):  # da mais nova para a mais antiga
                for cmd in dividir_sql(m.arquivo_reversao.read_text(encoding="utf-8")):
                    conn.execute(cmd)
            conn.execute("PRAGMA user_version = 0")
            if estado_tabelas(conn) != antes:
                raise MigracaoErro("Tabelas existentes mudaram durante a reversão.")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        rel.versao_depois = versao_esquema(conn)
        _registrar_log(caminho, rel)
        return rel
    finally:
        conn.close()


def _registrar_log(caminho: Path, rel: Relatorio) -> None:
    log = caminho.parent / "backups" / "migracoes.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"quando": datetime.now().isoformat(timespec="seconds"), "acao": rel.acao,
                            "versao_antes": rel.versao_antes, "versao_depois": rel.versao_depois,
                            "aplicadas": rel.aplicadas, "backup": rel.backup}, ensure_ascii=False) + "\n")
