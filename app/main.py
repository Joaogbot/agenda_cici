"""Aplicação web.

  /entrar, /painel, /config      administração com login (rotas/admin.py)

A paciente não usa nenhuma página: tudo acontece na conversa do WhatsApp.
  /webhook/...                   mensagens que chegam no WhatsApp (rotas/webhooks.py)
"""
from __future__ import annotations

import logging
import secrets
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.middleware.sessions import SessionMiddleware

from .config import config
from .models import criar_tabelas
from .rotas import admin, webhooks
from .seguranca import CabecalhosSeguranca, senha_padrao_em_uso

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(name)s  %(message)s")
log = logging.getLogger("app")


@asynccontextmanager
async def ciclo_de_vida(_app: FastAPI):
    criar_tabelas()
    if senha_padrao_em_uso():
        log.warning("ADMIN_SENHA ainda é a padrão. Troque no .env antes de colocar no ar.")
    if config.WHATSAPP_MODO == "evolution" and not config.WEBHOOK_SEGREDO:
        log.warning("WEBHOOK_SEGREDO vazio: o webhook da Evolution vai recusar tudo.")

    from .agendador import criar_agendador

    agendador = criar_agendador()
    agendador.start()
    log.info("Sistema no ar em %s (WhatsApp: %s)", config.BASE_URL, config.WHATSAPP_MODO)
    try:
        yield
    finally:
        agendador.shutdown(wait=False)


def criar_app(com_agendador: bool = True) -> FastAPI:
    app = FastAPI(
        title="Agenda Acolher",
        docs_url=None, redoc_url=None, openapi_url=None,
        lifespan=ciclo_de_vida if com_agendador else None,
    )
    app.add_middleware(CabecalhosSeguranca)
    app.add_middleware(
        SessionMiddleware,
        secret_key=config.SECRET_KEY or secrets.token_urlsafe(32),
        session_cookie="acolher_sessao",
        max_age=60 * 60 * 12,
        same_site="lax",       # bloqueia o cookie em POST vindo de outro site
        https_only=config.usa_https(),
    )
    app.include_router(admin.rotas)
    app.include_router(admin.protegidas)
    app.include_router(webhooks.rotas)
    return app


app = criar_app()
