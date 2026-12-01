"""Todo texto que o sistema manda, num lugar só.

Fica fácil revisar o tom das mensagens (e pedir para ela revisar) sem caçar
strings pelo código.

Regras de escrita para as pacientes, muitas delas idosas:
- frases curtas, uma pergunta por mensagem;
- a resposta esperada é sempre um número ou uma palavra, e a mensagem diz qual;
- nenhum link: tudo acontece dentro da conversa.
"""
from __future__ import annotations

from pathlib import Path

from .config import config
from .whatsapp import Mensagem

CVV = "Se precisar de ajuda urgente, ligue 188 (CVV, 24 horas, gratuito) ou 192 (SAMU)."


# ---------------------------------------------------------------------------
# Para a profissional
# ---------------------------------------------------------------------------

def nova_marcacao(nome: str, quando: str, primeira: bool) -> Mensagem:
    tipo_sessao = "primeira sessão" if primeira else "retorno"
    return Mensagem(
        "nova_marcacao",
        f"Nova consulta marcada.\n{nome} agendou para {quando}.\nÉ {tipo_sessao}.",
        [nome, quando, tipo_sessao],
    )


def remarcacao(nome: str, antes: str, depois: str) -> Mensagem:
    return Mensagem("nova_marcacao", f"{nome} trocou o horário.\nEra: {antes}\nAgora: {depois}",
                    [nome, depois, "remarcação"])


def cancelamento(nome: str, quando: str) -> Mensagem:
    return Mensagem("resposta", f"{nome} cancelou a consulta de {quando}.\nO horário voltou a ficar livre.")


def pergunta_apelido(nome: str, codigo: str) -> Mensagem:
    return Mensagem(
        "resposta",
        f"Como você quer chamar *{nome}* na planilha de contatos?\n\n"
        "Responda só com o apelido, por exemplo: *Rosa*\n"
        f"Se não responder, fica como *{codigo}*.",
    )


def agenda(resumo_hoje: str, total: int, imagem: Path) -> Mensagem:
    sessoes = "1 sessão" if total == 1 else f"{total} sessões"
    return Mensagem(
        "agenda",
        f"Sua agenda: {resumo_hoje}. Nos próximos 7 dias, {sessoes}.",
        [resumo_hoje, str(total)],
        imagem=imagem,
    )


def encaminhar_para_marcar() -> Mensagem:
    """A mensagem que ela encaminha para quem quer marcar. Sem página nenhuma:
    a pessoa só precisa mandar um "oi" para o assistente."""
    numero = config.TELEFONE_ASSISTENTE
    if numero:
        exibido = f"({numero[2:4]}) {numero[4:-4]}-{numero[-4:]}" if len(numero) >= 12 else numero
        texto = (f"Para marcar uma consulta com {config.NOME_PROFISSIONAL}, mande um *oi* "
                 f"no WhatsApp para o número {exibido}.\n\n"
                 f"Ou toque aqui, que já abre a conversa: {config.link_assistente()}")
    else:
        texto = (f"Para marcar uma consulta com {config.NOME_PROFISSIONAL}, mande um *oi* "
                 "no WhatsApp do assistente do consultório.")
    return Mensagem("link", texto, [texto])


def horarios_enviados(nome: str) -> Mensagem:
    return Mensagem("resposta", f"Mandei os horários para {nome}. Quando a pessoa escolher, eu te aviso aqui.")


def atencao_pesquisa(nome: str, notas: str, comentario: str | None) -> Mensagem:
    texto = f"⚠️ *Atenção:* {nome} acabou de responder a pesquisa.\n\n{notas}"
    if comentario:
        texto += f"\n\nComentário: “{comentario}”"
    texto += "\n\nA pessoa recebeu o aviso do CVV (188) e do SAMU (192)."
    return Mensagem("atencao_pesquisa", texto, [nome, notas])


def comentario_pesquisa(nome: str, notas: str, comentario: str) -> Mensagem:
    return Mensagem(
        "resposta",
        f"{nome} respondeu a pesquisa e deixou um comentário.\n\n{notas}\n\n“{comentario}”",
    )


# ---------------------------------------------------------------------------
# Para a paciente: marcação
# ---------------------------------------------------------------------------

def boas_vindas() -> Mensagem:
    return Mensagem(
        "resposta",
        f"Olá! Eu sou o assistente do consultório de {config.NOME_PROFISSIONAL} "
        "e ajudo a marcar as consultas.\n\n"
        "Para começar, me diga seu *nome completo*.",
    )


def nome_invalido() -> Mensagem:
    return Mensagem("resposta", "Não entendi o nome. Pode escrever seu nome completo, por favor?")


def convite_da_profissional(primeiro_nome: str) -> str:
    return (f"Olá, {primeiro_nome}! Aqui é o assistente do consultório de "
            f"{config.NOME_PROFISSIONAL}. Ela pediu para eu te mandar os horários livres.")


def lista_horarios(abertura: str, blocos: list[tuple[str, list[tuple[int, str]]]], tem_mais: bool) -> Mensagem:
    """blocos = [("terça-feira, 2 de dezembro", [(1, "15:00"), (2, "16:00")]), ...]"""
    linhas = [abertura, ""] if abertura else []
    for dia, opcoes in blocos:
        linhas.append(f"*{dia}*")
        linhas += [f"  *{n}* — {hora}" for n, hora in opcoes]
        linhas.append("")
    if tem_mais:
        linhas.append("*0* — ver outros dias e horários")
    linhas.append("Responda com o *número* do horário que preferir.")
    return Mensagem("resposta", "\n".join(linhas))


def sem_horarios() -> Mensagem:
    return Mensagem("resposta",
                    f"No momento não há horários livres. {config.NOME_PROFISSIONAL} vai falar com você "
                    "para combinar.")


def escolha_invalida(maximo: int) -> Mensagem:
    return Mensagem("resposta", f"Responda só com o número do horário, de 1 a {maximo}.\n"
                                "Para ver outros horários, responda *0*.")


def horario_ocupado() -> Mensagem:
    return Mensagem("resposta", "Esse horário acabou de ser ocupado por outra pessoa. Veja os que ainda estão livres:")


def marcado(quando: str) -> Mensagem:
    return Mensagem(
        "confirmacao",
        f"Pronto! Sua consulta com {config.NOME_PROFISSIONAL} está marcada para *{quando}*.\n\n"
        "Um dia antes eu te lembro. Se precisar cancelar, é só escrever *cancelar*.",
        [quando],
    )


def pergunta_avisos() -> Mensagem:
    return Mensagem("resposta",
                    "Posso te mandar avisos do consultório por aqui, como dias sem atendimento?\n\n"
                    "*1* — sim\n*2* — não")


def avisos_respondido(aceitou: bool) -> Mensagem:
    return Mensagem("resposta", "Combinado, obrigada." if aceitou
                    else "Combinado, não vou mandar avisos. Os lembretes da consulta continuam.")


def ja_tem_consultas(quando: str) -> Mensagem:
    return Mensagem("resposta",
                    f"Você já tem consulta marcada para {quando}.\n\n"
                    f"Para marcar mais uma, fale direto com {config.NOME_PROFISSIONAL}. "
                    "Para trocar o horário, escreva *trocar*.")


def desistiu() -> Mensagem:
    return Mensagem("resposta", "Tudo bem. Quando quiser, é só escrever *marcar* que eu mostro os horários de novo.")


def menu(primeiro_nome: str) -> Mensagem:
    return Mensagem(
        "resposta",
        f"Olá, {primeiro_nome}! Como posso ajudar?\n\n"
        "*1* — marcar consulta\n"
        "*2* — ver minha consulta\n"
        "*3* — trocar o horário\n"
        "*4* — cancelar",
    )


def sua_consulta(quando: str | None) -> Mensagem:
    if quando is None:
        return Mensagem("resposta", "Você não tem consulta marcada. Para marcar, escreva *marcar*.")
    return Mensagem("resposta", f"Sua próxima consulta é *{quando}*.")


def confirmar_cancelamento(quando: str) -> Mensagem:
    return Mensagem("resposta", f"Quer mesmo cancelar a consulta de *{quando}*?\n\n*1* — sim, cancelar\n*2* — não")


def cancelado(quando: str) -> Mensagem:
    return Mensagem("resposta", f"Consulta de {quando} cancelada. Quando quiser marcar outra, escreva *marcar*.")


def mantida() -> Mensagem:
    return Mensagem("resposta", "Certo, a consulta continua marcada.")


def responda_1_ou_2() -> Mensagem:
    return Mensagem("resposta", "Responda *1* para sim ou *2* para não.")


def confirmacao_lembrete(quando: str) -> Mensagem:
    return Mensagem("resposta", f"Combinado, sua consulta de {quando} está confirmada.")


def lembrete(primeiro_nome: str, quando: str, antecedencia: str) -> Mensagem:
    abertura = "amanhã" if antecedencia == "24h" else "daqui a pouco"
    return Mensagem(
        "lembrete",
        f"Olá, {primeiro_nome}. Lembrete: sua consulta com {config.NOME_PROFISSIONAL} "
        f"é {abertura}, {quando}.\n\n"
        "Responda *confirmo* para confirmar, ou *cancelar* se não puder ir.",
        [primeiro_nome, quando, config.NOME_PROFISSIONAL],
    )


# ---------------------------------------------------------------------------
# Para a paciente: pesquisa
# ---------------------------------------------------------------------------

def convite_pesquisa(primeiro_nome: str, quantidade: int) -> Mensagem:
    return Mensagem(
        "pesquisa",
        f"Olá, {primeiro_nome}. Posso te fazer {quantidade} perguntas rápidas sobre como você está hoje?\n\n"
        "É só responder cada uma com um número de *1 a 5*. Suas respostas vão só para a sua psicóloga.\n"
        "Se não quiser responder agora, escreva *parar*.\n\n"
        f"{CVV}",
        [primeiro_nome],
    )


def pergunta_pesquisa(numero: int, total: int, enunciado: str, minimo: str, maximo: str) -> Mensagem:
    return Mensagem(
        "resposta",
        f"*{numero} de {total}* — {enunciado}\n\n"
        f"*1* = {minimo.lower()}\n"
        f"*5* = {maximo.lower()}",
    )


def nota_invalida() -> Mensagem:
    return Mensagem("resposta", "Responda só com um número de *1 a 5*.\n"
                                "Se não quiser responder agora, escreva *parar*.")


def pergunta_comentario() -> Mensagem:
    return Mensagem("resposta", "Obrigada. Quer contar mais alguma coisa sobre o seu dia?\n\n"
                                "Pode escrever aqui. Se não quiser, responda *não*.")


def pesquisa_concluida(atencao: bool) -> Mensagem:
    if atencao:
        return Mensagem(
            "resposta",
            "Obrigada por responder. Parece que hoje está pesado.\n\n"
            "Sua psicóloga vai ver a resposta, mas não na hora. Se você estiver em perigo ou "
            "pensando em se machucar, ligue agora: *188* (CVV, 24 horas, gratuito) ou *192* (SAMU).",
        )
    return Mensagem("resposta", "Obrigada por responder! Sua resposta foi só para a sua psicóloga.")


def pesquisa_interrompida() -> Mensagem:
    return Mensagem("resposta", "Tudo bem, fica para a próxima. Cuide-se.")


def aviso(texto: str) -> Mensagem:
    return Mensagem("aviso", texto, [texto])


# ---------------------------------------------------------------------------
# Para o administrador
# ---------------------------------------------------------------------------

def alerta_admin(resumo: str) -> Mensagem:
    return Mensagem("alerta", f"Agenda Acolher: {resumo}", [resumo])
