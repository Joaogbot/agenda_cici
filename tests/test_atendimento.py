"""Atendimento da paciente pela conversa do WhatsApp.

Simula conversas inteiras, mensagem a mensagem, como uma paciente idosa
faria: respostas curtas, números, às vezes fora do esperado.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from app import conversas
from app.comandos import interpretar
from app.config import config
from app.conversa import processar
from app.disponibilidade import listar_vagas
from app.models import Conversa, Paciente, Pesquisa, RespostaPesquisa, Sessao, StatusSessao
from app.pesquisa import enviar_convite, enviar_pesquisas, ler_resposta

from .conftest import criar_paciente, marcar

MARIA = "5511988776655"


def falar(db, remetente, texto, de=MARIA) -> str:
    """Manda uma mensagem e devolve o que o assistente respondeu para quem escreveu."""
    antes = len(remetente.enviadas)
    processar(db, de, texto, remetente)
    return "\n---\n".join(m["texto"] for m in remetente.enviadas[antes:] if m["destino"] == de)


def para_ela(remetente) -> list[str]:
    return [m["texto"] for m in remetente.para(config.TELEFONE_PROFISSIONAL)]


# ---------------------------------------------------------------------------
# Marcação começando pela paciente
# ---------------------------------------------------------------------------

def test_numero_novo_marca_respondendo_nome_e_numero(agenda, remetente):
    assert "nome completo" in falar(agenda, remetente, "Oi, boa tarde")

    lista = falar(agenda, remetente, "maria das graças lima")
    assert "Maria" in lista and "*1*" in lista and "número" in lista
    assert "http" not in lista

    resposta = falar(agenda, remetente, "2")
    assert "Pronto!" in resposta and "marcada" in resposta
    assert "avisos" in resposta  # paciente nova: pergunta sobre avisos

    paciente = agenda.scalar(select(Paciente))
    assert paciente.nome == "Maria Das Graças Lima" or paciente.nome.lower() == "maria das graças lima"
    assert paciente.codigo == "P-01"
    sessao = agenda.scalar(select(Sessao))
    assert sessao.paciente_id == paciente.id and sessao.status == StatusSessao.AGENDADA
    assert any("Nova consulta marcada" in t for t in para_ela(remetente))

    assert "Combinado" in falar(agenda, remetente, "1")
    agenda.refresh(paciente)
    assert paciente.aceita_avisos and paciente.recebe_avisos


def test_horario_escolhido_e_o_que_estava_na_lista(agenda, remetente):
    falar(agenda, remetente, "oi")
    falar(agenda, remetente, "Joana Prado")
    estado = conversas.obter(agenda, MARIA)
    terceiro = estado.dados["vagas"][2]
    falar(agenda, remetente, "quero o 3")
    sessao = agenda.scalar(select(Sessao))
    assert sessao.inicio.strftime("%Y%m%dT%H%M") == terceiro


def test_no_maximo_dois_horarios_por_dia(agenda, remetente):
    falar(agenda, remetente, "oi")
    falar(agenda, remetente, "Joana Prado")
    vagas = conversas.obter(agenda, MARIA).dados["vagas"]
    dias = [v[:8] for v in vagas]
    assert all(dias.count(d) <= 2 for d in dias)
    assert len(vagas) <= config.HORARIOS_POR_MENSAGEM


def test_zero_mostra_outros_horarios(agenda, remetente):
    falar(agenda, remetente, "oi")
    falar(agenda, remetente, "Joana Prado")
    primeira = conversas.obter(agenda, MARIA).dados["vagas"]
    falar(agenda, remetente, "0")
    segunda = conversas.obter(agenda, MARIA).dados["vagas"]
    assert segunda and segunda[0] > primeira[-1]


def test_resposta_fora_da_lista_explica_sem_marcar(agenda, remetente):
    falar(agenda, remetente, "oi")
    falar(agenda, remetente, "Joana Prado")
    assert "número do horário" in falar(agenda, remetente, "pode ser de tarde?")
    assert "número do horário" in falar(agenda, remetente, "99")
    assert agenda.scalar(select(Sessao)) is None


def test_nome_que_nao_e_nome_e_pedido_de_novo(agenda, remetente):
    falar(agenda, remetente, "oi")
    assert "Não entendi o nome" in falar(agenda, remetente, "12")


def test_horario_ocupado_no_meio_do_caminho(agenda, remetente):
    falar(agenda, remetente, "oi")
    falar(agenda, remetente, "Joana Prado")
    chave = conversas.obter(agenda, MARIA).dados["vagas"][0]
    vaga = next(v for v in listar_vagas(agenda) if v.chave == chave)
    marcar(agenda, criar_paciente(agenda, nome="Outra", telefone="5511900000001"), vaga.inicio)

    resposta = falar(agenda, remetente, "1")
    assert "acabou de ser ocupado" in resposta
    assert len(agenda.scalars(select(Sessao)).all()) == 1


def test_desistir_encerra_a_conversa(agenda, remetente):
    falar(agenda, remetente, "oi")
    falar(agenda, remetente, "Joana Prado")
    assert "Tudo bem" in falar(agenda, remetente, "nenhum serve")
    assert conversas.obter(agenda, MARIA) is None


def test_conversa_parada_vence(agenda, remetente):
    falar(agenda, remetente, "oi")
    falar(agenda, remetente, "Joana Prado")
    linha = agenda.scalar(select(Conversa))
    linha.atualizada_em -= timedelta(hours=config.CONVERSA_VALIDADE_HORAS + 1)
    agenda.commit()
    falar(agenda, remetente, "2")  # dias depois: não pode marcar o horário 2
    assert agenda.scalar(select(Sessao)) is None


def test_sem_horarios_livres(db, remetente):
    resposta = falar(db, remetente, "oi") + falar(db, remetente, "Joana Prado")
    assert "não há horários livres" in resposta


def test_limite_de_numeros_novos(agenda, remetente, monkeypatch):
    monkeypatch.setattr(config, "NOVOS_CONTATOS_POR_HORA", 2)
    for i in range(2):
        assert falar(agenda, remetente, "oi", de=f"551190000000{i}")
    assert falar(agenda, remetente, "oi", de="5511900000009") == ""


# ---------------------------------------------------------------------------
# Marcação começando pela profissional
# ---------------------------------------------------------------------------

def test_profissional_manda_os_horarios_para_pessoa_nova(agenda, remetente):
    resposta = interpretar(agenda, "marcar Joana Prado (11) 98877-6655", remetente)
    assert "Mandei os horários para Joana Prado" in resposta.texto

    recebida = remetente.para(MARIA)[0]["texto"]
    assert "Joana" in recebida and config.NOME_PROFISSIONAL in recebida and "*1*" in recebida

    falar(agenda, remetente, "1")
    sessao = agenda.scalar(select(Sessao))
    assert sessao.paciente.nome == "Joana Prado"
    assert sessao.origem == "profissional"


def test_profissional_marca_pelo_apelido(agenda, remetente):
    criar_paciente(agenda, nome="Rosângela Prado", telefone=MARIA, apelido="Violeta", aceita_avisos=True)
    interpretar(agenda, "marcar violeta", remetente)
    assert remetente.para(MARIA)
    resposta = falar(agenda, remetente, "1")
    assert "Pronto!" in resposta and "avisos" not in resposta  # já respondeu antes


def test_marcar_sem_telefone_para_pessoa_desconhecida_explica(agenda):
    assert "WhatsApp" in interpretar(agenda, "marcar Fulana").texto


def test_marcar_sem_horarios_nao_manda_nada(db, remetente):
    resposta = interpretar(db, "marcar Joana 11988776655", remetente)
    assert "Não há nenhum horário livre" in resposta.texto
    assert remetente.para(MARIA) == []  # a pessoa não recebe uma mensagem vazia de sentido


# ---------------------------------------------------------------------------
# Paciente que já tem consulta
# ---------------------------------------------------------------------------

def _maria_com_consulta(db, dias=5):
    p = criar_paciente(db, nome="Maria Lima", telefone=MARIA, aceita_avisos=True)
    vaga = listar_vagas(db, dias=dias)[-1]
    return p, marcar(db, p, vaga.inicio)


def test_oi_mostra_menu_e_numero_escolhe(agenda, remetente):
    _, sessao = _maria_com_consulta(agenda)
    assert "*1* — marcar" in falar(agenda, remetente, "Bom dia!")
    assert "próxima consulta" in falar(agenda, remetente, "2")


def test_cancelar_pede_confirmacao_e_avisa_ela(agenda, remetente):
    _, sessao = _maria_com_consulta(agenda)
    assert "Quer mesmo cancelar" in falar(agenda, remetente, "não vou poder ir")
    agenda.refresh(sessao)
    assert sessao.status == StatusSessao.AGENDADA  # ainda não

    assert "cancelada" in falar(agenda, remetente, "1")
    agenda.refresh(sessao)
    assert sessao.status == StatusSessao.CANCELADA
    assert any("cancelou" in t for t in para_ela(remetente))


def test_cancelar_e_desistir_mantem(agenda, remetente):
    _, sessao = _maria_com_consulta(agenda)
    falar(agenda, remetente, "cancelar")
    assert "continua marcada" in falar(agenda, remetente, "2")
    agenda.refresh(sessao)
    assert sessao.status == StatusSessao.AGENDADA


def test_trocar_horario_cancela_o_antigo_so_depois_de_escolher(agenda, remetente):
    _, antiga = _maria_com_consulta(agenda)
    falar(agenda, remetente, "quero trocar o horário")
    agenda.refresh(antiga)
    assert antiga.status == StatusSessao.AGENDADA

    falar(agenda, remetente, "1")
    agenda.refresh(antiga)
    assert antiga.status == StatusSessao.CANCELADA
    assert len([s for s in agenda.scalars(select(Sessao)).all() if s.status == StatusSessao.AGENDADA]) == 1
    assert any("trocou o horário" in t for t in para_ela(remetente))


def test_confirmo_depois_do_lembrete(agenda, remetente):
    _, sessao = _maria_com_consulta(agenda, dias=2)
    assert "confirmada" in falar(agenda, remetente, "Confirmo")
    agenda.refresh(sessao)
    assert sessao.status == StatusSessao.CONFIRMADA


def test_limite_de_consultas_futuras(agenda, remetente, monkeypatch):
    monkeypatch.setattr(config, "MARCACOES_ATIVAS_POR_TELEFONE", 1)
    _maria_com_consulta(agenda)
    assert "já tem consulta marcada" in falar(agenda, remetente, "quero marcar")


def test_conversa_comum_fica_sem_resposta(agenda, remetente):
    _maria_com_consulta(agenda)
    assert falar(agenda, remetente, "Dra, posso levar minha filha na próxima?") == ""


# ---------------------------------------------------------------------------
# Pesquisa na conversa
# ---------------------------------------------------------------------------

def test_pesquisa_inteira_pela_conversa(agenda, remetente):
    p = criar_paciente(agenda, nome="Marta Figueiredo", telefone=MARIA)
    enviar_convite(agenda, p, remetente)

    assert "*2 de 4*" in falar(agenda, remetente, "4")
    assert "*3 de 4*" in falar(agenda, remetente, "nota 2")
    assert "*4 de 4*" in falar(agenda, remetente, "3")
    assert "contar mais" in falar(agenda, remetente, "4")
    assert "Obrigada" in falar(agenda, remetente, "Dormi melhor essa semana")

    dados = ler_resposta(agenda.scalar(select(RespostaPesquisa)))
    assert dados == {"felicidade": 4, "ansiedade": 2, "animo": 3, "sono": 4,
                     "comentario": "Dormi melhor essa semana"}
    assert agenda.scalar(select(Pesquisa)).respondida_em is not None
    assert conversas.obter(agenda, MARIA) is None


def test_resposta_invalida_na_pesquisa_pede_de_novo(agenda, remetente):
    enviar_convite(agenda, criar_paciente(agenda, telefone=MARIA), remetente)
    assert "1 a 5" in falar(agenda, remetente, "mais ou menos")
    assert "1 a 5" in falar(agenda, remetente, "8")


def test_sem_comentario(agenda, remetente):
    enviar_convite(agenda, criar_paciente(agenda, telefone=MARIA), remetente)
    for nota in "4243":
        falar(agenda, remetente, nota)
    falar(agenda, remetente, "Não")
    assert ler_resposta(agenda.scalar(select(RespostaPesquisa)))["comentario"] is None


def test_nota_baixa_avisa_ela_e_responde_com_cvv(agenda, remetente):
    p = criar_paciente(agenda, nome="Marta Figueiredo", telefone=MARIA)
    enviar_convite(agenda, p, remetente)
    for nota in "1433":
        falar(agenda, remetente, nota)
    final = falar(agenda, remetente, "não")
    assert "188" in final
    assert any("Atenção" in t and "Marta Figueiredo" in t for t in para_ela(remetente))


def test_parar_interrompe_sem_gravar(agenda, remetente):
    enviar_convite(agenda, criar_paciente(agenda, telefone=MARIA), remetente)
    falar(agenda, remetente, "3")
    assert "fica para a próxima" in falar(agenda, remetente, "parar")
    assert agenda.scalar(select(RespostaPesquisa)) is None


def test_cancelar_no_meio_da_pesquisa_vai_para_o_cancelamento(agenda, remetente):
    _maria_com_consulta(agenda)
    p = agenda.scalar(select(Paciente))
    enviar_convite(agenda, p, remetente)
    assert "Quer mesmo cancelar" in falar(agenda, remetente, "preciso cancelar a consulta")


def test_pesquisa_nao_atropela_marcacao_em_andamento(agenda, remetente):
    p = criar_paciente(agenda, telefone=MARIA, participa_pesquisa=True)
    falar(agenda, remetente, "quero marcar")  # conversa de horário aberta
    assert enviar_pesquisas(agenda, remetente) == 0
    assert conversas.obter(agenda, p.telefone).etapa == "horario"


def test_pesquisa_vencida_nao_captura_numero(agenda, remetente):
    _maria_com_consulta(agenda)
    p = agenda.scalar(select(Paciente))
    pesquisa = enviar_convite(agenda, p, remetente)
    pesquisa.expira_em -= timedelta(days=config.PESQUISA_VALIDADE_DIAS + 1)
    agenda.commit()
    falar(agenda, remetente, "4")
    assert agenda.scalar(select(RespostaPesquisa)) is None
