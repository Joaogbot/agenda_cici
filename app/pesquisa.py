"""Pesquisa de humor.

Tudo dentro da conversa do WhatsApp, sem link: o assistente faz uma pergunta
por mensagem, a paciente responde com um número de 1 a 5 e, no fim, pode
deixar um comentário. As respostas vão cifradas para o banco e, de lá, só para ela: o
relatório chega no WhatsApp dela, e o histórico na planilha que só ela acessa.

Frequência por paciente, definida na planilha da pesquisa:

    diária     todo dia
    semanal    a cada 8 dias — de propósito, para cair num dia da semana
               diferente a cada vez. Em poucas semanas aparecem todos os dias,
               que é o que mostra em que dia a pessoa costuma estar pior.
    quinzenal  a cada 15 dias
    mensal     a cada 29 dias
    pausada    não envia

Segurança da paciente: uma resposta muito baixa, ou um comentário com
palavras de risco, gera aviso imediato para ela. O convite já traz o CVV (188)
e o SAMU (192), e a mensagem final repete quando a resposta preocupa, porque
ninguém lê as respostas em tempo real.
"""
from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import textos
from .config import config
from .cripto import cifrar, decifrar
from .models import Paciente, Pesquisa, RespostaPesquisa, agora_utc
from .notificacoes import despachar
from .tempo import agora_local, para_local
from .whatsapp import Remetente

log = logging.getLogger("pesquisa")


@dataclass(frozen=True)
class Pergunta:
    chave: str
    rotulo: str
    enunciado: str
    minimo: str
    maximo: str
    # True quando nota alta é ruim (ansiedade). Usado no alerta e no gráfico.
    invertida: bool = False


# Para mudar as perguntas, mude só aqui: formulário, planilha e relatório leem
# desta lista. A decisão do que perguntar é clínica — é dela, não do sistema.
PERGUNTAS = [
    Pergunta("felicidade", "Felicidade", "Como você avalia sua felicidade hoje?",
             "Muito triste", "Muito feliz"),
    Pergunta("ansiedade", "Ansiedade", "Quanto de ansiedade você sentiu hoje?",
             "Nenhuma", "Muita", invertida=True),
    Pergunta("animo", "Ânimo", "Como está seu ânimo, sua energia para as coisas?",
             "Sem energia", "Com muita energia"),
    Pergunta("sono", "Sono", "Como foi seu sono na última noite?",
             "Muito ruim", "Muito bom"),
]

FREQUENCIAS: dict[str, int | None] = {
    "diaria": 1,
    "semanal": 8,
    "quinzenal": 15,
    "mensal": 29,
    "pausada": None,
}

_ROTULOS = {"diaria": "diária"}

# Comentário com qualquer destes trechos vira aviso de atenção para ela.
# É uma rede de segurança grosseira, não uma avaliação de risco.
PALAVRAS_RISCO = [
    "morrer", "morte", "me matar", "suicid", "acabar com tudo", "acabar com a minha vida",
    "tirar minha vida", "tirar a minha vida", "nao aguento mais", "nao quero mais viver",
    "me machucar", "me cortar", "sem saida", "desaparecer", "sumir de vez",
]


def rotulo_frequencia(chave: str) -> str:
    return _ROTULOS.get(chave, chave)


def normalizar_frequencia(texto: str) -> str | None:
    from .pacientes import normalizar_texto

    alvo = normalizar_texto(texto)
    if alvo in FREQUENCIAS:
        return alvo
    sinonimos = {"todo dia": "diaria", "diario": "diaria", "semana": "semanal",
                 "parar": "pausada", "pausar": "pausada", "pausado": "pausada",
                 "nao": "pausada", "15 dias": "quinzenal", "mes": "mensal"}
    return sinonimos.get(alvo)


# ---------------------------------------------------------------------------
# Envio dos convites
# ---------------------------------------------------------------------------

def _ultimo_envio(db: Session, paciente: Paciente) -> Pesquisa | None:
    return db.scalar(
        select(Pesquisa).where(Pesquisa.paciente_id == paciente.id)
        .order_by(Pesquisa.enviada_em.desc()).limit(1)
    )


def pesquisas_devidas(db: Session) -> list[Paciente]:
    hoje = agora_local().date()
    devidas = []
    for p in db.scalars(select(Paciente).where(Paciente.participa_pesquisa.is_(True))).all():
        intervalo = FREQUENCIAS.get(p.frequencia_pesquisa, 8)
        if intervalo is None:
            continue
        ultimo = _ultimo_envio(db, p)
        if ultimo is None or (hoje - para_local(ultimo.enviada_em).date()).days >= intervalo:
            devidas.append(p)
    return devidas


def _pergunta(indice: int):
    p = PERGUNTAS[indice]
    return textos.pergunta_pesquisa(indice + 1, len(PERGUNTAS), p.enunciado, p.minimo, p.maximo)


def enviar_convite(db: Session, paciente: Paciente, remetente: Remetente | None = None) -> Pesquisa:
    """Manda o convite e a primeira pergunta, e abre a conversa da pesquisa."""
    from . import conversas

    pesquisa = Pesquisa(
        paciente_id=paciente.id,
        token=secrets.token_urlsafe(20),
        expira_em=agora_utc() + timedelta(days=config.PESQUISA_VALIDADE_DIAS),
    )
    db.add(pesquisa)
    db.commit()
    conversas.salvar(db, paciente.telefone, "pesquisa", {"pesquisa_id": pesquisa.id, "indice": 0, "valores": {}})
    despachar(db, f"pesquisa:{pesquisa.id}", paciente.telefone,
              textos.convite_pesquisa(paciente.primeiro_nome, len(PERGUNTAS)), remetente)
    despachar(db, f"pesquisa_p1:{pesquisa.id}", paciente.telefone, _pergunta(0), remetente)
    return pesquisa


def enviar_pesquisas(db: Session, remetente: Remetente | None = None) -> int:
    from . import conversas

    enviadas = 0
    for paciente in pesquisas_devidas(db):
        # No meio de uma marcação? Hoje não: a pesquisa espera a próxima vez.
        if conversas.obter(db, paciente.telefone) is not None:
            continue
        enviar_convite(db, paciente, remetente)
        enviadas += 1
    if enviadas:
        log.info("Convites de pesquisa enviados: %d", enviadas)
    return enviadas


# ---------------------------------------------------------------------------
# Respostas
# ---------------------------------------------------------------------------

def responder_na_conversa(db: Session, telefone: str, mensagem: str, estado, remetente: Remetente) -> None:
    """Uma resposta da paciente durante a pesquisa."""
    import re

    from . import conversas

    dados = estado.dados
    pesquisa = db.get(Pesquisa, dados.get("pesquisa_id"))
    if pesquisa is None:
        conversas.encerrar(db, telefone)
        return

    if estado.etapa == "comentario":
        from .pacientes import normalizar_texto

        alvo = normalizar_texto(mensagem).strip(" .!")
        sem_comentario = alvo in {"nao", "n", "nada", "pular", "nao obrigada", "nao obrigado", "nao quero"}
        comentario = None if sem_comentario else mensagem
        conversas.encerrar(db, telefone)
        nivel = registrar_resposta(db, pesquisa, dados["valores"], comentario, remetente)
        remetente.enviar(telefone, textos.pesquisa_concluida(nivel == "atencao"))
        return

    achado = re.fullmatch(r"\D*([1-5])\D*", mensagem.strip())
    if not achado:
        remetente.enviar(telefone, textos.nota_invalida())
        return
    indice = dados["indice"]
    dados["valores"][PERGUNTAS[indice].chave] = int(achado.group(1))
    indice += 1
    if indice < len(PERGUNTAS):
        conversas.salvar(db, telefone, "pesquisa", {**dados, "indice": indice})
        remetente.enviar(telefone, _pergunta(indice))
    else:
        conversas.salvar(db, telefone, "comentario", dados)
        remetente.enviar(telefone, textos.pergunta_comentario())


def avaliar(valores: dict[str, int], comentario: str | None) -> str | None:
    """'atencao', 'comentario' ou None."""
    from .pacientes import normalizar_texto

    for p in PERGUNTAS:
        nota = valores.get(p.chave)
        if nota is None:
            continue
        if (p.invertida and nota >= 5) or (not p.invertida and p.chave in {"felicidade", "animo"} and nota <= 1):
            return "atencao"
    if comentario:
        alvo = normalizar_texto(comentario)
        if any(palavra in alvo for palavra in PALAVRAS_RISCO):
            return "atencao"
        return "comentario"
    return None


def formatar_notas(valores: dict[str, int]) -> str:
    return "\n".join(f"{p.rotulo}: {valores.get(p.chave, '—')}/5" for p in PERGUNTAS)


def registrar_resposta(
    db: Session,
    pesquisa: Pesquisa,
    valores: dict[str, int],
    comentario: str | None,
    remetente: Remetente | None = None,
) -> str | None:
    """Grava cifrado, fecha o link e avisa ela quando precisa. Devolve o nível."""
    comentario = (comentario or "").strip()[:1000] or None
    nivel = avaliar(valores, comentario)

    agora = agora_utc()
    pesquisa.respondida_em = agora
    db.add(
        RespostaPesquisa(
            pesquisa_id=pesquisa.id,
            paciente_id=pesquisa.paciente_id,
            respondida_em=agora,
            dados=cifrar({**valores, "comentario": comentario}),
            atencao=(nivel == "atencao"),
        )
    )
    db.commit()

    paciente = pesquisa.paciente
    notas = formatar_notas(valores)
    if nivel == "atencao":
        mensagem = textos.atencao_pesquisa(paciente.nome, notas, comentario)
    elif nivel == "comentario":
        mensagem = textos.comentario_pesquisa(paciente.nome, notas, comentario or "")
    else:
        mensagem = None

    if mensagem is not None:
        despachar(db, f"aviso_pesquisa:{pesquisa.id}", config.TELEFONE_PROFISSIONAL, mensagem, remetente)
    return nivel


def ler_resposta(resposta: RespostaPesquisa) -> dict:
    return decifrar(resposta.dados)
