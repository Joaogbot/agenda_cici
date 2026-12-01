"""Planilhas: quem manda em cada coluna, e o que nunca pode aparecer onde."""
from __future__ import annotations

import csv

import pytest

from app import planilhas
from app.pesquisa import enviar_convite, registrar_resposta

from .conftest import criar_paciente


@pytest.fixture
def backend(tmp_path):
    return planilhas.BackendLocal(tmp_path / "planilhas")


def _ler(backend, planilha, aba):
    linhas = backend.ler(planilha, aba)
    return [dict(zip(linhas[0], linha, strict=False)) for linha in linhas[1:]]


def _editar(backend, planilha, aba, codigo, coluna, valor):
    linhas = backend.ler(planilha, aba)
    i = linhas[0].index(coluna)
    for linha in linhas[1:]:
        if linha[0] == codigo:
            linha[i] = valor
    backend.escrever(planilha, aba, linhas)


def test_planilha_de_contatos_nao_tem_nome_real_nem_telefone(db, backend, tmp_path):
    criar_paciente(db, nome="Rosângela Prado", telefone="5511912345678", apelido="Violeta")
    planilhas.sincronizar(db, backend)
    conteudo = (tmp_path / "planilhas" / "contatos - Contatos.csv").read_text(encoding="utf-8")
    assert "Violeta" in conteudo and "P-01" in conteudo
    assert "Rosângela" not in conteudo and "912345678" not in conteudo


def test_caixinha_marcada_na_planilha_chega_no_banco(db, backend):
    p = criar_paciente(db, recebe_avisos=False)
    planilhas.sincronizar(db, backend)
    _editar(backend, planilhas.CONTATOS, planilhas.ABA_CONTATOS, p.codigo, "Recebe avisos", "TRUE")
    planilhas.sincronizar(db, backend)
    db.refresh(p)
    assert p.recebe_avisos is True


def test_valor_em_portugues_tambem_conta(db, backend):
    p = criar_paciente(db)
    planilhas.sincronizar(db, backend)
    _editar(backend, planilhas.CONTATOS, planilhas.ABA_CONTATOS, p.codigo, "Participa da pesquisa", "VERDADEIRO")
    planilhas.sincronizar(db, backend)
    db.refresh(p)
    assert p.participa_pesquisa is True


def test_comando_no_whatsapp_vence_a_planilha_uma_vez(db, backend):
    p = criar_paciente(db, participa_pesquisa=False)
    planilhas.sincronizar(db, backend)

    p.participa_pesquisa = True   # como se viesse de "pesquisa Rosa sim"
    p.ajuste_local = True
    db.commit()
    planilhas.sincronizar(db, backend)

    linha = _ler(backend, planilhas.CONTATOS, planilhas.ABA_CONTATOS)[0]
    assert linha["Participa da pesquisa"] == "TRUE"
    db.refresh(p)
    assert p.ajuste_local is False


def test_frequencia_vem_da_planilha_da_pesquisa(db, backend):
    p = criar_paciente(db)
    planilhas.sincronizar(db, backend)
    _editar(backend, planilhas.PESQUISA, planilhas.ABA_PACIENTES, p.codigo, "Frequência", "quinzenal")
    planilhas.sincronizar(db, backend)
    db.refresh(p)
    assert p.frequencia_pesquisa == "quinzenal"


def test_frequencia_invalida_e_ignorada(db, backend):
    p = criar_paciente(db)
    planilhas.sincronizar(db, backend)
    _editar(backend, planilhas.PESQUISA, planilhas.ABA_PACIENTES, p.codigo, "Frequência", "toda hora")
    planilhas.sincronizar(db, backend)
    db.refresh(p)
    assert p.frequencia_pesquisa == "semanal"


def test_pedir_relatorio_dispara_e_desmarca(db, backend):
    p = criar_paciente(db, nome="Marta Figueiredo")
    planilhas.sincronizar(db, backend)
    _editar(backend, planilhas.PESQUISA, planilhas.ABA_PACIENTES, p.codigo, "Pedir relatório", "TRUE")

    pedidos = []
    resultado = planilhas.sincronizar(db, backend, ao_pedir_relatorio=lambda x: pedidos.append(x.codigo) or True)

    assert pedidos == [p.codigo] and resultado.relatorios == [p.codigo]
    assert _ler(backend, planilhas.PESQUISA, planilhas.ABA_PACIENTES)[0]["Pedir relatório"] == "FALSE"


def test_pedido_que_falhou_continua_marcado(db, backend):
    p = criar_paciente(db)
    planilhas.sincronizar(db, backend)
    _editar(backend, planilhas.PESQUISA, planilhas.ABA_PACIENTES, p.codigo, "Pedir relatório", "TRUE")
    planilhas.sincronizar(db, backend, ao_pedir_relatorio=lambda x: False)
    assert _ler(backend, planilhas.PESQUISA, planilhas.ABA_PACIENTES)[0]["Pedir relatório"] == "TRUE"


def test_respostas_exportadas_uma_vez_so(db, backend, remetente, tmp_path):
    p = criar_paciente(db, nome="Ana Beatriz Nogueira")
    pesquisa = enviar_convite(db, p, remetente)
    registrar_resposta(db, pesquisa, {"felicidade": 3, "ansiedade": 4, "animo": 2, "sono": 3},
                       "semana difícil", remetente)

    assert planilhas.sincronizar(db, backend).respostas_exportadas == 1
    assert planilhas.sincronizar(db, backend).respostas_exportadas == 0

    with (tmp_path / "planilhas" / "pesquisa - Respostas.csv").open(encoding="utf-8") as f:
        linhas = list(csv.DictReader(f))
    assert len(linhas) == 1
    assert linhas[0]["Nome"] == "Ana Beatriz Nogueira"
    assert linhas[0]["Comentário"] == "semana difícil"


def test_falha_da_planilha_fica_registrada_sem_derrubar(db):
    class Quebrado(planilhas.Backend):
        def ler(self, *a):
            raise ConnectionError("google fora")

    criar_paciente(db)
    assert planilhas.sincronizar_com_registro(db, Quebrado()) is None
    assert planilhas.estado.ultimo_erro == "ConnectionError"
