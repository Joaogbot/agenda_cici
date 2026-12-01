"""Agenda: vagas, envios idempotentes, imagem e fusos."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.config import config
from app.disponibilidade import listar_vagas, vaga_disponivel
from app.imagem_agenda import gerar_imagem
from app.models import Bloqueio, MensagemEnviada, Pendencia, StatusSessao
from app.notificacoes import avisar_nova_marcacao, despachar, lembrar
from app.tempo import agora_local, garantir_utc
from app.whatsapp import Mensagem

from .conftest import criar_paciente, marcar


def test_sem_regras_nao_ha_vagas(db):
    assert listar_vagas(db) == []


def test_vagas_respeitam_horizonte_e_antecedencia(agenda):
    vagas = listar_vagas(agenda, dias=3)
    assert vagas
    minimo = agora_local() + timedelta(hours=config.ANTECEDENCIA_MINIMA_HORAS)
    maximo = agora_local() + timedelta(days=3, minutes=1)
    for v in vagas:
        assert minimo <= v.inicio.astimezone(config.tz()) <= maximo


def test_horario_marcado_some_e_cancelado_volta(agenda):
    alvo = listar_vagas(agenda)[0]
    sessao = marcar(agenda, criar_paciente(agenda), alvo.inicio)
    assert alvo.chave not in {v.chave for v in listar_vagas(agenda)}

    sessao.status = StatusSessao.CANCELADA
    agenda.commit()
    assert alvo.chave in {v.chave for v in listar_vagas(agenda)}


def test_bloqueio_esconde_horarios(agenda):
    alvo = listar_vagas(agenda)[0]
    agenda.add(Bloqueio(inicio=alvo.inicio - timedelta(minutes=5), fim=alvo.fim + timedelta(minutes=5)))
    agenda.commit()
    assert alvo.chave not in {v.chave for v in listar_vagas(agenda)}


def test_revalidacao_impede_dois_no_mesmo_horario(agenda):
    alvo = listar_vagas(agenda)[0]
    assert vaga_disponivel(agenda, alvo.inicio) is not None
    marcar(agenda, criar_paciente(agenda), alvo.inicio)
    assert vaga_disponivel(agenda, alvo.inicio) is None


def test_vagas_nao_se_sobrepoem(agenda):
    vagas = listar_vagas(agenda, dias=2)
    for anterior, proxima in zip(vagas, vagas[1:], strict=False):
        assert anterior.fim <= proxima.inicio


def test_mensagem_nao_sai_duas_vezes(db, remetente):
    msg = Mensagem("resposta", "oi")
    assert despachar(db, "chave-unica", "5511900000000", msg, remetente) is True
    assert despachar(db, "chave-unica", "5511900000000", msg, remetente) is False
    assert len(remetente.enviadas) == 1


def test_falha_registrada_com_telefone_mascarado(db):
    class Quebrado:
        def enviar(self, destino, mensagem):
            raise RuntimeError(f"recusado para {destino}")

    assert despachar(db, "falha", "5511912345678", Mensagem("resposta", "x"), Quebrado()) is False
    registro = db.scalar(select(MensagemEnviada).where(MensagemEnviada.chave == "falha"))
    assert registro.sucesso is False
    assert "5511912345678" not in (registro.detalhe or "")
    assert registro.destinatario == "••••5678"


def test_nova_marcacao_avisa_e_pergunta_apelido(agenda, remetente):
    paciente = criar_paciente(agenda, nome="Marta Figueiredo")
    sessao = marcar(agenda, paciente, listar_vagas(agenda)[0].inicio)

    avisar_nova_marcacao(agenda, sessao, remetente)

    para_ela = remetente.para(config.TELEFONE_PROFISSIONAL)
    assert "Marta Figueiredo" in para_ela[0]["texto"]
    assert "apelido" in para_ela[1]["texto"]
    assert agenda.scalar(select(Pendencia).where(Pendencia.tipo == "apelido")) is not None


def test_paciente_com_apelido_nao_e_perguntada(agenda, remetente):
    paciente = criar_paciente(agenda, apelido="Rosa")
    sessao = marcar(agenda, paciente, listar_vagas(agenda)[0].inicio)
    avisar_nova_marcacao(agenda, sessao, remetente)
    assert len(remetente.enviadas) == 1


def test_lembretes_24h_e_2h_independentes(agenda, remetente):
    sessao = marcar(agenda, criar_paciente(agenda), listar_vagas(agenda)[0].inicio)
    assert lembrar(agenda, sessao, "24h", remetente) is True
    assert lembrar(agenda, sessao, "24h", remetente) is False
    assert lembrar(agenda, sessao, "2h", remetente) is True
    assert "confirmo" in remetente.enviadas[0]["texto"]


def test_imagem_gerada_com_agenda_vazia(agenda, tmp_path):
    caminho = gerar_imagem(agenda, tmp_path / "vazia.jpg")
    assert caminho.stat().st_size > 1000


def test_imagem_anonima_usa_apelido(agenda, tmp_path, monkeypatch):
    """A versão do painel do administrador não pode desenhar o nome real."""
    desenhados = []
    from PIL import ImageDraw

    original = ImageDraw.ImageDraw.text

    def espiar(self, xy, texto, *a, **k):
        desenhados.append(str(texto))
        return original(self, xy, texto, *a, **k)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", espiar)
    paciente = criar_paciente(agenda, nome="Rosângela Prado", apelido="Violeta")
    marcar(agenda, paciente, listar_vagas(agenda, dias=6)[0].inicio)

    gerar_imagem(agenda, tmp_path / "anonima.jpg", anonima=True)
    assert "Violeta" in desenhados
    assert not any("Rosângela" in t for t in desenhados)


def test_data_ingenua_vira_utc_e_fuso_converte():
    assert garantir_utc(datetime(2026, 8, 4, 18, 0)).tzinfo == UTC
    assert garantir_utc(datetime(2026, 8, 4, 15, 0, tzinfo=config.tz())).hour == 18
