"""Segurança da parte web.

- Login das páginas de administração com cookie assinado (sem token na URL,
  que ficaria gravado no histórico do navegador e nos logs).
- Limite de tentativas: login e marcações.
- Validação dos webhooks: segredo na URL (Evolution) e assinatura HMAC (Meta).
- Cabeçalhos de segurança em todas as respostas.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request
from starlette.middleware.base import BaseHTTPMiddleware

from .config import config

# ---------------------------------------------------------------------------
# Limite de taxa em memória
# ---------------------------------------------------------------------------

class LimitadorTaxa:
    """Janela deslizante simples. Suficiente para um único servidor.

    Vive em memória: reiniciar o processo zera os contadores. Com vários
    servidores, o lugar disto seria o Redis.
    """

    def __init__(self) -> None:
        self._eventos: dict[str, deque[float]] = defaultdict(deque)
        self._trava = threading.Lock()

    def permitir(self, chave: str, limite: int, janela_seg: int) -> bool:
        agora = time.monotonic()
        with self._trava:
            fila = self._eventos[chave]
            while fila and agora - fila[0] > janela_seg:
                fila.popleft()
            if len(fila) >= limite:
                return False
            fila.append(agora)
            return True

    def limpar(self) -> None:
        with self._trava:
            self._eventos.clear()


limitador = LimitadorTaxa()


def ip_do_cliente(request: Request) -> str:
    # Atrás de proxy, rode o uvicorn com --proxy-headers para isto ser o IP real.
    return request.client.host if request.client else "desconhecido"


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------

def senha_confere(tentativa: str) -> bool:
    return secrets.compare_digest(
        hashlib.sha256(tentativa.encode()).digest(),
        hashlib.sha256(config.ADMIN_SENHA.encode()).digest(),
    )


def senha_padrao_em_uso() -> bool:
    return config.ADMIN_SENHA in {"", "troque-esta-senha"}


def exigir_login(request: Request) -> None:
    """Dependência das rotas de administração. Sem login, vai para /entrar."""
    if request.session.get("admin") is True:
        return
    destino = request.url.path
    raise HTTPException(status_code=303, headers={"Location": f"/entrar?proximo={destino}"})


def destino_seguro(proximo: str) -> str:
    """Evita redirecionamento para outro site depois do login."""
    if proximo.startswith("/") and not proximo.startswith("//"):
        return proximo
    return "/painel"


# ---------------------------------------------------------------------------
# Webhooks
# ---------------------------------------------------------------------------

def segredo_webhook_confere(recebido: str) -> bool:
    if not config.WEBHOOK_SEGREDO:
        return False  # sem segredo configurado, o webhook fica fechado
    return secrets.compare_digest(recebido.encode(), config.WEBHOOK_SEGREDO.encode())


def assinatura_meta_confere(corpo: bytes, cabecalho: str | None) -> bool:
    """A Meta assina cada chamada com HMAC-SHA256 do corpo, usando o App Secret."""
    if not config.META_APP_SECRET or not cabecalho or not cabecalho.startswith("sha256="):
        return False
    esperado = hmac.new(config.META_APP_SECRET.encode(), corpo, hashlib.sha256).hexdigest()
    return secrets.compare_digest(esperado, cabecalho.removeprefix("sha256="))


# ---------------------------------------------------------------------------
# Cabeçalhos
# ---------------------------------------------------------------------------

class CabecalhosSeguranca(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        resposta = await call_next(request)
        resposta.headers.setdefault("X-Content-Type-Options", "nosniff")
        resposta.headers.setdefault("X-Frame-Options", "DENY")
        # no-referrer: os links de pesquisa e de cancelamento carregam um token
        # na URL, e ele não pode vazar para sites externos (fontes, por exemplo).
        resposta.headers.setdefault("Referrer-Policy", "no-referrer")
        resposta.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if config.usa_https():
            resposta.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return resposta
