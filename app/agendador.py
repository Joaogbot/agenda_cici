"""Tarefas que rodam sozinhas.

- a cada 5 min: lembretes das consultas (24h e 2h antes)
- 7h, 13h e 20h: a agenda da semana em imagem, mais o link, para ela
- todo dia às 19h: convites da pesquisa de quem está na vez
- a cada 5 min: sincroniza as planilhas e atende pedidos de relatório
- a cada 30 min: o monitor
- 23h30: sessões que passaram sem ninguém mexer viram "falta"
"""
from __future__ import annotations

import logging
from datetime import timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select

from . import planilhas
from .config import config
from .models import Sessao, SessionLocal, StatusSessao
from .monitor import alertas_configurados
from .monitor import verificar as verificar_saude
from .notificacoes import enviar_resumo_agenda, lembrar
from .pesquisa import enviar_pesquisas
from .relatorio import enviar_relatorio
from .tempo import agora_local, para_local

log = logging.getLogger("agendador")

LEMBRETES = {"24h": timedelta(hours=24), "2h": timedelta(hours=2)}
TOLERANCIA = timedelta(minutes=30)


def verificar_lembretes() -> int:
    enviados = 0
    with SessionLocal() as db:
        agora = agora_local()
        proximas = db.scalars(
            select(Sessao)
            .where(Sessao.status.in_([StatusSessao.AGENDADA, StatusSessao.CONFIRMADA]))
            .order_by(Sessao.inicio)
        ).all()
        for sessao in proximas:
            inicio = para_local(sessao.inicio)
            if inicio < agora:
                continue
            faltando = inicio - agora
            for nome, antecedencia in LEMBRETES.items():
                if antecedencia - TOLERANCIA <= faltando <= antecedencia:
                    if lembrar(db, sessao, nome):
                        enviados += 1
    return enviados


def enviar_resumo() -> None:
    with SessionLocal() as db:
        enviar_resumo_agenda(db)


def enviar_convites() -> None:
    with SessionLocal() as db:
        enviar_pesquisas(db)


def sincronizar_planilhas() -> None:
    try:
        backend = planilhas.obter_backend()
    except Exception as erro:  # noqa: BLE001 — credencial errada, por exemplo
        planilhas.estado.ultimo_erro = type(erro).__name__
        log.error("Planilhas indisponíveis: %s", type(erro).__name__)
        return
    if backend is None:
        return
    with SessionLocal() as db:
        planilhas.sincronizar_com_registro(
            db, backend, ao_pedir_relatorio=lambda p: enviar_relatorio(db, p)
        )


def marcar_faltas() -> int:
    alteradas = 0
    with SessionLocal() as db:
        limite = agora_local() - timedelta(hours=2)
        for sessao in db.scalars(
            select(Sessao).where(Sessao.status.in_([StatusSessao.AGENDADA, StatusSessao.CONFIRMADA]))
        ).all():
            if para_local(sessao.fim) < limite:
                sessao.status = StatusSessao.FALTA
                alteradas += 1
        db.commit()
    return alteradas


def criar_agendador() -> BackgroundScheduler:
    agendador = BackgroundScheduler(timezone=config.TIMEZONE)

    agendador.add_job(verificar_lembretes, IntervalTrigger(minutes=5), id="lembretes",
                      replace_existing=True, max_instances=1)
    for hora in config.HORARIOS_RESUMO:
        agendador.add_job(enviar_resumo, CronTrigger(hour=hora, minute=0), id=f"resumo_{hora}h",
                          replace_existing=True, misfire_grace_time=3600)
    agendador.add_job(enviar_convites, CronTrigger(hour=config.PESQUISA_HORA, minute=0),
                      id="pesquisa", replace_existing=True, misfire_grace_time=3600)
    if config.PLANILHAS_MODO != "desligado":
        agendador.add_job(sincronizar_planilhas, IntervalTrigger(minutes=config.PLANILHAS_SYNC_MIN),
                          id="planilhas", replace_existing=True, max_instances=1)
    if alertas_configurados():
        agendador.add_job(verificar_saude, IntervalTrigger(minutes=config.MONITOR_INTERVALO_MIN),
                          id="monitor", replace_existing=True, max_instances=1)
    agendador.add_job(marcar_faltas, CronTrigger(hour=23, minute=30), id="faltas",
                      replace_existing=True)

    log.info(
        "Agendador pronto: resumo às %s, pesquisa às %sh, planilhas %s, monitor %s",
        ", ".join(f"{h}h" for h in config.HORARIOS_RESUMO),
        config.PESQUISA_HORA,
        config.PLANILHAS_MODO,
        "ligado" if alertas_configurados() else "desligado",
    )
    return agendador
