"""Aviso coletivo: prévia, confirmação, só para quem está marcado."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from app import avisos
from app.comandos import interpretar
from app.config import config
from app.models import Pendencia

from .conftest import criar_paciente


def _tres_pacientes(db):
    criar_paciente(db, nome="Ana", telefone="5511900000001", recebe_avisos=True)
    criar_paciente(db, nome="Bia", telefone="5511900000002", recebe_avisos=True)
    criar_paciente(db, nome="Cida", telefone="5511900000003", recebe_avisos=False)


def test_previa_lista_quem_recebe_e_nao_envia_nada(db, remetente):
    _tres_pacientes(db)
    resposta = interpretar(db, "Aviso: Não vou atender na semana do Natal.", remetente)
    assert "Prévia" in resposta.texto
    assert "Ana" in resposta.texto and "Bia" in resposta.texto and "Cida" not in resposta.texto
    assert "Não vou atender na semana do Natal." in resposta.texto  # texto como ela escreveu
    assert remetente.enviadas == []


def test_confirmar_envia_so_para_marcados_e_avisa_o_fim(db, remetente, monkeypatch):
    _tres_pacientes(db)
    interpretar(db, "aviso: Recesso de 24/12 a 02/01.", remetente)
    monkeypatch.setattr(avisos, "_pausa_padrao", lambda: None)
    avisos.confirmar(db, remetente, em_segundo_plano=False, pausa=lambda: None)

    destinos = [m["destino"] for m in remetente.enviadas]
    assert "5511900000001" in destinos and "5511900000002" in destinos
    assert "5511900000003" not in destinos
    fim = remetente.para(config.TELEFONE_PROFISSIONAL)[-1]["texto"]
    assert "2 de 2" in fim


def test_cancelar_descarta_a_previa(db, remetente):
    _tres_pacientes(db)
    interpretar(db, "aviso: teste", remetente)
    assert "cancelado" in interpretar(db, "cancelar", remetente).texto
    assert "Não há nenhum aviso" in interpretar(db, "confirmar", remetente).texto
    assert remetente.enviadas == []


def test_previa_vencida_nao_pode_ser_confirmada(db, remetente):
    _tres_pacientes(db)
    interpretar(db, "aviso: teste", remetente)
    pendencia = db.scalar(select(Pendencia).where(Pendencia.tipo == "aviso"))
    pendencia.criada_em -= timedelta(minutes=31)
    db.commit()
    assert "Não há nenhum aviso" in interpretar(db, "confirmar", remetente).texto


def test_sem_ninguem_marcado_explica_a_planilha(db):
    criar_paciente(db, recebe_avisos=False)
    assert "Recebe avisos" in interpretar(db, "aviso: oi").texto


def test_aviso_vazio_ensina_o_formato(db):
    assert "Exemplo" in interpretar(db, "aviso:").texto
