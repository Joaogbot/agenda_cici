"""O que é enviado, para quem e quando.

Toda mensagem automática passa por `despachar`, que guarda uma chave única no
banco. Se a chave já existe, a mensagem não sai de novo — o agendador pode
rodar de minuto em minuto sem risco de repetir lembrete, e um reinício do
servidor não reenvia nada.
"""
from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import textos
from .config import config
from .imagem_agenda import gerar_imagem, sessoes_da_semana
from .models import MensagemEnviada, Pendencia, Sessao
from .telefones import mascarar, mascarar_no_texto
from .tempo import agora_local, formatar_completo, formatar_hora
from .whatsapp import Mensagem, Remetente, obter_remetente

log = logging.getLogger("notificacoes")


def ja_enviada(db: Session, chave: str) -> bool:
    return db.scalar(select(MensagemEnviada).where(MensagemEnviada.chave == chave)) is not None


def despachar(
    db: Session, chave: str, destino: str, mensagem: Mensagem, remetente: Remetente | None = None
) -> bool:
    """Envia uma única vez por chave. Devolve True se enviou agora."""
    if ja_enviada(db, chave):
        return False
    remetente = remetente or obter_remetente()
    sucesso, detalhe = True, None
    try:
        detalhe = str(remetente.enviar(destino, mensagem))
    except Exception as erro:  # noqa: BLE001 — falha de envio não derruba o app
        sucesso = False
        detalhe = mascarar_no_texto(f"{type(erro).__name__}: {erro}")[:300]
        log.error("Falha ao enviar %s para %s: %s", mensagem.tipo, mascarar(destino), detalhe)

    db.add(
        MensagemEnviada(
            chave=chave[:120],
            destinatario=mascarar(destino),
            tipo=mensagem.tipo,
            sucesso=sucesso,
            detalhe=detalhe,
        )
    )
    db.commit()
    return sucesso


# ---------------------------------------------------------------------------
# Para a profissional
# ---------------------------------------------------------------------------

def avisar_nova_marcacao(db: Session, sessao: Sessao, remetente: Remetente | None = None) -> bool:
    """Chega no WhatsApp dela no instante em que alguém marca.

    Se a paciente ainda não tem apelido, emenda a pergunta do apelido.
    """
    paciente = sessao.paciente
    enviou = despachar(
        db,
        f"nova_marcacao:{sessao.id}",
        config.TELEFONE_PROFISSIONAL,
        textos.nova_marcacao(paciente.nome, formatar_completo(sessao.inicio), paciente.primeira_vez),
        remetente,
    )

    sem_apelido = paciente.apelido is None
    ja_perguntou = db.scalar(
        select(Pendencia).where(Pendencia.tipo == "apelido", Pendencia.paciente_id == paciente.id)
    )
    if enviou and sem_apelido and ja_perguntou is None:
        db.add(Pendencia(tipo="apelido", paciente_id=paciente.id))
        db.commit()
        despachar(
            db,
            f"pergunta_apelido:{paciente.id}",
            config.TELEFONE_PROFISSIONAL,
            textos.pergunta_apelido(paciente.nome, paciente.rotulo),
            remetente,
        )
    return enviou


def enviar_resumo_agenda(
    db: Session, remetente: Remetente | None = None, marca: str | None = None
) -> bool:
    """Duas mensagens: a imagem da semana e, separada, a mensagem que ela
    encaminha para quem quer marcar ("mande um oi para este número").
    Separadas de propósito: a segunda vai inteira, sem ela apagar nada.
    """
    marca = marca or agora_local().strftime("%Y%m%d-%H")
    caminho = config.OUTBOX_DIR / f"agenda-{marca}.jpg"
    gerar_imagem(db, caminho)

    agrupadas = sessoes_da_semana(db)
    sessoes_hoje = agrupadas.get(agora_local().strftime("%Y-%m-%d"), [])
    if sessoes_hoje:
        resumo_hoje = "hoje às " + ", ".join(formatar_hora(s.inicio) for s in sessoes_hoje)
    else:
        resumo_hoje = "hoje sem sessões"
    total = sum(len(v) for v in agrupadas.values())

    enviou = despachar(
        db,
        f"resumo_agenda:{marca}",
        config.TELEFONE_PROFISSIONAL,
        textos.agenda(resumo_hoje, total, caminho),
        remetente,
    )
    despachar(
        db, f"resumo_link:{marca}", config.TELEFONE_PROFISSIONAL, textos.encaminhar_para_marcar(), remetente
    )
    return enviou


# ---------------------------------------------------------------------------
# Para a paciente
# ---------------------------------------------------------------------------

def lembrar(db: Session, sessao: Sessao, quando: str, remetente: Remetente | None = None) -> bool:
    """`quando` é '24h' ou '2h' e vira parte da chave de idempotência."""
    return despachar(
        db,
        f"lembrete_{quando}:{sessao.id}",
        sessao.paciente.telefone,
        textos.lembrete(sessao.paciente.primeiro_nome, formatar_completo(sessao.inicio), quando),
        remetente,
    )
