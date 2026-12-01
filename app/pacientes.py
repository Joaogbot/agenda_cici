"""Identificar pacientes: código, apelido e busca por nome.

Ela vai escrever "relatório Rosa", "relatório Maria" ou "relatório P-07".
A busca aceita os três e, se o termo servir para mais de uma pessoa, devolve
todas para o sistema perguntar qual — nunca escolhe sozinha.
"""
from __future__ import annotations

import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Paciente
from .telefones import variantes


def normalizar_texto(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto or "")
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", texto.lower()).strip()


def garantir_codigo(db: Session, paciente: Paciente) -> str:
    if paciente.codigo is None:
        if paciente.id is None:
            db.flush()
        paciente.codigo = f"P-{paciente.id:02d}"
        db.commit()
    return paciente.codigo


def por_telefone(db: Session, telefone: str) -> Paciente | None:
    """Acha a paciente mesmo se o número vier sem o nono dígito."""
    candidatos = variantes(telefone)
    return db.scalar(select(Paciente).where(Paciente.telefone.in_(candidatos)))


def _codigo_digitado(termo: str) -> str | None:
    """'P-07', 'p07', 'p 7' viram 'P-07'."""
    achado = re.fullmatch(r"p\s*-?\s*(\d{1,4})", termo)
    return f"P-{int(achado.group(1)):02d}" if achado else None


def buscar(db: Session, termo: str) -> list[Paciente]:
    """Correspondência exata (código ou apelido) vence; depois, nome real."""
    alvo = normalizar_texto(termo)
    if not alvo:
        return []
    todas = db.scalars(select(Paciente).order_by(Paciente.id)).all()

    codigo = _codigo_digitado(alvo)
    if codigo:
        return [p for p in todas if p.codigo == codigo]

    por_apelido = [p for p in todas if p.apelido and normalizar_texto(p.apelido) == alvo]
    if por_apelido:
        return por_apelido

    nome_exato = [p for p in todas if normalizar_texto(p.nome) == alvo]
    if nome_exato:
        return nome_exato

    # Todas as palavras digitadas aparecem no nome, no começo de alguma palavra.
    palavras = alvo.split()

    def combina(p: Paciente) -> bool:
        nome = normalizar_texto(p.nome).split()
        return all(any(n.startswith(w) for n in nome) for w in palavras)

    return [p for p in todas if combina(p)]


def validar_apelido(db: Session, apelido: str, paciente: Paciente) -> str | None:
    """Devolve o motivo da recusa, ou None se o apelido serve."""
    limpo = " ".join(apelido.split())
    if not (1 <= len(limpo) <= 30):
        return "O apelido precisa ter entre 1 e 30 letras."
    if _codigo_digitado(normalizar_texto(limpo)):
        return "O apelido não pode parecer um código (P-07). Escolha um nome."
    for outra in db.scalars(select(Paciente).where(Paciente.id != paciente.id)).all():
        if outra.apelido and normalizar_texto(outra.apelido) == normalizar_texto(limpo):
            return f"Já existe alguém chamado {outra.apelido}. Escolha outro apelido."
    return None


def definir_apelido(db: Session, paciente: Paciente, apelido: str) -> str | None:
    """Grava o apelido. Devolve o motivo da recusa, ou None se deu certo."""
    erro = validar_apelido(db, apelido, paciente)
    if erro:
        return erro
    paciente.apelido = " ".join(apelido.split())
    paciente.ajuste_local = True
    db.commit()
    return None
