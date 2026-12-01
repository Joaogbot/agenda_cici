"""Datas e horas.

Regra da casa: tudo é guardado em UTC e só vira horário de Brasília na hora
de mostrar para alguém. O SQLite não guarda fuso, então toda data que sai do
banco passa por `garantir_utc`.
"""
from __future__ import annotations

from datetime import UTC, datetime

from .config import config

DIAS_SEMANA = [
    "segunda-feira",
    "terça-feira",
    "quarta-feira",
    "quinta-feira",
    "sexta-feira",
    "sábado",
    "domingo",
]

DIAS_CURTOS = ["SEG", "TER", "QUA", "QUI", "SEX", "SÁB", "DOM"]

MESES = [
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
]


def garantir_utc(dt: datetime) -> datetime:
    """Anexa UTC em datas ingênuas vindas do banco."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def para_local(dt: datetime) -> datetime:
    return garantir_utc(dt).astimezone(config.tz())


def agora_local() -> datetime:
    return datetime.now(config.tz())


def formatar_hora(dt: datetime) -> str:
    return para_local(dt).strftime("%H:%M")


def formatar_data(dt: datetime) -> str:
    local = para_local(dt)
    return f"{local.day} de {MESES[local.month - 1]}"


def formatar_dia_semana(dt: datetime) -> str:
    return DIAS_SEMANA[para_local(dt).weekday()]


def formatar_completo(dt: datetime) -> str:
    """Ex.: 'terça-feira, 12 de agosto, às 14:00'."""
    return f"{formatar_dia_semana(dt)}, {formatar_data(dt)}, às {formatar_hora(dt)}"
