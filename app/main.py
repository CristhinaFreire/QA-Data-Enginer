"""Ponto de entrada da aplicação FastAPI."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import analises, governanca, importacoes, projetos, qualidade, regras, sistema, busca_local
from .config import BASE_DIR, get_settings
from .db import SessionLocal, create_schema
from .rules.service import semear_catalogo
from .seguranca import configuracao as configuracao_acesso
from .seguranca.camada import CamadaDeAcesso

log = logging.getLogger("qa_cargas")

WEB_DIR = BASE_DIR / "web"


@asynccontextmanager
async def lifespan(_: FastAPI):
    create_schema()
    with SessionLocal() as db:
        semear_catalogo(db)
    # 0.6.0: a migração NUNCA roda aqui (é explícita: tools/migrar_banco.py). Se o banco já estiver migrado,
    # a reconciliação corrige o armazenamento após interrupções e expira sessões antigas.
    try:
        from .importacao.servico import reconciliar
        with SessionLocal() as db:
            r = reconciliar(db)
            if r["diarios"] or r["arquivos_removidos"] or r["temporarios_removidos"] or r["expiradas"]:
                log.warning("Reconciliação da importação: %s", r)
    except Exception:  # noqa: BLE001 — a plataforma sobe mesmo se a reconciliação falhar
        log.exception("Falha na reconciliação da importação (a importação ficará indisponível até correção).")
    yield


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title=s.app_nome, version=s.app_versao, lifespan=lifespan,
                  description="QA local de engenharia de dados com análise determinística e busca somente-leitura.")
    # governanca: consulta somente leitura (só GET), desligada por padrão (GOVERNANCA_MODO).
    for r in (projetos.router, regras.router, analises.router, sistema.router, importacoes.router, qualidade.router,
              governanca.router, busca_local.router):
        app.include_router(r, prefix="/api")
    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        # A página inicial é sempre revalidada: sem isso o navegador a reaproveita por horas (cache heurístico) e continua
        # carregando os scripts da versão anterior depois de uma atualização. Os scripts têm ?v= e podem ficar em cache.
        return FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-cache"})

    # A proteção é aplicada ao mesmo objeto exportado pelo servidor portátil e pelo
    # comando de desenvolvimento. No modo local padrão, a camada permanece inerte;
    # quando ACESSO_MODO está ligado, nenhum caminho alternativo fica sem proteção.
    return CamadaDeAcesso(app) if configuracao_acesso.ligado() else app


app = create_app()
