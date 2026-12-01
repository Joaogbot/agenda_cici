"""Cálculo dos horários livres.

Parte das janelas fixas de atendimento, corta o que já está marcado, o que
está bloqueado e o que é cedo demais, e devolve a lista que aparece na
lista numerada que o assistente manda no WhatsApp.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import config
from .models import Bloqueio, RegraDisponibilidade, Sessao, StatusSessao
from .tempo import agora_local, garantir_utc


@dataclass
class Vaga:
    inicio: datetime  # sempre em UTC
    fim: datetime

    @property
    def chave(self) -> str:
        return self.inicio.astimezone(UTC).strftime("%Y%m%dT%H%M")


def _hora(texto: str) -> time:
    h, m = texto.split(":")
    return time(int(h), int(m))


def _sobrepoe(a_ini: datetime, a_fim: datetime, b_ini: datetime, b_fim: datetime) -> bool:
    return a_ini < b_fim and b_ini < a_fim


def listar_vagas(db: Session, dias: int | None = None) -> list[Vaga]:
    dias = dias or config.HORIZONTE_DIAS
    tz = config.tz()
    agora = agora_local()
    limite_minimo = agora + timedelta(hours=config.ANTECEDENCIA_MINIMA_HORAS)
    limite_maximo = agora + timedelta(days=dias)

    regras = db.scalars(
        select(RegraDisponibilidade).where(RegraDisponibilidade.ativa.is_(True))
    ).all()
    if not regras:
        return []

    ocupadas = [
        (garantir_utc(s.inicio), garantir_utc(s.fim))
        for s in db.scalars(
            select(Sessao).where(
                Sessao.status.in_([StatusSessao.AGENDADA, StatusSessao.CONFIRMADA])
            )
        ).all()
    ]
    bloqueios = [
        (garantir_utc(b.inicio), garantir_utc(b.fim))
        for b in db.scalars(select(Bloqueio)).all()
    ]

    passo = timedelta(minutes=config.DURACAO_SESSAO_MIN + config.INTERVALO_ENTRE_SESSOES_MIN)
    duracao = timedelta(minutes=config.DURACAO_SESSAO_MIN)

    vagas: list[Vaga] = []
    dia = agora.date()
    for _ in range(dias + 1):
        for regra in regras:
            if regra.dia_semana != dia.weekday():
                continue
            cursor = datetime.combine(dia, _hora(regra.hora_inicio), tzinfo=tz)
            fim_janela = datetime.combine(dia, _hora(regra.hora_fim), tzinfo=tz)
            while cursor + duracao <= fim_janela:
                inicio = cursor.astimezone(UTC)
                fim = (cursor + duracao).astimezone(UTC)
                cursor += passo

                if not (limite_minimo <= inicio.astimezone(tz) <= limite_maximo):
                    continue
                if any(_sobrepoe(inicio, fim, o_i, o_f) for o_i, o_f in ocupadas):
                    continue
                if any(_sobrepoe(inicio, fim, b_i, b_f) for b_i, b_f in bloqueios):
                    continue
                vagas.append(Vaga(inicio=inicio, fim=fim))
        dia += timedelta(days=1)

    vagas.sort(key=lambda v: v.inicio)
    return vagas


def vaga_disponivel(db: Session, inicio_utc: datetime) -> Vaga | None:
    """Revalida no momento de confirmar, para evitar duas pessoas no mesmo horário."""
    alvo = garantir_utc(inicio_utc).replace(second=0, microsecond=0)
    for vaga in listar_vagas(db):
        if vaga.inicio.replace(second=0, microsecond=0) == alvo:
            return vaga
    return None
