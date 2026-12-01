"""Monitor.

Quem cuida do sistema mora em outra cidade e a profissional não tem como
diagnosticar nada. O sistema reclama sozinho — com o administrador, não com ela.

Perguntas feitas a cada verificação:

1. O sistema responde?
2. O banco responde?
3. Existe pelo menos um horário livre? (o sistema pode estar no ar e inútil)
4. O WhatsApp do assistente está conectado? Na Evolution API o celular dela
   é o aparelho principal: se ele ficar muito tempo sem internet, ou se o
   WhatsApp Business for desconectado, tudo para em silêncio.
5. As planilhas estão sincronizando?

O alerta vai pelo Telegram quando configurado. Pelo WhatsApp não daria: o
problema mais provável é justamente o WhatsApp do assistente ter caído.

Só avisa quando o estado muda — quebrou agora, ou voltou agora.
"""
from __future__ import annotations

import logging
from datetime import timedelta

import httpx
from sqlalchemy import select

from . import planilhas, textos
from .config import config
from .disponibilidade import listar_vagas
from .models import MensagemEnviada, SessionLocal
from .tempo import agora_local
from .whatsapp import Remetente, RemetenteEvolution, obter_remetente

log = logging.getLogger("monitor")

_ultimo_estado: bool | None = None


def alertas_configurados() -> bool:
    return bool((config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID) or config.TELEFONE_ADMIN)


def _checar_whatsapp() -> str | None:
    if config.WHATSAPP_MODO != "evolution":
        return None
    try:
        estado = RemetenteEvolution().estado_conexao()
    except Exception as erro:  # noqa: BLE001
        return f"a Evolution API não respondeu ({type(erro).__name__})"
    if estado != "open":
        return (f"o WhatsApp do assistente está desconectado (estado: {estado}). "
                "Peça para ela abrir o WhatsApp Business no celular")
    return None


def _checar_planilhas() -> str | None:
    if config.PLANILHAS_MODO == "desligado":
        return None
    if planilhas.estado.ultimo_erro:
        return f"as planilhas não estão sincronizando ({planilhas.estado.ultimo_erro})"
    ultima = planilhas.estado.ultima_ok
    limite = timedelta(minutes=config.PLANILHAS_SYNC_MIN * 4)
    if ultima is not None and agora_local() - ultima > limite:
        return f"as planilhas não sincronizam desde {ultima:%d/%m %H:%M}"
    return None


def diagnosticar() -> tuple[bool, list[str]]:
    problemas: list[str] = []

    try:
        resposta = httpx.get(f"{config.MONITOR_URL}/entrar", timeout=15)
        if resposta.status_code != 200:
            problemas.append(f"o sistema respondeu {resposta.status_code}")
    except Exception as erro:  # noqa: BLE001
        problemas.append(f"o sistema não respondeu ({type(erro).__name__})")

    try:
        with SessionLocal() as db:
            db.scalar(select(MensagemEnviada).limit(1))
            if not listar_vagas(db):
                problemas.append("não há nenhum horário livre para marcar")
    except Exception as erro:  # noqa: BLE001
        problemas.append(f"o banco de dados falhou ({type(erro).__name__})")

    for checagem in (_checar_whatsapp, _checar_planilhas):
        problema = checagem()
        if problema:
            problemas.append(problema)

    return (not problemas), problemas


def enviar_alerta(resumo: str, remetente: Remetente | None = None) -> bool:
    if config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID:
        try:
            resposta = httpx.post(
                f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage",
                json={"chat_id": config.TELEGRAM_CHAT_ID, "text": f"Agenda Acolher: {resumo}"},
                timeout=15,
            )
            if resposta.status_code < 400:
                return True
        except httpx.HTTPError:
            pass
        log.error("Alerta pelo Telegram falhou; tentando pelo WhatsApp")

    if config.TELEFONE_ADMIN:
        try:
            (remetente or obter_remetente()).enviar(config.TELEFONE_ADMIN, textos.alerta_admin(resumo))
            return True
        except Exception as erro:  # noqa: BLE001
            log.error("Alerta pelo WhatsApp falhou: %s", type(erro).__name__)
    return False


def verificar(remetente: Remetente | None = None) -> bool:
    """Roda o diagnóstico e avisa só quando o estado muda."""
    global _ultimo_estado

    if not alertas_configurados():
        return True

    tudo_bem, problemas = diagnosticar()
    if tudo_bem == _ultimo_estado:
        return tudo_bem

    primeira_vez = _ultimo_estado is None
    _ultimo_estado = tudo_bem
    if tudo_bem and primeira_vez:
        return True  # não avisa "está tudo bem" na subida do sistema

    quando = agora_local().strftime("%d/%m às %H:%M")
    resumo = (f"voltou ao normal em {quando}." if tudo_bem
              else f"problema em {quando}: " + "; ".join(problemas) + ".")
    log.warning("Monitor: %s", resumo)

    sucesso = enviar_alerta(resumo, remetente)
    with SessionLocal() as db:
        db.add(MensagemEnviada(
            chave=f"alerta:{agora_local():%Y%m%d-%H%M%S}:{'ok' if tudo_bem else 'falha'}",
            destinatario="admin", tipo="alerta_monitor", sucesso=sucesso, detalhe=resumo[:300],
        ))
        db.commit()
    return tudo_bem
