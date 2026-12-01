"""Mensagens que chegam: leitura dos webhooks, nono dígito, paciente confirmando."""
from __future__ import annotations

import httpx
import pytest

from app.config import config
from app.conversa import mensagens_evolution, processar
from app.telefones import mascarar, mesmo_numero, normalizar
from app.whatsapp import Mensagem, RemetenteEvolution

from .conftest import criar_paciente

# ---------------------------------------------------------------------------
# Telefones
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("digitado, esperado", [
    ("(11) 98877-6655", "5511988776655"),
    ("11 98877 6655", "5511988776655"),
    ("+55 11 98877-6655", "5511988776655"),
    ("011988776655", "5511988776655"),
])
def test_normaliza_o_que_a_paciente_digita(digitado, esperado):
    assert normalizar(digitado) == esperado


def test_nono_digito_nao_engana_a_comparacao():
    assert mesmo_numero("5511988776655", "551188776655")
    assert not mesmo_numero("5511988776655", "5511988776656")


def test_mascara():
    assert mascarar("5511988776655") == "••••6655"


# ---------------------------------------------------------------------------
# Leitura do evento da Evolution
# ---------------------------------------------------------------------------

def _evento(chave: dict, mensagem: dict, evento="messages.upsert"):
    return {"event": evento, "instance": "consultorio", "data": {"key": chave, "message": mensagem}}


def test_le_texto_simples_e_texto_estendido():
    a = _evento({"remoteJid": "5511988776655@s.whatsapp.net"}, {"conversation": "agenda"})
    b = _evento({"remoteJid": "5511988776655@s.whatsapp.net"}, {"extendedTextMessage": {"text": "link"}})
    assert mensagens_evolution(a) == [("5511988776655", "agenda")]
    assert mensagens_evolution(b) == [("5511988776655", "link")]


def test_identificador_lid_usa_o_numero_alternativo():
    evento = _evento({"remoteJid": "123456789@lid", "remoteJidAlt": "5511988776655@s.whatsapp.net"},
                     {"conversation": "oi"})
    assert mensagens_evolution(evento) == [("5511988776655", "oi")]


@pytest.mark.parametrize("chave", [
    {"remoteJid": "5511988776655@s.whatsapp.net", "fromMe": True},   # o próprio bot
    {"remoteJid": "120363000000@g.us"},                               # grupo
    {"remoteJid": "status@broadcast"},                                # status
])
def test_ignora_o_que_nao_e_conversa_individual(chave):
    assert mensagens_evolution(_evento(chave, {"conversation": "x"})) == []


def test_ignora_outros_eventos():
    assert mensagens_evolution(_evento({"remoteJid": "5511@s.whatsapp.net"}, {}, "connection.update")) == []


# ---------------------------------------------------------------------------
# Quem manda
# ---------------------------------------------------------------------------

def test_profissional_sem_nono_digito_ainda_e_reconhecida(agenda, remetente, monkeypatch):
    monkeypatch.setattr(config, "TELEFONE_PROFISSIONAL", "5511999998888")
    processar(agenda, "551199998888", "ajuda", remetente)
    assert "aviso:" in remetente.enviadas[0]["texto"]


def test_paciente_nao_consegue_dar_comando(agenda, remetente):
    criar_paciente(agenda, telefone="5511988776655")
    processar(agenda, "5511988776655", "aviso: tudo cancelado", remetente)
    destinos = {m["destino"] for m in remetente.enviadas}
    assert config.TELEFONE_PROFISSIONAL not in destinos  # nenhum aviso coletivo saiu


# ---------------------------------------------------------------------------
# Envio pela Evolution (sem rede: transporte simulado)
# ---------------------------------------------------------------------------

def test_formato_dos_envios_para_evolution(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "EVOLUTION_API_KEY", "chave")
    monkeypatch.setattr(config, "EVOLUTION_URL", "http://evolution:8080")
    pedidos = []

    def responder(request: httpx.Request) -> httpx.Response:
        pedidos.append(request)
        return httpx.Response(201, json={"key": {"id": "ABC123"}})

    cliente = httpx.Client(transport=httpx.MockTransport(responder), headers={"apikey": "chave"})
    remetente = RemetenteEvolution(cliente)

    assert remetente.enviar("(11) 98877-6655", Mensagem("resposta", "olá")) == "ABC123"
    imagem = tmp_path / "a.jpg"
    imagem.write_bytes(b"\xff\xd8\xff fake")
    remetente.enviar("5511988776655", Mensagem("agenda", "Sua semana", imagem=imagem))

    texto, midia = pedidos
    assert texto.url.path == "/message/sendText/consultorio"
    assert texto.headers["apikey"] == "chave"
    import json as _json

    assert _json.loads(texto.content) == {"number": "5511988776655", "text": "olá", "linkPreview": True}
    corpo = _json.loads(midia.content)
    assert midia.url.path == "/message/sendMedia/consultorio"
    assert corpo["mediatype"] == "image" and corpo["media"].startswith("data:image/jpeg;base64,")


def test_erro_da_evolution_nao_vaza_numero(monkeypatch):
    monkeypatch.setattr(config, "EVOLUTION_API_KEY", "chave")
    cliente = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(400, text='{"error":"number 5511988776655 not exists"}')))
    from app.whatsapp import EnvioFalhou

    with pytest.raises(EnvioFalhou) as erro:
        RemetenteEvolution(cliente).enviar("5511988776655", Mensagem("resposta", "segredo"))
    assert "5511988776655" not in str(erro.value)
    assert "segredo" not in str(erro.value)
