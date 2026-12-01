"""Atendimento da paciente, inteiro pela conversa do WhatsApp.

Muitas pacientes são idosas. Por isso não há link, página ou formulário: o
assistente pergunta uma coisa por vez e a resposta é sempre um número ou uma
palavra que a própria mensagem indica.

Como uma marcação começa:

- a paciente escreve para o assistente ("oi", "quero marcar"), ou
- a profissional manda "marcar Maria 11988887777" e o assistente escreve
  primeiro para a paciente, já com os horários.

O que a paciente pode fazer: marcar, ver a consulta, trocar o horário,
cancelar, confirmar o lembrete e responder a pesquisa de humor.

Mensagem que não se encaixa em nada fica sem resposta automática: a
profissional vê a conversa no WhatsApp Business e responde se quiser.
"""
from __future__ import annotations

import logging
import re
import secrets
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import conversas, textos
from .config import config
from .disponibilidade import Vaga, listar_vagas, vaga_disponivel
from .models import Paciente, Sessao, StatusSessao, agora_utc
from .notificacoes import avisar_nova_marcacao, despachar
from .pacientes import garantir_codigo, normalizar_texto, por_telefone
from .seguranca import limitador
from .telefones import normalizar
from .tempo import DIAS_SEMANA, MESES, formatar_completo, formatar_hora, garantir_utc, para_local
from .whatsapp import Remetente

log = logging.getLogger("atendimento")

POR_DIA = 2  # no máximo dois horários de cada dia por mensagem, para mostrar mais dias

SAUDACOES = {"oi", "ola", "oie", "bom dia", "boa tarde", "boa noite", "menu", "ajuda", "inicio", "comecar"}
QUER_MARCAR = ("marcar", "agendar", "consulta", "horario", "atendimento")
QUER_CANCELAR = ("cancelar", "desmarcar", "nao vou poder", "nao posso ir", "nao vou conseguir")
QUER_TROCAR = ("trocar", "remarcar", "mudar o horario", "mudar horario", "outro horario")
QUER_VER = ("minha consulta", "quando e", "que horas", "que dia", "ver consulta")
CONFIRMA = {"confirmo", "confirmado", "confirmada", "confirmar", "estarei la", "vou sim", "pode confirmar"}
SIM = {"1", "sim", "s", "pode", "quero", "aceito", "claro", "ok"}
NAO = {"2", "nao", "n", "nao quero", "nao obrigada", "nao obrigado"}
PARAR = {"parar", "pare", "agora nao", "depois", "nao quero responder", "sair"}


def _texto(mensagem: str) -> str:
    return normalizar_texto(mensagem).strip(" .!?")


def _numero(texto: str) -> int | None:
    achado = re.search(r"\b(\d{1,2})\b", texto)
    return int(achado.group(1)) if achado else None


def _contem(texto: str, trechos) -> bool:
    return any(t in texto for t in trechos)


# ---------------------------------------------------------------------------
# Sessões da paciente
# ---------------------------------------------------------------------------

def proximas_sessoes(db: Session, paciente: Paciente) -> list[Sessao]:
    agora = agora_utc()
    return [
        s for s in db.scalars(
            select(Sessao)
            .where(Sessao.paciente_id == paciente.id,
                   Sessao.status.in_([StatusSessao.AGENDADA, StatusSessao.CONFIRMADA]))
            .order_by(Sessao.inicio)
        ).all()
        if garantir_utc(s.inicio) > agora
    ]


# ---------------------------------------------------------------------------
# Oferecer horários
# ---------------------------------------------------------------------------

def _rotulo_dia(vaga: Vaga) -> str:
    local = para_local(vaga.inicio)
    return f"{DIAS_SEMANA[local.weekday()]}, {local.day} de {MESES[local.month - 1]}"


def _selecionar(vagas: list[Vaga], depois: datetime | None) -> tuple[list[Vaga], bool]:
    """Até HORARIOS_POR_MENSAGEM horários, no máximo dois por dia."""
    escolhidas: list[Vaga] = []
    por_dia: dict[str, int] = {}
    restantes = [v for v in vagas if depois is None or v.inicio > depois]
    for vaga in restantes:
        dia = para_local(vaga.inicio).strftime("%Y-%m-%d")
        if por_dia.get(dia, 0) >= POR_DIA:
            continue
        escolhidas.append(vaga)
        por_dia[dia] = por_dia.get(dia, 0) + 1
        if len(escolhidas) >= config.HORARIOS_POR_MENSAGEM:
            break
    tem_mais = bool(escolhidas) and any(v.inicio > escolhidas[-1].inicio for v in restantes)
    return escolhidas, tem_mais


def oferecer_horarios(db: Session, telefone: str, remetente: Remetente, abertura: str = "",
                      dados: dict | None = None, depois: datetime | None = None,
                      avisar_sem_horarios: bool = True) -> bool:
    """Manda a lista numerada e guarda na conversa quais horários foram oferecidos.
    Devolve False quando não há horário nenhum."""
    dados = dict(dados or {})
    escolhidas, tem_mais = _selecionar(listar_vagas(db), depois)
    if not escolhidas:
        if depois is not None:  # acabou a lista: volta para o começo
            return oferecer_horarios(db, telefone, remetente, abertura, dados, None, avisar_sem_horarios)
        if avisar_sem_horarios:
            remetente.enviar(telefone, textos.sem_horarios())
        conversas.encerrar(db, telefone)
        return False

    blocos: list[tuple[str, list[tuple[int, str]]]] = []
    for n, vaga in enumerate(escolhidas, start=1):
        dia = _rotulo_dia(vaga)
        if not blocos or blocos[-1][0] != dia:
            blocos.append((dia, []))
        blocos[-1][1].append((n, formatar_hora(vaga.inicio)))

    dados["vagas"] = [v.chave for v in escolhidas]
    dados["depois"] = escolhidas[-1].inicio.isoformat() if tem_mais else None
    conversas.salvar(db, telefone, "horario", dados)
    remetente.enviar(telefone, textos.lista_horarios(abertura, blocos, tem_mais))
    return True


def _marcar(db: Session, telefone: str, chave: str, dados: dict, remetente: Remetente) -> None:
    inicio = datetime.strptime(chave, "%Y%m%dT%H%M").replace(tzinfo=agora_utc().tzinfo)
    vaga = vaga_disponivel(db, inicio)
    if vaga is None:
        remetente.enviar(telefone, textos.horario_ocupado())
        oferecer_horarios(db, telefone, remetente, dados=dados)
        return

    paciente = por_telefone(db, telefone)
    nova = paciente is None
    if nova:
        paciente = Paciente(nome=dados.get("nome") or "Sem nome", telefone=normalizar(telefone), primeira_vez=True)
        db.add(paciente)
        db.flush()
        garantir_codigo(db, paciente)

    antiga = db.get(Sessao, dados["trocar"]) if dados.get("trocar") else None
    sessao = Sessao(paciente_id=paciente.id, inicio=vaga.inicio, fim=vaga.fim,
                    token=secrets.token_urlsafe(16), origem=dados.get("origem", "whatsapp"))
    db.add(sessao)
    if antiga is not None:
        antiga.status = StatusSessao.CANCELADA
    db.commit()
    db.refresh(sessao)

    quando = formatar_completo(sessao.inicio)
    remetente.enviar(telefone, textos.marcado(quando))
    if antiga is not None:
        despachar(db, f"remarcacao:{sessao.id}", config.TELEFONE_PROFISSIONAL,
                  textos.remarcacao(paciente.nome, formatar_completo(antiga.inicio), quando), remetente)
    else:
        avisar_nova_marcacao(db, sessao, remetente)

    if nova or not paciente.aceita_avisos and dados.get("perguntar_avisos", nova):
        conversas.salvar(db, telefone, "avisos", {})
        remetente.enviar(telefone, textos.pergunta_avisos())
    else:
        conversas.encerrar(db, telefone)


# ---------------------------------------------------------------------------
# Começar uma marcação
# ---------------------------------------------------------------------------

def iniciar_marcacao(db: Session, telefone: str, paciente: Paciente | None, remetente: Remetente,
                     abertura: str = "", origem: str = "whatsapp") -> None:
    if paciente is None:
        conversas.salvar(db, telefone, "nome", {"origem": origem})
        remetente.enviar(telefone, textos.boas_vindas())
        return
    futuras = proximas_sessoes(db, paciente)
    if len(futuras) >= config.MARCACOES_ATIVAS_POR_TELEFONE:
        remetente.enviar(telefone, textos.ja_tem_consultas(formatar_completo(futuras[0].inicio)))
        conversas.encerrar(db, telefone)
        return
    oferecer_horarios(db, telefone, remetente, abertura, {"origem": origem})


def marcar_pela_profissional(db: Session, paciente: Paciente, remetente: Remetente) -> bool:
    """Comando "marcar Maria 11988887777": o assistente escreve primeiro."""
    abertura = textos.convite_da_profissional(paciente.primeiro_nome)
    return oferecer_horarios(db, paciente.telefone, remetente, abertura,
                             {"origem": "profissional", "perguntar_avisos": not paciente.aceita_avisos},
                             avisar_sem_horarios=False)


# ---------------------------------------------------------------------------
# Cada etapa
# ---------------------------------------------------------------------------

def _etapa_nome(db, telefone, mensagem, dados, remetente) -> None:
    nome = " ".join(re.sub(r"[^\w\s'\-]", " ", mensagem).split())[:120]
    if len(nome) < 3 or not re.search(r"[A-Za-zÀ-ÿ]{2}", nome) or _numero(nome) is not None:
        remetente.enviar(telefone, textos.nome_invalido())
        return
    nome = " ".join(p.capitalize() if p.islower() or p.isupper() else p for p in nome.split())
    oferecer_horarios(db, telefone, remetente, f"Obrigada, {nome.split()[0]}. Estes são os próximos horários:",
                      {**dados, "nome": nome})


def _etapa_horario(db, telefone, texto, dados, remetente) -> None:
    vagas = dados.get("vagas", [])
    numero = _numero(texto)
    if numero == 0:
        depois = datetime.fromisoformat(dados["depois"]) if dados.get("depois") else None
        oferecer_horarios(db, telefone, remetente, dados=dados, depois=depois or datetime.max.replace(
            tzinfo=agora_utc().tzinfo))
        return
    if numero is not None and 1 <= numero <= len(vagas):
        _marcar(db, telefone, vagas[numero - 1], dados, remetente)
        return
    if texto in NAO or _contem(texto, ("nenhum", "nao posso", "nao da", "desisto")):
        conversas.encerrar(db, telefone)
        remetente.enviar(telefone, textos.desistiu())
        return
    remetente.enviar(telefone, textos.escolha_invalida(len(vagas)))


def _etapa_avisos(db, telefone, texto, remetente) -> None:
    if texto not in SIM and texto not in NAO:
        remetente.enviar(telefone, textos.responda_1_ou_2())
        return
    aceitou = texto in SIM
    paciente = por_telefone(db, telefone)
    if paciente is not None:
        paciente.aceita_avisos = aceitou
        paciente.recebe_avisos = aceitou
        paciente.ajuste_local = True
        db.commit()
    conversas.encerrar(db, telefone)
    remetente.enviar(telefone, textos.avisos_respondido(aceitou))


def _etapa_cancelar(db, telefone, texto, dados, remetente) -> None:
    if texto not in SIM and texto not in NAO:
        remetente.enviar(telefone, textos.responda_1_ou_2())
        return
    conversas.encerrar(db, telefone)
    sessao = db.get(Sessao, dados.get("sessao"))
    if texto in NAO or sessao is None:
        remetente.enviar(telefone, textos.mantida())
        return
    sessao.status = StatusSessao.CANCELADA
    db.commit()
    quando = formatar_completo(sessao.inicio)
    remetente.enviar(telefone, textos.cancelado(quando))
    despachar(db, f"cancelamento:{sessao.id}", config.TELEFONE_PROFISSIONAL,
              textos.cancelamento(sessao.paciente.nome, quando), remetente)


def _etapa_menu(db, telefone, texto, paciente, remetente) -> bool:
    numero = _numero(texto)
    acoes = {1: "marcar", 2: "ver", 3: "trocar", 4: "cancelar"}
    if numero not in acoes:
        return False
    conversas.encerrar(db, telefone)
    _executar(db, telefone, acoes[numero], paciente, remetente)
    return True


def _executar(db, telefone, acao: str, paciente: Paciente | None, remetente: Remetente) -> None:
    if acao == "marcar":
        iniciar_marcacao(db, telefone, paciente, remetente)
        return
    futuras = proximas_sessoes(db, paciente) if paciente else []
    if acao == "ver":
        remetente.enviar(telefone, textos.sua_consulta(formatar_completo(futuras[0].inicio) if futuras else None))
    elif acao == "cancelar":
        if not futuras:
            remetente.enviar(telefone, textos.sua_consulta(None))
            return
        conversas.salvar(db, telefone, "cancelar", {"sessao": futuras[0].id})
        remetente.enviar(telefone, textos.confirmar_cancelamento(formatar_completo(futuras[0].inicio)))
    elif acao == "trocar":
        if not futuras:
            iniciar_marcacao(db, telefone, paciente, remetente)
            return
        oferecer_horarios(db, telefone, remetente,
                          f"Sua consulta atual é {formatar_completo(futuras[0].inicio)}. "
                          "Escolha o novo horário:", {"trocar": futuras[0].id, "origem": "remarcacao"})


def _confirmar_lembrete(db, telefone, paciente, remetente) -> bool:
    futuras = proximas_sessoes(db, paciente)
    if not futuras or garantir_utc(futuras[0].inicio) - agora_utc() > timedelta(hours=72):
        return False
    futuras[0].status = StatusSessao.CONFIRMADA
    db.commit()
    remetente.enviar(telefone, textos.confirmacao_lembrete(formatar_completo(futuras[0].inicio)))
    return True


# ---------------------------------------------------------------------------
# Entrada
# ---------------------------------------------------------------------------

def _intencao(texto: str) -> str | None:
    if _contem(texto, QUER_CANCELAR):
        return "cancelar"
    if _contem(texto, QUER_TROCAR):
        return "trocar"
    if _contem(texto, QUER_VER):
        return "ver"
    if _contem(texto, QUER_MARCAR):
        return "marcar"
    return None


def atender(db: Session, telefone: str, mensagem: str, remetente: Remetente) -> None:
    """Uma mensagem de quem não é a profissional."""
    from .pesquisa import responder_na_conversa

    texto = _texto(mensagem)
    paciente = por_telefone(db, telefone)
    estado = conversas.obter(db, telefone)

    if estado is not None:
        if estado.etapa in conversas.ETAPAS_DA_PESQUISA:
            intencao = _intencao(texto)
            if intencao and _numero(texto) is None:  # "cancelar" no meio da pesquisa
                _executar(db, telefone, intencao, paciente, remetente)
                return
            if texto in PARAR:
                conversas.encerrar(db, telefone)
                remetente.enviar(telefone, textos.pesquisa_interrompida())
                return
            responder_na_conversa(db, telefone, mensagem, estado, remetente)
            return
        if estado.etapa == "nome":
            _etapa_nome(db, telefone, mensagem, estado.dados, remetente)
            return
        if estado.etapa == "horario":
            _etapa_horario(db, telefone, texto, estado.dados, remetente)
            return
        if estado.etapa == "avisos":
            _etapa_avisos(db, telefone, texto, remetente)
            return
        if estado.etapa == "cancelar":
            _etapa_cancelar(db, telefone, texto, estado.dados, remetente)
            return
        if estado.etapa == "menu" and _etapa_menu(db, telefone, texto, paciente, remetente):
            return

    if paciente is None:
        # Número novo: quer marcar. Limites contra quem tenta lotar a agenda.
        if not (limitador.permitir("novos_contatos", config.NOVOS_CONTATOS_POR_HORA, 3600)
                and limitador.permitir(f"novo:{normalizar(telefone)}", 3, 3600)):
            log.warning("Limite de novos contatos atingido")
            return
        iniciar_marcacao(db, telefone, None, remetente)
        return

    if texto in CONFIRMA or texto.startswith("confirm") or texto in {"sim", "ok"}:
        if _confirmar_lembrete(db, telefone, paciente, remetente):
            return

    intencao = _intencao(texto)
    if intencao:
        _executar(db, telefone, intencao, paciente, remetente)
        return

    if texto in SAUDACOES or any(texto.startswith(s) for s in SAUDACOES):
        conversas.salvar(db, telefone, "menu", {})
        remetente.enviar(telefone, textos.menu(paciente.primeiro_nome))
        return
    # Qualquer outra coisa: sem resposta automática. Ela lê no WhatsApp Business.

