"""Comandos dela no WhatsApp.

Os comandos são a interface inteira dela, e ela mora longe. Se um comando
entender errado, ninguém está do lado para consertar — os casos de texto torto
importam tanto quanto os felizes.
"""
from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.comandos import interpretar
from app.config import config
from app.disponibilidade import listar_vagas
from app.models import Bloqueio, Paciente, Pendencia
from app.tempo import agora_local

from .conftest import criar_paciente, marcar


@pytest.mark.parametrize("escrito", ["agenda", "AGENDA", "me manda a agenda", "quero ver a semana"])
def test_agenda_em_varias_formas(agenda, escrito):
    assert interpretar(agenda, escrito).imagem is not None


def test_link_e_a_mensagem_para_encaminhar(agenda, monkeypatch):
    monkeypatch.setattr(config, "TELEFONE_ASSISTENTE", "5511977776666")
    texto = interpretar(agenda, "manda o link").texto
    assert "oi" in texto and "(11) 97777-6666" in texto
    assert "wa.me/5511977776666" in texto


def test_texto_incompreensivel_nao_age(agenda):
    resposta = interpretar(agenda, "kkkk bom dia filho")
    assert "Não entendi" in resposta.texto
    assert agenda.scalar(select(Bloqueio)) is None


def test_folga_e_desfazer(agenda):
    alvo = agora_local().date() + timedelta(days=10)
    resposta = interpretar(agenda, f"folga {alvo:%d/%m}")
    assert "voltei" in resposta.texto
    assert agenda.scalar(select(Bloqueio)) is not None
    interpretar(agenda, f"voltei {alvo:%d/%m}")
    assert agenda.scalar(select(Bloqueio)) is None


def test_cancelar_folga_nao_cria_folga(agenda):
    """Bug antigo: 'cancelar folga 12/09' contém 'folga' e criava uma folga."""
    alvo = agora_local().date() + timedelta(days=5)
    interpretar(agenda, f"cancelar folga {alvo:%d/%m}")
    assert agenda.scalar(select(Bloqueio)) is None


def test_folga_em_dia_recente_passado_e_recusada(agenda):
    ontem = agora_local().date() - timedelta(days=1)
    assert "já passou" in interpretar(agenda, f"folga {ontem:%d/%m}").texto
    assert agenda.scalar(select(Bloqueio)) is None


def test_folga_avisa_consulta_ja_marcada(agenda):
    alvo = agora_local().date() + timedelta(days=3)
    vaga = next(v for v in listar_vagas(agenda) if v.inicio.astimezone(config.tz()).date() == alvo)
    marcar(agenda, criar_paciente(agenda, nome="Rosângela Prado"), vaga.inicio)
    texto = interpretar(agenda, f"folga {alvo:%d/%m}").texto
    assert "Rosângela Prado" in texto and "avisar" in texto


# ---------------------------------------------------------------------------
# Apelidos
# ---------------------------------------------------------------------------

def _pergunta_apelido(db, nome="Maria das Graças"):
    p = criar_paciente(db, nome=nome)
    db.add(Pendencia(tipo="apelido", paciente_id=p.id))
    db.commit()
    return p


def test_resposta_curta_vira_apelido(agenda):
    p = _pergunta_apelido(agenda)
    resposta = interpretar(agenda, "Rosa")
    agenda.refresh(p)
    assert p.apelido == "Rosa"
    assert "Rosa" in resposta.texto


@pytest.mark.parametrize("escrito", ["ok", "Obrigada!", "agenda", "bom dia"])
def test_conversa_solta_e_comando_nao_viram_apelido(agenda, escrito):
    p = _pergunta_apelido(agenda)
    interpretar(agenda, escrito)
    agenda.refresh(p)
    assert p.apelido is None


def test_pergunta_vencida_nao_captura_resposta(agenda):
    p = _pergunta_apelido(agenda)
    pendencia = agenda.scalar(select(Pendencia))
    pendencia.criada_em = pendencia.criada_em - timedelta(hours=49)
    agenda.commit()
    interpretar(agenda, "Rosa")
    agenda.refresh(p)
    assert p.apelido is None


def test_apelido_repetido_e_recusado(agenda):
    criar_paciente(agenda, nome="Outra", telefone="5511900001111", apelido="Rosa")
    p = _pergunta_apelido(agenda)
    resposta = interpretar(agenda, "rosa")
    agenda.refresh(p)
    assert p.apelido is None
    assert "Já existe" in resposta.texto


def test_comando_apelido_com_dois_pontos(agenda):
    p = criar_paciente(agenda, nome="Cleide Ramos Souza")
    interpretar(agenda, "apelido Cleide: Lírio")
    agenda.refresh(p)
    assert p.apelido == "Lírio"
    assert p.ajuste_local is True


def test_nome_ambiguo_pergunta_em_vez_de_escolher(agenda):
    criar_paciente(agenda, nome="Ana Souza", telefone="5511900000001")
    criar_paciente(agenda, nome="Ana Lima", telefone="5511900000002")
    resposta = interpretar(agenda, "apelido Ana: Rosa")
    assert "Achei 2" in resposta.texto
    assert all(p.apelido is None for p in agenda.scalars(select(Paciente)).all())


def test_lista_de_pacientes(agenda):
    criar_paciente(agenda, nome="Juliana Teixeira", apelido="Jasmim")
    texto = interpretar(agenda, "pacientes").texto
    assert "Jasmim" in texto and "Juliana Teixeira" in texto and "P-01" in texto


# ---------------------------------------------------------------------------
# Pesquisa
# ---------------------------------------------------------------------------

def test_pesquisa_liga_desliga_e_muda_frequencia(agenda):
    p = criar_paciente(agenda, nome="Marta Figueiredo", apelido="Rosa")
    interpretar(agenda, "pesquisa Rosa sim")
    agenda.refresh(p)
    assert p.participa_pesquisa and p.frequencia_pesquisa == "semanal"

    interpretar(agenda, "pesquisa Rosa quinzenal")
    agenda.refresh(p)
    assert p.frequencia_pesquisa == "quinzenal"

    resposta = interpretar(agenda, "Pesquisa rosa NÃO")
    agenda.refresh(p)
    assert p.participa_pesquisa is False
    assert "desfazer" in resposta.texto


def test_relatorio_sem_respostas_avisa(agenda, remetente):
    criar_paciente(agenda, nome="Marta Figueiredo", apelido="Rosa")
    resposta = interpretar(agenda, "relatório Rosa", remetente)
    assert resposta.texto == ""
    assert "ainda não respondeu" in remetente.enviadas[0]["texto"]


def test_ajuda(agenda):
    assert "aviso:" in interpretar(agenda, "ajuda").texto
