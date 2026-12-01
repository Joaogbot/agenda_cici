"""Comandos que ela manda pelo WhatsApp.

Ela mora longe, entende pouco de tecnologia e não vai abrir painel nenhum.
O WhatsApp é a interface inteira dela.

Princípios:

1. **Uma palavra basta.** "agenda", "hoje", "link", "pacientes".
2. **Perdoa o jeito de escrever.** Acento, maiúscula e recheio em volta são
   ignorados: "me manda a agenda por favor" funciona igual a "agenda".
3. **Toda ação diz como desfazer.** Ela é a única que pode consertar um erro.
4. **Ação sem volta pede confirmação.** O aviso coletivo mostra uma prévia
   e só sai com "confirmar".
5. **Na dúvida, pergunta.** Nome que serve para duas pacientes não escolhe
   uma ao acaso; texto que não entende não vira ação.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import avisos
from .config import config
from .imagem_agenda import gerar_imagem
from .models import Bloqueio, Paciente, Pendencia, Sessao, StatusSessao, agora_utc
from .pacientes import buscar, definir_apelido, normalizar_texto
from .pesquisa import normalizar_frequencia, rotulo_frequencia
from .tempo import DIAS_SEMANA, MESES, agora_local, formatar_hora, garantir_utc, para_local
from .whatsapp import Remetente

AJUDA = (
    "Pode me escrever a qualquer hora:\n\n"
    "*agenda* — a imagem da sua semana\n"
    "*hoje* / *amanhã* — as consultas do dia\n"
    "*marcar Maria 11988887777* — o assistente manda os horários para a pessoa\n"
    "*link* — a mensagem para encaminhar a quem quer marcar\n"
    "*folga 12/09* — fecha a agenda desse dia\n"
    "*voltei 12/09* — desfaz a folga\n\n"
    "*pacientes* — a lista com apelidos e códigos\n"
    "*apelido Maria: Rosa* — muda o apelido na planilha\n"
    "*aviso: texto* — manda um aviso para quem está marcado\n"
    "*relatório Rosa* — o relatório da pesquisa dessa pessoa\n"
    "*pesquisa Rosa sim* / *não* / *quinzenal* — liga, desliga ou muda a frequência\n\n"
    "*ajuda* — esta lista"
)

# Data sem ano até este tanto de dias no passado é tratada como engano de
# digitação, não como pedido para o ano seguinte.
TOLERANCIA_DATA_PASSADA_DIAS = 60

# A pergunta do apelido vale por este tempo. Depois, uma resposta curta
# qualquer ("ok", "obrigada") não pode virar apelido por engano.
VALIDADE_PERGUNTA_APELIDO = timedelta(hours=48)

PALAVRAS_DE_COMANDO = {
    "agenda", "semana", "hoje", "amanha", "link", "marcar", "folga", "voltei",
    "aviso", "confirmar", "confirmo", "cancelar", "relatorio", "pesquisa",
    "apelido", "pacientes", "contatos", "lista", "ajuda", "menu", "comandos",
}

# Respostas curtas que nunca são apelido.
CONVERSA_SOLTA = {
    "ok", "okay", "sim", "nao", "oi", "ola", "obrigada", "obrigado", "valeu",
    "certo", "beleza", "tudo bem", "bom dia", "boa tarde", "boa noite", "entendi",
    "ta", "ta bom", "combinado", "perfeito", "otimo", "show", "blz",
}


@dataclass
class Resposta:
    """O que responder. Texto vazio = o comando já enviou tudo sozinho."""

    texto: str
    imagem: str | None = None
    depois: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Datas
# ---------------------------------------------------------------------------

def _interpretar_data(texto: str) -> date | None:
    """Aceita 'hoje', 'amanha', '12/09', '12/09/2026' e '12-09'."""
    hoje = agora_local().date()
    if "depois de amanha" in texto:
        return hoje + timedelta(days=2)
    if "amanha" in texto:
        return hoje + timedelta(days=1)
    if "hoje" in texto:
        return hoje

    achado = re.search(r"(\d{1,2})[/\-](\d{1,2})(?:[/\-](\d{2,4}))?", texto)
    if not achado:
        return None

    dia, mes, ano = achado.group(1), achado.group(2), achado.group(3)
    try:
        if ano:
            ano_int = int(ano)
            if ano_int < 100:
                ano_int += 2000
        else:
            ano_int = hoje.year
        data = date(ano_int, int(mes), int(dia))
    except ValueError:
        return None

    # "folga 03/08" escrito no dia 4 é quase certamente um dedo trocado, não um
    # pedido para daqui a doze meses — e não há ninguém do lado dela para notar.
    if not ano and data < hoje:
        if (hoje - data).days <= TOLERANCIA_DATA_PASSADA_DIAS:
            return data  # devolve como está; quem chamou recusa e pergunta
        try:
            data = data.replace(year=hoje.year + 1)
        except ValueError:
            return None
    return data


def _por_extenso(data: date) -> str:
    return f"{DIAS_SEMANA[data.weekday()]}, {data.day} de {MESES[data.month - 1]}"


def _como_escrever(dia: date) -> str:
    if dia.year == agora_local().year:
        return dia.strftime("%d/%m")
    return dia.strftime("%d/%m/%Y")


def _limites_do_dia(dia: date) -> tuple[datetime, datetime]:
    tz = config.tz()
    inicio = datetime.combine(dia, time(0, 0), tzinfo=tz).astimezone(UTC)
    fim = datetime.combine(dia, time(23, 59, 59), tzinfo=tz).astimezone(UTC)
    return inicio, fim


# ---------------------------------------------------------------------------
# Agenda e folgas
# ---------------------------------------------------------------------------

def _sessoes_do_dia(db: Session, dia: date) -> list[Sessao]:
    sessoes = db.scalars(
        select(Sessao)
        .where(Sessao.status.in_([StatusSessao.AGENDADA, StatusSessao.CONFIRMADA]))
        .order_by(Sessao.inicio)
    ).all()
    return [s for s in sessoes if para_local(s.inicio).date() == dia]


def _resumo_do_dia(db: Session, dia: date) -> str:
    sessoes = _sessoes_do_dia(db, dia)
    cabecalho = _por_extenso(dia)
    if not sessoes:
        return f"{cabecalho}\n\nNenhuma consulta marcada."
    linhas = [cabecalho, ""]
    for s in sessoes:
        marca = "✓" if s.status == StatusSessao.CONFIRMADA else "•"
        linhas.append(f"{marca} {formatar_hora(s.inicio)} — {s.paciente.nome}")
    linhas += ["", "✓ confirmou   • aguardando confirmação"]
    return "\n".join(linhas)


def _dar_folga(db: Session, dia: date) -> str:
    """Fecha a agenda do dia. Não mexe em quem já marcou — ela avisa a pessoa."""
    if dia < agora_local().date():
        return (
            f"{_por_extenso(dia)} já passou, então não dá para dar folga nesse dia.\n\n"
            "Se você quis dizer outro dia, é só me escrever de novo. "
            "Para um dia do ano que vem, coloque o ano: *folga 03/08/2027*"
        )
    inicio, fim = _limites_do_dia(dia)
    ja_existe = db.scalar(select(Bloqueio).where(Bloqueio.inicio <= inicio, Bloqueio.fim >= fim))
    if ja_existe is None:
        db.add(Bloqueio(inicio=inicio, fim=fim, motivo="folga pedida no WhatsApp"))
        db.commit()

    texto = f"Pronto. {_por_extenso(dia)} não aparece mais para marcar."
    marcadas = _sessoes_do_dia(db, dia)
    if marcadas:
        nomes = "\n".join(
            f"• {formatar_hora(s.inicio)} — {s.paciente.nome} ({s.paciente.telefone})"
            for s in marcadas
        )
        texto += (
            "\n\nAtenção: já tem consulta marcada nesse dia. "
            f"Elas continuam de pé, você precisa avisar:\n\n{nomes}"
        )
    texto += f"\n\nPara desfazer, escreva: voltei {_como_escrever(dia)}"
    return texto


def _desfazer_folga(db: Session, dia: date) -> str:
    inicio, fim = _limites_do_dia(dia)
    bloqueios = db.scalars(
        select(Bloqueio).where(Bloqueio.inicio <= inicio, Bloqueio.fim >= fim)
    ).all()
    if not bloqueios:
        return f"{_por_extenso(dia)} já estava aberto. Nada mudou."
    for b in bloqueios:
        db.delete(b)
    db.commit()
    return f"Pronto. {_por_extenso(dia)} voltou para a agenda."


# ---------------------------------------------------------------------------
# Pacientes
# ---------------------------------------------------------------------------

def _escolher(db: Session, termo: str, exemplo: str) -> tuple[Paciente | None, str | None]:
    """Devolve a paciente, ou a mensagem explicando por que não achou uma só."""
    achadas = buscar(db, termo)
    if not achadas:
        return None, (f"Não achei ninguém com “{termo.strip()}”.\n\n"
                      "Escreva *pacientes* para ver a lista com apelidos e códigos.")
    if len(achadas) > 1:
        opcoes = "\n".join(f"• {p.codigo} — {p.nome}" + (f" ({p.apelido})" if p.apelido else "")
                           for p in achadas)
        return None, (f"Achei {len(achadas)} pessoas com “{termo.strip()}”:\n\n{opcoes}\n\n"
                      f"Escreva de novo usando o código. Exemplo: *{exemplo} {achadas[0].codigo}*")
    return achadas[0], None


def _lista_pacientes(db: Session) -> str:
    pacientes = db.scalars(select(Paciente).order_by(Paciente.id)).all()
    if not pacientes:
        return "Ainda não há pacientes cadastradas."
    linhas = ["*Suas pacientes*", ""]
    for p in pacientes:
        detalhes = []
        if p.recebe_avisos:
            detalhes.append("recebe avisos")
        if p.participa_pesquisa:
            detalhes.append(f"pesquisa {rotulo_frequencia(p.frequencia_pesquisa)}")
        sufixo = f" — {', '.join(detalhes)}" if detalhes else ""
        apelido = p.apelido or "sem apelido"
        linhas.append(f"{p.codigo} · {apelido} · {p.nome}{sufixo}")
    return "\n".join(linhas)


def _pergunta_apelido_aberta(db: Session) -> Pendencia | None:
    limite = agora_utc() - VALIDADE_PERGUNTA_APELIDO
    for pendencia in db.scalars(
        select(Pendencia)
        .where(Pendencia.tipo == "apelido", Pendencia.resolvida.is_(False))
        .order_by(Pendencia.id)
    ).all():
        if garantir_utc(pendencia.criada_em) >= limite:
            return pendencia
        pendencia.resolvida = True  # venceu: fica com o código
    db.commit()
    return None


def _responder_apelido(db: Session, pendencia: Pendencia, apelido: str) -> str:
    paciente = pendencia.paciente
    erro = definir_apelido(db, paciente, apelido)
    if erro:
        return f"{erro}\n\nResponda com outro apelido para {paciente.nome}."
    pendencia.resolvida = True
    db.commit()
    texto = f"Pronto: {paciente.nome} aparece como *{paciente.apelido}* na planilha."
    proxima = _pergunta_apelido_aberta(db)
    if proxima is not None:
        texto += f"\n\nFalta o apelido de *{proxima.paciente.nome}*. Responda só com o apelido."
    return texto


def _comando_apelido(db: Session, bruto: str) -> str:
    resto = re.sub(r"^\s*apelido\s*", "", bruto, flags=re.I).strip()
    if ":" in resto:
        quem, novo = (parte.strip() for parte in resto.split(":", 1))
    else:
        partes = resto.split(maxsplit=1)
        quem, novo = (partes + ["", ""])[:2]
    if not quem or not novo:
        return "Escreva assim: *apelido Maria Silva: Rosa* ou *apelido P-07 Rosa*"
    paciente, problema = _escolher(db, quem, "apelido")
    if problema:
        return problema
    erro = definir_apelido(db, paciente, novo)
    if erro:
        return erro
    return f"Pronto: {paciente.nome} aparece como *{paciente.apelido}* na planilha."


def _comando_marcar(db: Session, bruto: str, remetente: Remetente | None) -> str:
    """'marcar Maria Silva 11988887777' ou 'marcar Rosa': o assistente escreve
    para a pessoa com os horários. A paciente só precisa responder um número."""
    from .atendimento import marcar_pela_profissional
    from .models import Paciente as _Paciente
    from .pacientes import garantir_codigo, por_telefone
    from .telefones import normalizar
    from .whatsapp import obter_remetente

    resto = re.sub(r"^\s*(marcar|agendar)\s*", "", bruto, flags=re.I).strip()
    instrucao = ("Escreva assim: *marcar Maria Silva 11988887777* (nome e WhatsApp com DDD).\n"
                 "Para quem já é paciente, basta o apelido: *marcar Rosa*")
    if not resto:
        return instrucao

    achado = re.search(r"\+?\(?\d[\d\s().-]{8,}\d", resto)
    if achado:
        telefone = normalizar(achado.group())
        sobra = resto[:achado.start()] + " " + resto[achado.end():]
        nome = " ".join(re.sub(r"[^\w\s'\-]", " ", sobra).split())
        if not 12 <= len(telefone) <= 13:
            return f"O número parece incompleto. {instrucao}"
        paciente = por_telefone(db, telefone)
        if paciente is None:
            if len(nome) < 3:
                return f"Faltou o nome da pessoa. {instrucao}"
            paciente = _Paciente(nome=nome[:120], telefone=telefone, primeira_vez=True)
            db.add(paciente)
            db.flush()
            garantir_codigo(db, paciente)
    else:
        paciente, problema = _escolher(db, resto, "marcar")
        if problema:
            return problema + "\n\nSe for alguém novo, mande também o WhatsApp: *marcar Maria 11988887777*"

    if not marcar_pela_profissional(db, paciente, remetente or obter_remetente()):
        return ("Não há nenhum horário livre na agenda agora, então não mandei nada.\n"
                "Desfaça uma folga (*voltei 12/09*) ou peça para abrirem mais horários.")
    return f"Mandei os horários para {paciente.nome}. Quando a pessoa escolher, eu te aviso aqui."


def _comando_pesquisa(db: Session, texto: str) -> str:
    resto = texto.removeprefix("pesquisa").strip()
    if not resto:
        return "Escreva assim: *pesquisa Rosa sim*, *pesquisa Rosa não* ou *pesquisa Rosa quinzenal*"

    palavras = resto.split()
    ultima = palavras[-1]
    opcao = ultima if ultima in {"sim", "nao", "liga", "ligar", "desliga", "desligar"} \
        else normalizar_frequencia(ultima)
    quem = " ".join(palavras[:-1]) if opcao else resto

    paciente, problema = _escolher(db, quem, "pesquisa")
    if problema:
        return problema

    if opcao is None:
        estado = (f"participa, {rotulo_frequencia(paciente.frequencia_pesquisa)}"
                  if paciente.participa_pesquisa else "não participa")
        return (f"{paciente.nome}: {estado}.\n\n"
                f"Para mudar: *pesquisa {paciente.rotulo} sim*, *não*, *semanal*, *quinzenal* ou *mensal*")

    if opcao in {"nao", "desliga", "desligar"}:
        paciente.participa_pesquisa = False
        texto_ok = f"Pronto: {paciente.nome} não recebe mais a pesquisa."
    else:
        paciente.participa_pesquisa = True
        if opcao in {"sim", "liga", "ligar"}:
            if paciente.frequencia_pesquisa == "pausada":
                paciente.frequencia_pesquisa = "semanal"
        else:
            paciente.frequencia_pesquisa = opcao
        texto_ok = (f"Pronto: {paciente.nome} recebe a pesquisa "
                    f"({rotulo_frequencia(paciente.frequencia_pesquisa)}). "
                    f"O próximo convite sai às {config.PESQUISA_HORA}h.")
    paciente.ajuste_local = True
    db.commit()
    return texto_ok + f"\n\nPara desfazer: *pesquisa {paciente.rotulo} " + \
        ("sim*" if not paciente.participa_pesquisa else "não*")


# ---------------------------------------------------------------------------
# Interpretação
# ---------------------------------------------------------------------------

def _primeira_palavra(texto: str) -> str:
    return texto.split(maxsplit=1)[0] if texto else ""


def interpretar(db: Session, mensagem: str, remetente: Remetente | None = None) -> Resposta:
    """Recebe o texto cru dela e devolve o que responder."""
    bruto = (mensagem or "").strip()
    texto = normalizar_texto(bruto)
    primeira = _primeira_palavra(texto)

    if not texto:
        return Resposta(AJUDA)
    if texto in {"ajuda", "socorro", "?", "comandos", "menu"} or "me ajuda" in texto:
        return Resposta(AJUDA)

    # Aviso coletivo: o texto dela vai como ela escreveu, com acento e tudo.
    if primeira.startswith("aviso"):
        conteudo = re.sub(r"^\s*avisos?\s*:?\s*", "", bruto, count=1, flags=re.I)
        return Resposta(avisos.preparar(db, conteudo))

    if texto in {"confirmar", "confirmo", "confirma", "enviar", "pode enviar", "pode mandar"}:
        return Resposta(avisos.confirmar(db, remetente))

    if texto in {"cancelar", "cancela", "desistir"}:
        return Resposta(avisos.cancelar(db))

    # Resposta à pergunta do apelido de uma paciente nova.
    pendencia = _pergunta_apelido_aberta(db)
    sem_pontuacao = re.sub(r"[^\w\s]", "", texto).strip()
    if (
        pendencia is not None
        and primeira not in PALAVRAS_DE_COMANDO
        and sem_pontuacao not in CONVERSA_SOLTA
        and len(texto.split()) <= 4
        and not re.search(r"\d{1,2}[/\-]\d{1,2}", texto)
    ):
        return Resposta(_responder_apelido(db, pendencia, bruto.strip(" .,!?;:\"'")))

    if primeira == "apelido":
        return Resposta(_comando_apelido(db, bruto))

    if primeira in {"marcar", "agendar"}:
        return Resposta(_comando_marcar(db, bruto, remetente))

    if primeira in {"relatorio", "relatorios"}:
        termo = texto.split(maxsplit=1)[1] if " " in texto else ""
        if not termo:
            return Resposta("De quem? Escreva assim: *relatório Rosa* ou *relatório P-07*")
        paciente, problema = _escolher(db, termo, "relatório")
        if problema:
            return Resposta(problema)
        from .relatorio import enviar_relatorio

        enviar_relatorio(db, paciente, remetente)
        return Resposta("")

    if primeira == "pesquisa":
        return Resposta(_comando_pesquisa(db, texto))

    if texto in {"pacientes", "contatos", "lista", "lista de pacientes", "codigos"}:
        return Resposta(_lista_pacientes(db))

    # Desfazer vem antes de "folga": "cancelar folga 12/09" não pode criar folga.
    if "voltei" in texto or "desfazer folga" in texto or "cancelar folga" in texto:
        dia = _interpretar_data(texto)
        if dia is None:
            return Resposta("Me diga o dia. Exemplo: *voltei 12/09*")
        return Resposta(_desfazer_folga(db, dia))

    if "folga" in texto or "nao vou atender" in texto:
        dia = _interpretar_data(texto)
        if dia is None:
            return Resposta(
                "Entendi que você quer folga, mas não achei a data.\n\n"
                "Escreva assim: *folga hoje* ou *folga 12/09*"
            )
        return Resposta(_dar_folga(db, dia))

    if "agenda" in texto or "semana" in texto:
        caminho = gerar_imagem(db, config.OUTBOX_DIR / "agenda-sob-demanda.jpg")
        return Resposta("Sua semana", imagem=str(caminho))

    if "link" in texto:
        from .textos import encaminhar_para_marcar

        return Resposta(encaminhar_para_marcar().texto)

    if "amanha" in texto:
        return Resposta(_resumo_do_dia(db, agora_local().date() + timedelta(days=1)))

    if "hoje" in texto:
        return Resposta(_resumo_do_dia(db, agora_local().date()))

    return Resposta(f"Não entendi.\n\n{AJUDA}")
