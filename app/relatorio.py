"""Relatório de uma paciente: uma imagem e um resumo em texto.

Vai só para o WhatsApp dela, quando ela pede (comando "relatório Rosa" ou a
caixinha "Pedir relatório" na planilha da pesquisa).

O relatório descreve, não interpreta. Médias, dias da semana mais baixos,
últimos comentários. O que isso significa clinicamente é com ela.

A imagem tem duas partes:

1. Quatro gráficos pequenos, um por pergunta, com a nota de cada resposta ao
   longo do tempo. Um gráfico por pergunta (em vez de quatro linhas no mesmo)
   porque as linhas se cruzam o tempo todo e ninguém lê.
2. Uma grade dia-da-semana × pergunta com a média em cada célula. O número
   está sempre escrito; o tom só reforça: quanto mais escuro, mais difícil
   foi aquele dia naquele item (nota baixa, ou ansiedade alta).
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from statistics import mean

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from .config import config  # noqa: E402
from .models import Paciente, RespostaPesquisa  # noqa: E402
from .notificacoes import despachar  # noqa: E402
from .pesquisa import PERGUNTAS, ler_resposta  # noqa: E402
from .tempo import DIAS_CURTOS, DIAS_SEMANA, para_local  # noqa: E402
from .whatsapp import Mensagem, Remetente  # noqa: E402

TINTA = "#16302A"
TINTA_2 = "#5F6F6A"
GRADE = "#E3E8E5"
LINHA = "#2370cd"
FUNDO = "#FFFFFF"
VAZIO = "#F3F5F2"
# Rampa sequencial de um tom só, do claro (fácil) ao escuro (difícil).
RAMPA = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]


def respostas_de(db: Session, paciente: Paciente) -> list[tuple[datetime, dict]]:
    linhas = db.scalars(
        select(RespostaPesquisa)
        .where(RespostaPesquisa.paciente_id == paciente.id)
        .order_by(RespostaPesquisa.respondida_em)
    ).all()
    return [(para_local(r.respondida_em), ler_resposta(r)) for r in linhas]


def _dificuldade(chave: str, media: float) -> float:
    """0 = dia fácil, 1 = dia difícil, para qualquer pergunta."""
    pergunta = next(p for p in PERGUNTAS if p.chave == chave)
    return (media - 1) / 4 if pergunta.invertida else (5 - media) / 4


def medias_por_dia(respostas) -> dict[str, dict[int, tuple[float, int]]]:
    """{chave: {dia_semana: (média, quantidade)}}"""
    saida: dict[str, dict[int, tuple[float, int]]] = {}
    for p in PERGUNTAS:
        por_dia: dict[int, list[int]] = {}
        for quando, dados in respostas:
            nota = dados.get(p.chave)
            if isinstance(nota, int):
                por_dia.setdefault(quando.weekday(), []).append(nota)
        saida[p.chave] = {d: (mean(v), len(v)) for d, v in por_dia.items()}
    return saida


def _qtd(n: int) -> str:
    return "1 resposta" if n == 1 else f"{n} respostas"


def _fmt(valor: float) -> str:
    return f"{valor:.1f}".replace(".", ",")


def gerar_imagem(paciente: Paciente, respostas, caminho: Path) -> Path:
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 13})
    figura = plt.figure(figsize=(10.8, 15), dpi=100, facecolor=FUNDO)
    grade = figura.add_gridspec(6, 1, height_ratios=[0.55, 1, 1, 1, 1, 2.1], hspace=0.62,
                                left=0.09, right=0.95, top=0.97, bottom=0.04)

    cabecalho = figura.add_subplot(grade[0])
    cabecalho.axis("off")
    inicio, fim = respostas[0][0], respostas[-1][0]
    cabecalho.text(0, 0.75, paciente.nome, fontsize=30, weight="bold", color=TINTA,
                   transform=cabecalho.transAxes)
    cabecalho.text(0, 0.18,
                   f"{_qtd(len(respostas))} de {inicio:%d/%m/%Y} a {fim:%d/%m/%Y} · escala de 1 a 5",
                   fontsize=15, color=TINTA_2, transform=cabecalho.transAxes)

    datas = [q for q, _ in respostas]
    for i, p in enumerate(PERGUNTAS):
        ax = figura.add_subplot(grade[i + 1])
        pontos = [(q, d.get(p.chave)) for q, d in respostas if isinstance(d.get(p.chave), int)]
        if pontos:
            ax.plot([q for q, _ in pontos], [v for _, v in pontos], color=LINHA, linewidth=2,
                    marker="o", markersize=8, markerfacecolor=LINHA,
                    markeredgecolor=FUNDO, markeredgewidth=2, zorder=3)
            ultimo_q, ultimo_v = pontos[-1]
            ax.annotate(str(ultimo_v), (ultimo_q, ultimo_v), xytext=(10, 0),
                        textcoords="offset points", va="center", fontsize=14,
                        weight="bold", color=TINTA)
        sentido = "mais alto = mais ansiedade" if p.invertida else "mais alto = melhor"
        ax.set_title(f"{p.rotulo}  ", loc="left", fontsize=17, weight="bold", color=TINTA, pad=8)
        ax.text(1, 1.06, sentido, transform=ax.transAxes, ha="right", fontsize=12, color=TINTA_2)
        ax.set_ylim(0.6, 5.4)
        ax.set_yticks([1, 2, 3, 4, 5])
        ax.grid(axis="y", color=GRADE, linewidth=1)
        ax.set_axisbelow(True)
        for lado in ("top", "right", "left"):
            ax.spines[lado].set_visible(False)
        ax.spines["bottom"].set_color(GRADE)
        ax.tick_params(colors=TINTA_2, length=0)
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%d/%m"))
        if len(datas) > 1:
            margem = (datas[-1] - datas[0]) * 0.04
            ax.set_xlim(datas[0] - margem, datas[-1] + margem * 2.5)
        ax.xaxis.set_major_locator(mdates.AutoDateLocator(minticks=3, maxticks=7))

    # --- Grade por dia da semana -------------------------------------------
    ax = figura.add_subplot(grade[5])
    ax.set_xlim(-1.6, 7)
    ax.set_ylim(len(PERGUNTAS) + 0.2, -1.5)
    ax.axis("off")
    ax.text(-1.6, -1.25, "Média por dia da semana", fontsize=17, weight="bold", color=TINTA)
    ax.text(7, -1.25, "tom mais escuro = dia mais difícil", ha="right", fontsize=12, color=TINTA_2)

    medias = medias_por_dia(respostas)
    contagem_dia = {d: sum(1 for q, _ in respostas if q.weekday() == d) for d in range(7)}
    for d in range(7):
        ax.text(d + 0.5, -0.45, DIAS_CURTOS[d], ha="center", fontsize=13, weight="bold", color=TINTA)
        ax.text(d + 0.5, -0.12, f"({contagem_dia[d]})", ha="center", fontsize=11, color=TINTA_2)

    for linha, p in enumerate(PERGUNTAS):
        ax.text(-0.1, linha + 0.5, p.rotulo, ha="right", va="center", fontsize=14, color=TINTA)
        for d in range(7):
            valor = medias[p.chave].get(d)
            if valor is None:
                cor, texto, cor_texto = VAZIO, "—", TINTA_2
            else:
                nivel = _dificuldade(p.chave, valor[0])
                indice = min(len(RAMPA) - 1, round(nivel * (len(RAMPA) - 1)))
                cor = RAMPA[indice]
                texto = _fmt(valor[0])
                cor_texto = "#FFFFFF" if indice >= 3 else TINTA
            ax.add_patch(plt.Rectangle((d + 0.04, linha + 0.06), 0.92, 0.88,
                                       facecolor=cor, edgecolor=FUNDO, linewidth=2))
            ax.text(d + 0.5, linha + 0.5, texto, ha="center", va="center",
                    fontsize=15, weight="bold", color=cor_texto)

    caminho.parent.mkdir(parents=True, exist_ok=True)
    figura.savefig(caminho, format="jpg", facecolor=FUNDO, pil_kwargs={"quality": 90})
    plt.close(figura)
    return caminho


def resumo_texto(paciente: Paciente, respostas) -> str:
    if not respostas:
        return f"{paciente.nome} ainda não respondeu nenhuma pesquisa."

    inicio, fim = respostas[0][0], respostas[-1][0]
    linhas = [
        f"*{paciente.nome}*" + (f" ({paciente.apelido})" if paciente.apelido else ""),
        f"{_qtd(len(respostas))}, de {inicio:%d/%m} a {fim:%d/%m}.",
        "",
        "*Médias*",
    ]
    medias = medias_por_dia(respostas)
    for p in PERGUNTAS:
        notas = [d[p.chave] for _, d in respostas if isinstance(d.get(p.chave), int)]
        if not notas:
            continue
        linha = f"{p.rotulo}: {_fmt(mean(notas))}"
        dias = medias[p.chave]
        if len(dias) >= 2:
            pior = max(dias, key=lambda d: _dificuldade(p.chave, dias[d][0]))
            linha += f" · dia mais difícil: {DIAS_SEMANA[pior]} ({_fmt(dias[pior][0])})"
        linhas.append(linha)

    ultima_q, ultima = respostas[-1]
    linhas += ["", f"*Última resposta* ({ultima_q:%d/%m})"]
    linhas.append(" · ".join(f"{p.rotulo} {ultima.get(p.chave, '—')}" for p in PERGUNTAS))

    comentarios = [(q, d["comentario"]) for q, d in respostas if d.get("comentario")][-3:]
    if comentarios:
        linhas += ["", "*Comentários recentes*"]
        linhas += [f"{q:%d/%m}: “{c}”" for q, c in comentarios]
    return "\n".join(linhas)


def enviar_relatorio(db: Session, paciente: Paciente, remetente: Remetente | None = None,
                     marca: str | None = None) -> bool:
    respostas = respostas_de(db, paciente)
    marca = marca or datetime.now().strftime("%Y%m%d%H%M%S%f")
    destino = config.TELEFONE_PROFISSIONAL
    texto = resumo_texto(paciente, respostas)

    if not respostas:
        return despachar(db, f"relatorio:{paciente.id}:{marca}", destino, Mensagem("resposta", texto), remetente)

    caminho = gerar_imagem(paciente, respostas, config.OUTBOX_DIR / f"relatorio-{paciente.codigo}-{marca}.jpg")
    enviou = despachar(
        db, f"relatorio:{paciente.id}:{marca}", destino,
        Mensagem("resposta", f"Relatório de {paciente.nome}", imagem=caminho), remetente,
    )
    despachar(db, f"relatorio_texto:{paciente.id}:{marca}", destino, Mensagem("resposta", texto), remetente)

    # Fora do modo de teste, a imagem com o nome real não fica no disco do servidor.
    if config.WHATSAPP_MODO != "console":
        caminho.unlink(missing_ok=True)
    return enviou
