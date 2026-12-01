"""Segurança da parte web: login, webhooks, limites e cabeçalhos."""
from __future__ import annotations

import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from app.config import config
from app.disponibilidade import listar_vagas
from app.main import criar_app
from app.web import obter_db

from .conftest import criar_paciente, marcar


@pytest.fixture
def cliente(fabrica, agenda, monkeypatch):
    monkeypatch.setattr(config, "ADMIN_SENHA", "senha-forte-de-teste")
    monkeypatch.setattr(config, "WEBHOOK_SEGREDO", "segredo-de-teste-123")
    monkeypatch.setattr(config, "META_APP_SECRET", "app-secret")
    app = criar_app(com_agendador=False)

    def db_de_teste():
        with fabrica() as sessao:
            yield sessao

    app.dependency_overrides[obter_db] = db_de_teste
    with TestClient(app) as c:
        yield c


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("rota", ["/painel", "/config", "/agenda.jpg"])
def test_administracao_exige_login(cliente, rota):
    resposta = cliente.get(rota, follow_redirects=False)
    assert resposta.status_code == 303
    assert resposta.headers["location"].startswith("/entrar")


def test_token_na_url_nao_abre_mais_nada(cliente):
    assert cliente.get("/painel?token=troque-este-token", follow_redirects=False).status_code == 303


def test_login_errado_e_certo(cliente):
    assert cliente.post("/entrar", data={"senha": "chute"}).status_code == 401
    resposta = cliente.post("/entrar", data={"senha": "senha-forte-de-teste"}, follow_redirects=False)
    assert resposta.status_code == 303
    assert cliente.get("/painel").status_code == 200


def test_login_bloqueia_forca_bruta(cliente):
    for _ in range(5):
        cliente.post("/entrar", data={"senha": "chute"})
    resposta = cliente.post("/entrar", data={"senha": "senha-forte-de-teste"})
    assert resposta.status_code == 429


def test_login_nao_redireciona_para_outro_site(cliente):
    resposta = cliente.post("/entrar", data={"senha": "senha-forte-de-teste", "proximo": "//golpe.com"},
                            follow_redirects=False)
    assert resposta.headers["location"] == "/painel"


def test_painel_mostra_apelido_e_nao_o_nome(cliente, agenda):
    p = criar_paciente(agenda, nome="Rosângela Prado", telefone="5511912340000", apelido="Violeta")
    marcar(agenda, p, listar_vagas(agenda)[0].inicio)
    cliente.post("/entrar", data={"senha": "senha-forte-de-teste"})
    html = cliente.get("/painel").text
    assert "Violeta" in html
    assert "Rosângela" not in html and "912340000" not in html
    assert p.codigo in html


def test_sair_encerra_a_sessao(cliente):
    cliente.post("/entrar", data={"senha": "senha-forte-de-teste"})
    cliente.get("/sair")
    assert cliente.get("/painel", follow_redirects=False).status_code == 303


# ---------------------------------------------------------------------------
# Webhooks
# ---------------------------------------------------------------------------

def _evento(numero: str, texto: str) -> dict:
    return {"event": "messages.upsert", "instance": config.EVOLUTION_INSTANCIA,
            "data": {"key": {"remoteJid": f"{numero}@s.whatsapp.net", "fromMe": False},
                     "message": {"conversation": texto}}}


def test_webhook_sem_segredo_responde_404(cliente):
    resposta = cliente.post("/webhook/evolution/chute", json=_evento(config.TELEFONE_PROFISSIONAL, "pacientes"))
    assert resposta.status_code == 404


def test_webhook_com_segredo_processa_comando(cliente, agenda, tmp_path):
    criar_paciente(agenda, nome="Juliana Teixeira", apelido="Jasmim")
    resposta = cliente.post("/webhook/evolution/segredo-de-teste-123",
                            json=_evento(config.TELEFONE_PROFISSIONAL, "pacientes"))
    assert resposta.status_code == 200
    enviados = [json.loads(f.read_text(encoding="utf-8")) for f in config.OUTBOX_DIR.glob("*.json")]
    assert any("Jasmim" in m["texto"] for m in enviados)


def test_webhook_meta_exige_assinatura(cliente):
    corpo = json.dumps({"entry": []}).encode()
    assert cliente.post("/webhook/meta", content=corpo).status_code == 403
    assinatura = "sha256=" + hmac.new(b"app-secret", corpo, hashlib.sha256).hexdigest()
    resposta = cliente.post("/webhook/meta", content=corpo, headers={"X-Hub-Signature-256": assinatura})
    assert resposta.status_code == 200


# ---------------------------------------------------------------------------
# Cabeçalhos e páginas públicas
# ---------------------------------------------------------------------------

def test_cabecalhos_de_seguranca(cliente):
    cabecalhos = cliente.get("/entrar").headers
    assert cabecalhos["referrer-policy"] == "no-referrer"
    assert cabecalhos["x-frame-options"] == "DENY"


def test_saude_nao_detalha_problemas(cliente):
    corpo = cliente.get("/saude").json()
    assert set(corpo) == {"ok"}


@pytest.mark.parametrize("rota", ["/marcar", "/pesquisa/qualquer", "/marcado/qualquer"])
def test_paciente_nao_tem_pagina_nenhuma(cliente, rota):
    """Tudo da paciente acontece no WhatsApp."""
    assert cliente.get(rota).status_code == 404


def test_documentacao_automatica_desligada(cliente):
    assert cliente.get("/docs").status_code == 404
    assert cliente.get("/openapi.json").status_code == 404
