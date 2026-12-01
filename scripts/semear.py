"""Popula o banco com dados de demonstração. Todos os nomes são fictícios.

Cria janelas de atendimento, cinco pacientes (com código, apelido e
preferências), consultas na semana e oito semanas de respostas da pesquisa
para duas delas — o suficiente para ver o relatório funcionando.

    python -m scripts.semear
"""
from __future__ import annotations

import random
import secrets
import sys
from datetime import UTC, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.cripto import cifrar  # noqa: E402
from app.disponibilidade import listar_vagas  # noqa: E402
from app.models import (  # noqa: E402
    Base,
    Paciente,
    Pesquisa,
    RegraDisponibilidade,
    RespostaPesquisa,
    Sessao,
    SessionLocal,
    StatusSessao,
    criar_tabelas,
    engine,
)
from app.tempo import agora_local  # noqa: E402

JANELAS = [
    (0, "14:00", "19:00"), (1, "14:00", "19:00"), (2, "09:00", "12:00"),
    (2, "14:00", "19:00"), (3, "14:00", "19:00"), (4, "14:00", "18:00"), (5, "09:00", "12:00"),
]

# nome, telefone, primeira vez, apelido, recebe avisos, participa da pesquisa
PACIENTES = [
    ("Ana Beatriz Nogueira", "5511987650001", False, "Rosa", True, True),
    ("Cleide Ramos Souza", "5511987650002", False, "Lírio", True, False),
    ("Marta Figueiredo", "5511987650003", True, None, False, True),
    ("Rosângela Prado", "5511987650004", False, "Violeta", True, False),
    ("Juliana Teixeira", "5511987650005", True, "Jasmim", False, False),
]


def _respostas_ficticias(db, paciente: Paciente, semanas: int, tendencia: float, semente: int) -> int:
    """Uma resposta a cada 8 dias (o ritmo 'semanal'), girando o dia da semana."""
    aleatorio = random.Random(semente)
    hoje = agora_local().replace(hour=19, minute=30, second=0, microsecond=0)
    criadas = 0
    for i in range(semanas, 0, -1):
        quando = (hoje - timedelta(days=8 * i)).astimezone(UTC)
        dia = (hoje - timedelta(days=8 * i)).weekday()
        peso_dia = -1 if dia in (0, 1) else (1 if dia >= 5 else 0)  # começo de semana mais difícil
        base = 3 + tendencia * (semanas - i) / semanas + peso_dia * 0.8

        def nota(desvio: float, base: float = base) -> int:
            return max(1, min(5, round(base + desvio + aleatorio.uniform(-0.7, 0.7))))

        valores = {"felicidade": nota(0), "ansiedade": max(1, min(5, 6 - nota(0.2))),
                   "animo": nota(-0.3), "sono": nota(0.1)}
        comentario = None
        if i == 3:
            comentario = "Semana corrida no trabalho, mas consegui caminhar duas vezes."
        pesquisa = Pesquisa(paciente_id=paciente.id, token=secrets.token_urlsafe(20),
                            enviada_em=quando, expira_em=quando + timedelta(days=3),
                            respondida_em=quando + timedelta(minutes=20))
        db.add(pesquisa)
        db.flush()
        db.add(RespostaPesquisa(pesquisa_id=pesquisa.id, paciente_id=paciente.id,
                                respondida_em=quando + timedelta(minutes=20),
                                dados=cifrar({**valores, "comentario": comentario})))
        criadas += 1
    return criadas


def semear(limpar: bool = True) -> None:
    if limpar:
        Base.metadata.drop_all(engine)
    criar_tabelas()

    with SessionLocal() as db:
        for dia, inicio, fim in JANELAS:
            db.add(RegraDisponibilidade(dia_semana=dia, hora_inicio=inicio, hora_fim=fim))

        pacientes = []
        for nome, telefone, primeira, apelido, avisos, pesquisa in PACIENTES:
            p = Paciente(nome=nome, telefone=telefone, primeira_vez=primeira, apelido=apelido,
                         aceita_avisos=avisos, recebe_avisos=avisos, participa_pesquisa=pesquisa)
            db.add(p)
            pacientes.append(p)
        db.flush()
        for p in pacientes:
            p.codigo = f"P-{p.id:02d}"
        db.commit()

        vagas = listar_vagas(db, dias=7)
        status_ciclo = [StatusSessao.CONFIRMADA, StatusSessao.AGENDADA]
        origens = ["indicacao", "instagram", "google"]
        criadas = 0
        for i, vaga in enumerate(vagas[::3][:6]):
            db.add(Sessao(paciente_id=pacientes[i % len(pacientes)].id, inicio=vaga.inicio, fim=vaga.fim,
                          status=status_ciclo[i % 2], token=secrets.token_urlsafe(16),
                          origem=origens[i % len(origens)]))
            criadas += 1

        respostas = _respostas_ficticias(db, pacientes[0], semanas=8, tendencia=0.8, semente=7)
        respostas += _respostas_ficticias(db, pacientes[2], semanas=5, tendencia=-0.5, semente=11)
        db.commit()

    print(f"Pronto: {len(JANELAS)} janelas, {len(PACIENTES)} pacientes, {criadas} sessões "
          f"e {respostas} respostas de pesquisa de exemplo.")


if __name__ == "__main__":
    semear()
