"""Aviso coletivo.

Ela escreve "aviso: não vou atender na semana do Natal". O sistema não
manda nada ainda: devolve uma prévia com o texto e a lista de quem vai
receber, e espera "confirmar". Envio em massa não tem volta, então a
confirmação é obrigatória e a prévia expira em 30 minutos.

Recebe quem está com "Recebe avisos" marcado na planilha de contatos.

O envio é espaçado (de 5 a 12 segundos entre uma pessoa e outra). Disparar
tudo de uma vez é o comportamento que mais leva número a ser banido na
Evolution API.
"""
from __future__ import annotations

import logging
import random
import threading
import time
from collections.abc import Callable
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from . import textos
from .config import config
from .models import Paciente, Pendencia, agora_utc
from .notificacoes import despachar
from .tempo import garantir_utc
from .whatsapp import Mensagem, Remetente, obter_remetente

log = logging.getLogger("avisos")

VALIDADE_PREVIA = timedelta(minutes=30)
LIMITE_TEXTO = 1000


def destinatarios(db: Session) -> list[Paciente]:
    return db.scalars(
        select(Paciente).where(Paciente.recebe_avisos.is_(True)).order_by(Paciente.id)
    ).all()


def aviso_pendente(db: Session) -> Pendencia | None:
    pendencia = db.scalar(
        select(Pendencia)
        .where(Pendencia.tipo == "aviso", Pendencia.resolvida.is_(False))
        .order_by(Pendencia.id.desc())
    )
    if pendencia is None:
        return None
    if garantir_utc(pendencia.criada_em) + VALIDADE_PREVIA < agora_utc():
        pendencia.resolvida = True
        db.commit()
        return None
    return pendencia


def preparar(db: Session, texto: str) -> str:
    texto = texto.strip()
    if not texto:
        return "Escreva o aviso depois dos dois pontos. Exemplo:\n*aviso: não vou atender dia 24/12*"
    if len(texto) > LIMITE_TEXTO:
        return f"O aviso ficou longo demais ({len(texto)} letras). O limite é {LIMITE_TEXTO}."

    lista = destinatarios(db)
    if not lista:
        return ("Ninguém está marcado para receber avisos ainda.\n\n"
                "Na planilha de contatos, marque a caixinha *Recebe avisos* de quem deve receber.")

    # Uma prévia nova substitui qualquer outra que estivesse esperando.
    for antiga in db.scalars(
        select(Pendencia).where(Pendencia.tipo == "aviso", Pendencia.resolvida.is_(False))
    ).all():
        antiga.resolvida = True
    db.add(Pendencia(tipo="aviso", conteudo=texto))
    db.commit()

    nomes = "\n".join(f"• {p.nome}" for p in lista)
    pessoas = "1 pessoa" if len(lista) == 1 else f"{len(lista)} pessoas"
    return (
        f"*Prévia do aviso* — vai para {pessoas}:\n\n"
        f"{texto}\n\n"
        f"*Quem recebe:*\n{nomes}\n\n"
        "Responda *confirmar* para enviar ou *cancelar* para desistir."
    )


def cancelar(db: Session) -> str:
    pendencia = aviso_pendente(db)
    if pendencia is None:
        return "Não há nenhum aviso esperando confirmação."
    pendencia.resolvida = True
    db.commit()
    return "Pronto, o aviso foi cancelado. Ninguém recebeu nada."


def _enviar_todos(fabrica, pendencia_id: int, remetente: Remetente,
                  pausa: Callable[[], None]) -> tuple[int, int]:
    # Sessão própria: o envio roda numa thread separada da requisição.
    with fabrica() as db:
        pendencia = db.get(Pendencia, pendencia_id)
        lista = destinatarios(db)
        enviados = 0
        for i, paciente in enumerate(lista):
            if i:
                pausa()
            if despachar(db, f"aviso:{pendencia_id}:{paciente.id}", paciente.telefone,
                         textos.aviso(pendencia.conteudo or ""), remetente):
                enviados += 1
        despachar(
            db, f"aviso_fim:{pendencia_id}", config.TELEFONE_PROFISSIONAL,
            Mensagem("resposta", f"Aviso entregue para {enviados} de {len(lista)} pessoas."),
            remetente,
        )
        return enviados, len(lista)


def _pausa_padrao() -> None:
    time.sleep(random.uniform(config.AVISO_PAUSA_MIN, config.AVISO_PAUSA_MAX))


def confirmar(
    db: Session,
    remetente: Remetente | None = None,
    em_segundo_plano: bool = True,
    pausa: Callable[[], None] = _pausa_padrao,
) -> str:
    pendencia = aviso_pendente(db)
    if pendencia is None:
        return "Não há nenhum aviso esperando confirmação. Para mandar um, escreva *aviso:* e o texto."
    pendencia.resolvida = True
    db.commit()

    total = len(destinatarios(db))
    remetente = remetente or obter_remetente()
    fabrica = sessionmaker(bind=db.get_bind(), expire_on_commit=False)
    if em_segundo_plano:
        threading.Thread(
            target=_enviar_todos, args=(fabrica, pendencia.id, remetente, pausa), daemon=True
        ).start()
    else:
        _enviar_todos(fabrica, pendencia.id, remetente, pausa)

    minutos = max(1, round(total * (config.AVISO_PAUSA_MIN + config.AVISO_PAUSA_MAX) / 2 / 60))
    return (f"Enviando para {total} pessoas, com uma pequena pausa entre cada uma "
            f"(uns {minutos} min no total). Te aviso quando terminar.")
