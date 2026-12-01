"""Peças compartilhadas pelos testes.

Cada teste roda num banco SQLite novo, numa pasta temporária, e nada sai para
a internet: o `RemetenteFalso` só anota o que seria enviado.
"""
from __future__ import annotations

import secrets
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import config  # noqa: E402
from app.models import Base, Paciente, RegraDisponibilidade, Sessao  # noqa: E402
from app.seguranca import limitador  # noqa: E402
from app.whatsapp import Mensagem, Remetente  # noqa: E402


class RemetenteFalso(Remetente):
    def __init__(self) -> None:
        self.enviadas: list[dict] = []

    def enviar(self, destino: str, mensagem: Mensagem) -> str:
        self.enviadas.append({
            "destino": destino, "tipo": mensagem.tipo, "texto": mensagem.texto,
            "parametros": list(mensagem.parametros),
            "imagem": str(mensagem.imagem) if mensagem.imagem else None,
        })
        return "falso"

    def para(self, destino: str) -> list[dict]:
        return [m for m in self.enviadas if m["destino"] == destino]


@pytest.fixture(autouse=True)
def _isolar(tmp_path, monkeypatch):
    """Pastas temporárias, sem chave fixa e limites zerados em todo teste."""
    monkeypatch.setattr(config, "OUTBOX_DIR", tmp_path / "outbox")
    monkeypatch.setattr(config, "DADOS_DIR", tmp_path / "dados")
    monkeypatch.setattr(config, "WHATSAPP_MODO", "console")
    monkeypatch.setattr(config, "TELEFONE_PROFISSIONAL", "5511999999999")
    from app import cripto

    monkeypatch.setattr(cripto, "_ARQUIVO_CHAVE", tmp_path / "dados" / ".chave")
    cripto._fernet.cache_clear()
    limitador.limpar()
    yield
    cripto._fernet.cache_clear()


@pytest.fixture
def fabrica(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'teste.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture
def db(fabrica):
    with fabrica() as sessao:
        yield sessao


@pytest.fixture
def agenda(db):
    """Atende todos os dias, das 9h às 18h."""
    for dia in range(7):
        db.add(RegraDisponibilidade(dia_semana=dia, hora_inicio="09:00", hora_fim="18:00"))
    db.commit()
    return db


@pytest.fixture
def remetente():
    return RemetenteFalso()


def criar_paciente(db, nome="Ana Paula Ribeiro", telefone="5511988887777", **extra) -> Paciente:
    p = Paciente(nome=nome, telefone=telefone, **extra)
    db.add(p)
    db.flush()
    p.codigo = p.codigo or f"P-{p.id:02d}"
    db.commit()
    return p


def marcar(db, paciente, inicio_utc) -> Sessao:
    s = Sessao(paciente_id=paciente.id, inicio=inicio_utc,
               fim=inicio_utc + timedelta(minutes=config.DURACAO_SESSAO_MIN),
               token=secrets.token_urlsafe(16))
    db.add(s)
    db.commit()
    db.refresh(s)
    return s
