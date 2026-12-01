"""Webhooks: as mensagens que chegam no número do assistente.

Evolution API:  POST /webhook/evolution/<WEBHOOK_SEGREDO>
    A Evolution não assina as chamadas, então a autenticação é a parte
    secreta da URL. Sem ela, qualquer pessoa poderia mandar um POST dizendo
    ser a profissional e disparar comandos — inclusive o aviso coletivo.
    Responde 404 (e não 403) para não confirmar que o caminho existe.

Cloud API da Meta: POST /webhook/meta
    A Meta assina o corpo com HMAC-SHA256 (cabeçalho X-Hub-Signature-256).
"""
from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from ..config import config
from ..conversa import mensagens_evolution, mensagens_meta, processar
from ..seguranca import assinatura_meta_confere, segredo_webhook_confere
from ..web import obter_db
from ..whatsapp import obter_remetente

log = logging.getLogger("webhooks")
rotas = APIRouter()


def _processar_todas(db: Session, mensagens: list[tuple[str, str]]) -> None:
    if not mensagens:
        return
    remetente = obter_remetente()
    for numero, texto in mensagens:
        try:
            processar(db, numero, texto, remetente)
        except Exception as erro:  # noqa: BLE001 — uma mensagem ruim não derruba as outras
            db.rollback()
            log.exception("Falha ao processar mensagem: %s", type(erro).__name__)


@rotas.post("/webhook/evolution/{segredo}")
async def webhook_evolution(segredo: str, request: Request, db: Session = Depends(obter_db)):
    if not segredo_webhook_confere(segredo):
        raise HTTPException(404)
    try:
        corpo = await request.json()
    except ValueError:
        return {"ok": True}
    instancia = corpo.get("instance")
    if isinstance(instancia, str) and instancia != config.EVOLUTION_INSTANCIA:
        return {"ok": True}
    _processar_todas(db, mensagens_evolution(corpo))
    return {"ok": True}


@rotas.get("/webhook/meta")
def verificar_meta(request: Request):
    params = request.query_params
    if config.META_VERIFY_TOKEN and params.get("hub.verify_token") == config.META_VERIFY_TOKEN:
        return PlainTextResponse(params.get("hub.challenge", ""))
    raise HTTPException(403)


@rotas.post("/webhook/meta")
async def webhook_meta(request: Request, db: Session = Depends(obter_db)):
    corpo_bruto = await request.body()
    if not assinatura_meta_confere(corpo_bruto, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(403)
    try:
        corpo = json.loads(corpo_bruto)
    except ValueError:
        return {"ok": True}
    _processar_todas(db, mensagens_meta(corpo))
    return {"ok": True}
