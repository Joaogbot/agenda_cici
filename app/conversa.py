"""O que fazer com cada mensagem que chega no número do assistente.

- Da profissional: vira comando (`comandos.py`).
- De qualquer outra pessoa: vai para o atendimento (`atendimento.py`), que
  marca, cancela, troca horário, confirma e conduz a pesquisa — tudo na conversa.
"""
from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy.orm import Session

from .atendimento import atender
from .comandos import interpretar
from .config import config
from .telefones import mesmo_numero
from .whatsapp import Remetente

log = logging.getLogger("conversa")


def processar(db: Session, de: str, texto: str, remetente: Remetente) -> None:
    if mesmo_numero(de, config.TELEFONE_PROFISSIONAL):
        resposta = interpretar(db, texto, remetente)
        if resposta.imagem:
            remetente.enviar_imagem(de, Path(resposta.imagem), resposta.texto)
        elif resposta.texto:
            remetente.enviar_texto(de, resposta.texto)
        for extra in resposta.depois:
            remetente.enviar_texto(de, extra)
        return
    atender(db, de, texto, remetente)


# ---------------------------------------------------------------------------
# Leitura dos webhooks
# ---------------------------------------------------------------------------

def _numero_do_jid(jid: str) -> str | None:
    if jid and jid.endswith("@s.whatsapp.net"):
        return jid.split("@", 1)[0].split(":", 1)[0]
    return None


def mensagens_evolution(corpo: dict) -> list[tuple[str, str]]:
    """Extrai (número, texto) do evento messages.upsert da Evolution API.

    O WhatsApp passou a usar identificadores "@lid" no lugar do telefone em
    algumas conversas; nesse caso o número real vem em campos alternativos
    (remoteJidAlt, senderPn). Grupos e status são ignorados.
    """
    evento = str(corpo.get("event", "")).lower().replace("_", ".")
    if evento != "messages.upsert":
        return []

    dados = corpo.get("data")
    if isinstance(dados, dict) and isinstance(dados.get("messages"), list):
        itens = dados["messages"]
    elif isinstance(dados, list):
        itens = dados
    elif isinstance(dados, dict):
        itens = [dados]
    else:
        return []

    saida = []
    for item in itens:
        chave = item.get("key") or {}
        if chave.get("fromMe"):
            continue
        remoto = str(chave.get("remoteJid", ""))
        if remoto.endswith("@g.us") or remoto.startswith("status@"):
            continue
        numero = None
        for candidato in (remoto, chave.get("remoteJidAlt"), chave.get("senderPn"),
                          item.get("senderPn"), chave.get("participantAlt")):
            numero = _numero_do_jid(str(candidato or ""))
            if numero:
                break
        if not numero:
            continue
        msg = item.get("message") or {}
        texto = (
            msg.get("conversation")
            or (msg.get("extendedTextMessage") or {}).get("text")
            or (msg.get("imageMessage") or {}).get("caption")
            or ""
        )
        if texto:
            saida.append((numero, texto))
    return saida


def mensagens_meta(corpo: dict) -> list[tuple[str, str]]:
    try:
        mensagens = corpo["entry"][0]["changes"][0]["value"].get("messages", [])
    except (KeyError, IndexError, TypeError):
        return []
    return [(m.get("from", ""), (m.get("text") or {}).get("body", "")) for m in mensagens
            if (m.get("text") or {}).get("body")]
