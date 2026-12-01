"""Pesquisa de humor: quando envia, como grava, quando avisa, relatório."""
from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.config import config
from app.models import Pesquisa, RespostaPesquisa
from app.pesquisa import avaliar, enviar_convite, enviar_pesquisas, registrar_resposta
from app.relatorio import enviar_relatorio, respostas_de, resumo_texto

from .conftest import criar_paciente

BOM = {"felicidade": 4, "ansiedade": 2, "animo": 4, "sono": 4}


def test_so_quem_participa_recebe(db, remetente):
    criar_paciente(db, nome="Ana", telefone="5511900000001", participa_pesquisa=True)
    criar_paciente(db, nome="Bia", telefone="5511900000002", participa_pesquisa=False)
    criar_paciente(db, nome="Cida", telefone="5511900000003", participa_pesquisa=True,
                   frequencia_pesquisa="pausada")
    assert enviar_pesquisas(db, remetente) == 1
    convite, primeira = remetente.enviadas
    assert convite["destino"] == primeira["destino"] == "5511900000001"
    assert "1 a 5" in convite["texto"] and "188" in convite["texto"]
    assert "http" not in convite["texto"]  # nada de link
    assert primeira["texto"].startswith("*1 de 4*")


def test_semanal_espera_oito_dias(db, remetente):
    p = criar_paciente(db, participa_pesquisa=True)
    enviar_pesquisas(db, remetente)
    assert enviar_pesquisas(db, remetente) == 0

    ultima = db.scalar(select(Pesquisa))
    ultima.enviada_em -= timedelta(days=7)
    ultima.expira_em -= timedelta(days=7)  # a conversa da pesquisa anterior venceu
    db.commit()
    assert enviar_pesquisas(db, remetente) == 0  # 7 dias: ainda não

    ultima.enviada_em -= timedelta(days=1)
    db.commit()
    assert enviar_pesquisas(db, remetente) == 1  # 8 dias: dia da semana diferente
    assert p.participa_pesquisa


def test_resposta_fica_cifrada_no_banco(db, remetente):
    p = criar_paciente(db, nome="Marta Figueiredo")
    pesquisa = enviar_convite(db, p, remetente)
    registrar_resposta(db, pesquisa, BOM, "dormi mal por causa do trabalho", remetente)

    linha = db.scalar(select(RespostaPesquisa))
    assert "trabalho" not in linha.dados
    assert "felicidade" not in linha.dados


@pytest.mark.parametrize("valores, comentario, esperado", [
    (BOM, None, None),
    (BOM, "semana boa", "comentario"),
    ({**BOM, "felicidade": 1}, None, "atencao"),
    ({**BOM, "animo": 1}, None, "atencao"),
    ({**BOM, "ansiedade": 5}, None, "atencao"),
    ({**BOM, "sono": 1}, None, None),  # sono ruim sozinho não é alerta
    (BOM, "não aguento mais", "atencao"),
    (BOM, "às vezes penso em sumir de vez", "atencao"),
])
def test_avaliacao_de_alerta(valores, comentario, esperado):
    assert avaliar(valores, comentario) == esperado


def test_alerta_chega_para_ela_com_nome_real(db, remetente):
    p = criar_paciente(db, nome="Marta Figueiredo", apelido="Rosa")
    pesquisa = enviar_convite(db, p, remetente)
    registrar_resposta(db, pesquisa, {**BOM, "felicidade": 1}, None, remetente)
    alerta = remetente.para(config.TELEFONE_PROFISSIONAL)[-1]["texto"]
    assert "Atenção" in alerta and "Marta Figueiredo" in alerta


def test_resposta_comum_nao_incomoda_ela(db, remetente):
    pesquisa = enviar_convite(db, criar_paciente(db), remetente)
    registrar_resposta(db, pesquisa, BOM, None, remetente)
    assert remetente.para(config.TELEFONE_PROFISSIONAL) == []


def test_relatorio_vai_so_para_ela_com_imagem_e_texto(db, remetente):
    p = criar_paciente(db, nome="Ana Beatriz Nogueira", apelido="Rosa")
    for notas in (BOM, {**BOM, "felicidade": 2}, {**BOM, "ansiedade": 4}):
        pesquisa = enviar_convite(db, p, remetente)
        registrar_resposta(db, pesquisa, notas, None, remetente)
    remetente.enviadas.clear()

    assert enviar_relatorio(db, p, remetente) is True
    destinos = {m["destino"] for m in remetente.enviadas}
    assert destinos == {config.TELEFONE_PROFISSIONAL}
    assert remetente.enviadas[0]["imagem"]
    assert "Médias" in remetente.enviadas[1]["texto"]


def test_resumo_descreve_sem_interpretar(db, remetente):
    p = criar_paciente(db, nome="Ana Beatriz Nogueira")
    pesquisa = enviar_convite(db, p, remetente)
    registrar_resposta(db, pesquisa, BOM, "caminhei duas vezes", remetente)
    texto = resumo_texto(p, respostas_de(db, p))
    assert "1 respostas" in texto or "1 resposta" in texto
    assert "caminhei duas vezes" in texto
