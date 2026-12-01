"""Memória das conversas com as pacientes.

Cada telefone tem no máximo uma conversa aberta: em que etapa está e o que ela
precisa lembrar. Conversa parada vence sozinha (6 horas por padrão; a da
pesquisa vale enquanto a pesquisa estiver aberta) — assim um "2" mandado dias
depois não marca um horário por engano.

O conteúdo fica cifrado, porque durante a pesquisa ele guarda as notas.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import config
from .cripto import cifrar, decifrar
from .models import Conversa, Pesquisa, agora_utc
from .telefones import normalizar, variantes
from .tempo import garantir_utc

ETAPAS_DA_PESQUISA = {"pesquisa", "comentario"}


@dataclass
class Estado:
    etapa: str
    dados: dict = field(default_factory=dict)


def _vencida(db: Session, conversa: Conversa, dados: dict) -> bool:
    if conversa.etapa in ETAPAS_DA_PESQUISA:
        pesquisa = db.get(Pesquisa, dados.get("pesquisa_id"))
        return pesquisa is None or pesquisa.respondida_em is not None \
            or garantir_utc(pesquisa.expira_em) < agora_utc()
    limite = timedelta(hours=config.CONVERSA_VALIDADE_HORAS)
    return garantir_utc(conversa.atualizada_em) + limite < agora_utc()


def _linha(db: Session, telefone: str) -> Conversa | None:
    return db.scalar(select(Conversa).where(Conversa.telefone.in_(variantes(telefone))))


def obter(db: Session, telefone: str) -> Estado | None:
    conversa = _linha(db, telefone)
    if conversa is None:
        return None
    try:
        dados = decifrar(conversa.dados)
    except Exception:  # noqa: BLE001 — chave trocada: começa de novo
        dados = None
    if dados is None or _vencida(db, conversa, dados):
        db.delete(conversa)
        db.commit()
        return None
    return Estado(conversa.etapa, dados)


def salvar(db: Session, telefone: str, etapa: str, dados: dict | None = None) -> None:
    conversa = _linha(db, telefone)
    if conversa is None:
        conversa = Conversa(telefone=normalizar(telefone))
        db.add(conversa)
    conversa.etapa = etapa
    conversa.dados = cifrar(dados or {})
    conversa.atualizada_em = agora_utc()
    db.commit()


def encerrar(db: Session, telefone: str) -> None:
    conversa = _linha(db, telefone)
    if conversa is not None:
        db.delete(conversa)
        db.commit()
