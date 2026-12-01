"""Monitor: avisa só na mudança, e pelo canal que não depende do WhatsApp."""
from __future__ import annotations

import pytest

from app import monitor
from app.config import config

from .conftest import RemetenteFalso


class RespostaOk:
    status_code = 200


@pytest.fixture
def sem_rede(db, monkeypatch):
    monkeypatch.setattr(monitor, "SessionLocal", lambda: db)
    monkeypatch.setattr(monitor.httpx, "get", lambda *a, **k: RespostaOk())
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "")
    monkeypatch.setattr(config, "TELEGRAM_CHAT_ID", "")
    monkeypatch.setattr(config, "TELEFONE_ADMIN", "5511911112222")
    monkeypatch.setattr(config, "PLANILHAS_MODO", "desligado")
    return db


def test_agenda_sem_vaga_e_problema(sem_rede):
    tudo_bem, problemas = monitor.diagnosticar()
    assert not tudo_bem and any("horário livre" in p for p in problemas)


def test_whatsapp_desconectado_e_problema(agenda, sem_rede, monkeypatch):
    monkeypatch.setattr(config, "WHATSAPP_MODO", "evolution")
    monkeypatch.setattr(config, "EVOLUTION_API_KEY", "x")
    monkeypatch.setattr(monitor.RemetenteEvolution, "estado_conexao", lambda self: "close")
    tudo_bem, problemas = monitor.diagnosticar()
    assert not tudo_bem and any("desconectado" in p for p in problemas)


def test_alerta_sai_uma_vez_enquanto_nada_muda(sem_rede, monkeypatch):
    monkeypatch.setattr(monitor, "_ultimo_estado", True)
    remetente = RemetenteFalso()
    for _ in range(3):
        monitor.verificar(remetente)
    assert len(remetente.enviadas) == 1
    assert remetente.enviadas[0]["destino"] == "5511911112222"


def test_avisa_quando_volta(agenda, sem_rede, monkeypatch):
    monkeypatch.setattr(monitor, "_ultimo_estado", False)
    remetente = RemetenteFalso()
    monitor.verificar(remetente)
    assert "normal" in remetente.enviadas[0]["texto"]


def test_telegram_tem_preferencia(sem_rede, monkeypatch):
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setattr(config, "TELEGRAM_CHAT_ID", "999")
    chamadas = []
    monkeypatch.setattr(monitor.httpx, "post", lambda url, **k: chamadas.append((url, k)) or RespostaOk())
    remetente = RemetenteFalso()
    assert monitor.enviar_alerta("teste", remetente) is True
    assert "api.telegram.org" in chamadas[0][0]
    assert remetente.enviadas == []


def test_monitor_desligado_sem_canal(sem_rede, monkeypatch):
    monkeypatch.setattr(config, "TELEFONE_ADMIN", "")
    assert monitor.verificar(RemetenteFalso()) is True
