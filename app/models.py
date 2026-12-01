"""Modelo de dados.

Guarda o que a agenda precisa (quem marcou, quando, o que já foi avisado) e as
respostas da pesquisa de humor. Nenhum registro de sessão passa por aqui.

Dois cuidados de privacidade estão no próprio modelo:

- toda paciente ganha um código (P-07) e um apelido; telas e planilhas que
  o administrador vê usam só esses dois;
- as respostas da pesquisa ficam cifradas (ver `cripto.py`).
"""
from __future__ import annotations

import enum
from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from .config import config


def agora_utc() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class StatusSessao(str, enum.Enum):
    AGENDADA = "agendada"       # marcada, ainda sem confirmação
    CONFIRMADA = "confirmada"   # paciente respondeu confirmando
    REALIZADA = "realizada"
    CANCELADA = "cancelada"
    FALTA = "falta"             # não avisou e não veio


class Paciente(Base):
    __tablename__ = "paciente"

    id: Mapped[int] = mapped_column(primary_key=True)
    nome: Mapped[str] = mapped_column(String(120))
    telefone: Mapped[str] = mapped_column(String(20), index=True)
    email: Mapped[str | None] = mapped_column(String(160), nullable=True)
    primeira_vez: Mapped[bool] = mapped_column(Boolean, default=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=agora_utc)

    # Identificação que pode aparecer para o administrador.
    codigo: Mapped[str | None] = mapped_column(String(12), unique=True, nullable=True)
    apelido: Mapped[str | None] = mapped_column(String(40), nullable=True)

    # Consentimento dado no formulário de marcação.
    aceita_avisos: Mapped[bool] = mapped_column(Boolean, default=False)

    # Preferências que moram na planilha quando ela está ligada.
    recebe_avisos: Mapped[bool] = mapped_column(Boolean, default=False)
    participa_pesquisa: Mapped[bool] = mapped_column(Boolean, default=False)
    frequencia_pesquisa: Mapped[str] = mapped_column(String(20), default="semanal")

    # True quando um comando no WhatsApp mudou as preferências e a planilha
    # ainda não sabe. Na próxima sincronização o banco vence, não a planilha.
    ajuste_local: Mapped[bool] = mapped_column(Boolean, default=False)

    sessoes: Mapped[list[Sessao]] = relationship(back_populates="paciente")

    @property
    def rotulo(self) -> str:
        """Como a paciente aparece para quem não deve saber o nome."""
        return self.apelido or self.codigo or f"P-{self.id:02d}"

    @property
    def primeiro_nome(self) -> str:
        partes = self.nome.split()
        return partes[0] if partes else ""


class RegraDisponibilidade(Base):
    """Janelas fixas de atendimento. Ex.: terça, das 14h às 18h."""

    __tablename__ = "regra_disponibilidade"

    id: Mapped[int] = mapped_column(primary_key=True)
    dia_semana: Mapped[int] = mapped_column(Integer)  # 0 = segunda ... 6 = domingo
    hora_inicio: Mapped[str] = mapped_column(String(5))  # "14:00"
    hora_fim: Mapped[str] = mapped_column(String(5))     # "18:00"
    ativa: Mapped[bool] = mapped_column(Boolean, default=True)


class Bloqueio(Base):
    """Períodos indisponíveis: férias, consulta médica, compromisso pessoal."""

    __tablename__ = "bloqueio"

    id: Mapped[int] = mapped_column(primary_key=True)
    inicio: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    fim: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    motivo: Mapped[str | None] = mapped_column(String(160), nullable=True)


class Sessao(Base):
    __tablename__ = "sessao"

    id: Mapped[int] = mapped_column(primary_key=True)
    paciente_id: Mapped[int] = mapped_column(ForeignKey("paciente.id"))
    inicio: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    fim: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[StatusSessao] = mapped_column(
        Enum(StatusSessao), default=StatusSessao.AGENDADA, index=True
    )
    link_video: Mapped[str | None] = mapped_column(String(300), nullable=True)
    token: Mapped[str] = mapped_column(String(40), unique=True)  # cancelar sem login
    origem: Mapped[str | None] = mapped_column(String(60), nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=agora_utc)

    paciente: Mapped[Paciente] = relationship(back_populates="sessoes")

    __table_args__ = (UniqueConstraint("inicio", name="uq_sessao_inicio"),)


class MensagemEnviada(Base):
    """Registro de tudo que já saiu, para nunca mandar a mesma coisa duas vezes.

    O destinatário fica mascarado (••••1234): esta tabela aparece no /config.
    """

    __tablename__ = "mensagem_enviada"

    id: Mapped[int] = mapped_column(primary_key=True)
    chave: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    destinatario: Mapped[str] = mapped_column(String(20))
    tipo: Mapped[str] = mapped_column(String(40))
    sucesso: Mapped[bool] = mapped_column(Boolean, default=True)
    detalhe: Mapped[str | None] = mapped_column(Text, nullable=True)
    enviada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=agora_utc)


class Pendencia(Base):
    """Uma pergunta que o sistema fez para ela e ainda espera resposta.

    tipo = "apelido": pediu o apelido de uma paciente nova
    tipo = "aviso":   mostrou a prévia de um aviso coletivo, espera "confirmar"
    tipo = "escolha": o comando citou um nome ambíguo; `conteudo` guarda o comando
    """

    __tablename__ = "pendencia"

    id: Mapped[int] = mapped_column(primary_key=True)
    tipo: Mapped[str] = mapped_column(String(20), index=True)
    paciente_id: Mapped[int | None] = mapped_column(ForeignKey("paciente.id"), nullable=True)
    conteudo: Mapped[str | None] = mapped_column(Text, nullable=True)
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=agora_utc)
    resolvida: Mapped[bool] = mapped_column(Boolean, default=False, index=True)

    paciente: Mapped[Paciente | None] = relationship()


class Conversa(Base):
    """Onde cada paciente está numa conversa com o assistente.

    etapa = "nome"       pediu o nome de quem escreveu pela primeira vez
            "horario"    mostrou os horários numerados, espera o número
            "cancelar"   perguntou se cancela mesmo, espera 1 ou 2
            "avisos"     perguntou se aceita receber avisos, espera 1 ou 2
            "pesquisa"   está no meio da pesquisa de humor
            "comentario" terminou as notas, espera comentário ou "não"

    `dados` é um JSON pequeno com o que a etapa precisa lembrar (os horários
    oferecidos, as notas já respondidas). As notas da pesquisa ficam cifradas.
    """

    __tablename__ = "conversa"

    id: Mapped[int] = mapped_column(primary_key=True)
    telefone: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    etapa: Mapped[str] = mapped_column(String(20))
    dados: Mapped[str] = mapped_column(Text, default="{}")
    atualizada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=agora_utc)


class Pesquisa(Base):
    """Um convite de pesquisa enviado. O token é o link de uso único."""

    __tablename__ = "pesquisa"

    id: Mapped[int] = mapped_column(primary_key=True)
    paciente_id: Mapped[int] = mapped_column(ForeignKey("paciente.id"), index=True)
    token: Mapped[str] = mapped_column(String(40), unique=True)
    enviada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=agora_utc)
    expira_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    respondida_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    paciente: Mapped[Paciente] = relationship()


class RespostaPesquisa(Base):
    """Notas e comentário, cifrados juntos em `dados`."""

    __tablename__ = "resposta_pesquisa"

    id: Mapped[int] = mapped_column(primary_key=True)
    pesquisa_id: Mapped[int] = mapped_column(ForeignKey("pesquisa.id"), unique=True)
    paciente_id: Mapped[int] = mapped_column(ForeignKey("paciente.id"), index=True)
    respondida_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=agora_utc)
    dados: Mapped[str] = mapped_column(Text)
    atencao: Mapped[bool] = mapped_column(Boolean, default=False)
    exportada: Mapped[bool] = mapped_column(Boolean, default=False)

    paciente: Mapped[Paciente] = relationship()


engine = create_engine(
    config.DATABASE_URL,
    connect_args={"check_same_thread": False} if config.DATABASE_URL.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def criar_tabelas() -> None:
    Base.metadata.create_all(engine)
