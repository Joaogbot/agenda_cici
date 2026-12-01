"""Desenha a agenda da semana como uma imagem JPG.

Feita para ser lida no celular, de relance: fonte grande, contraste alto,
uma linha por dia. É o que chega três vezes por dia no WhatsApp dela.
"""
from __future__ import annotations

from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import RegraDisponibilidade, Sessao, StatusSessao
from .tempo import DIAS_CURTOS, MESES, agora_local, formatar_hora, para_local

# Paleta: verde profundo sobre papel claro, dourado só para o dia de hoje.
PAPEL = "#F3F5F2"
TINTA = "#15302A"
VERDE = "#2F6F5E"
VERDE_CLARO = "#DCE8E2"
CINZA = "#788A84"
DOURADO = "#B0781F"
VERMELHO = "#A33B2A"
BRANCO = "#FFFFFF"

LARGURA = 1080
MARGEM = 56

FONTES = {
    "bold": "DejaVuSans-Bold.ttf",
    "regular": "DejaVuSans.ttf",
    "serif_bold": "DejaVuSerif-Bold.ttf",
}


@lru_cache(maxsize=1)
def _pasta_de_fontes() -> Path:
    """As fontes DejaVu vêm junto com o matplotlib, então funcionam em qualquer
    sistema (Windows, Mac, Linux, Docker) sem instalar nada."""
    import matplotlib

    return Path(matplotlib.get_data_path()) / "fonts" / "ttf"


def _fonte(nome: str, tamanho: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(_pasta_de_fontes() / FONTES[nome]), tamanho)


def _primeiro_nome(nome_completo: str) -> str:
    partes = nome_completo.strip().split()
    if not partes:
        return "—"
    if len(partes) == 1:
        return partes[0]
    return f"{partes[0]} {partes[1][0]}."


def sessoes_da_semana(db: Session, dias: int = 7) -> dict[str, list[Sessao]]:
    """Agrupa as sessões dos próximos dias por data local (chave 'YYYY-MM-DD')."""
    inicio = agora_local().replace(hour=0, minute=0, second=0, microsecond=0)
    fim = inicio + timedelta(days=dias)

    sessoes = db.scalars(
        select(Sessao)
        # O filtro de data é feito abaixo, já no fuso dela: o SQLite não guarda
        # fuso e comparar no banco daria resultado diferente conforme o servidor.
        .where(Sessao.status.in_([StatusSessao.AGENDADA, StatusSessao.CONFIRMADA]))
        .order_by(Sessao.inicio)
    ).all()

    agrupadas: dict[str, list[Sessao]] = {}
    for s in sessoes:
        local = para_local(s.inicio)
        if not (inicio <= local < fim):
            continue
        agrupadas.setdefault(local.strftime("%Y-%m-%d"), []).append(s)
    return agrupadas


def dias_de_atendimento(db: Session) -> set[int]:
    """Dias da semana em que ela atende (0 = segunda)."""
    return {
        r.dia_semana
        for r in db.scalars(
            select(RegraDisponibilidade).where(RegraDisponibilidade.ativa.is_(True))
        ).all()
    }


def _altura_do_dia(qtd_sessoes: int) -> int:
    return 96 if qtd_sessoes == 0 else 76 + qtd_sessoes * 82


def gerar_imagem(db: Session, caminho_saida: str | Path, dias: int = 7, anonima: bool = False) -> Path:
    """`anonima=True` troca o nome pelo apelido/código: é a versão do painel do administrador."""
    agrupadas = sessoes_da_semana(db, dias)
    atende_em = dias_de_atendimento(db)
    hoje = agora_local().replace(hour=0, minute=0, second=0, microsecond=0)

    # ---- calcula a altura total antes de desenhar --------------------------
    topo = 300
    altura = topo
    for i in range(dias):
        dia = hoje + timedelta(days=i)
        altura += _altura_do_dia(len(agrupadas.get(dia.strftime("%Y-%m-%d"), []))) + 16
    altura += 120  # rodapé com a legenda

    img = Image.new("RGB", (LARGURA, altura), PAPEL)
    d = ImageDraw.Draw(img)

    # ---- cabeçalho ---------------------------------------------------------
    d.rectangle([0, 0, LARGURA, 232], fill=VERDE)
    d.text((MARGEM, 56), "SUA SEMANA", font=_fonte("bold", 34), fill="#9FD4C2")

    fim_periodo = hoje + timedelta(days=dias - 1)
    if hoje.month == fim_periodo.month:
        periodo = f"{hoje.day} a {fim_periodo.day} de {MESES[hoje.month - 1]}"
    else:
        periodo = (
            f"{hoje.day} de {MESES[hoje.month - 1]} a "
            f"{fim_periodo.day} de {MESES[fim_periodo.month - 1]}"
        )
    d.text((MARGEM, 104), periodo, font=_fonte("serif_bold", 62), fill=BRANCO)

    total = sum(len(v) for v in agrupadas.values())
    rotulo = "nenhuma sessão marcada" if total == 0 else (
        "1 sessão marcada" if total == 1 else f"{total} sessões marcadas"
    )
    d.text((MARGEM, 180), rotulo, font=_fonte("regular", 30), fill="#B9E0D2")

    atualizado = agora_local().strftime("%d/%m às %H:%M")
    caixa = d.textbbox((0, 0), atualizado, font=_fonte("regular", 26))
    d.text((LARGURA - MARGEM - caixa[2], 186), atualizado,
           font=_fonte("regular", 26), fill="#8FC7B4")

    # ---- um bloco por dia --------------------------------------------------
    y = topo
    for i in range(dias):
        dia = hoje + timedelta(days=i)
        chave = dia.strftime("%Y-%m-%d")
        sessoes = agrupadas.get(chave, [])
        alt = _altura_do_dia(len(sessoes))
        eh_hoje = i == 0

        cor_cartao = BRANCO if sessoes else "#EAEEEB"
        d.rounded_rectangle(
            [MARGEM, y, LARGURA - MARGEM, y + alt], radius=18, fill=cor_cartao
        )
        if eh_hoje:
            d.rounded_rectangle([MARGEM, y, MARGEM + 10, y + alt], radius=5, fill=DOURADO)

        # coluna da esquerda: dia da semana e número
        cor_dia = DOURADO if eh_hoje else (TINTA if sessoes else CINZA)
        d.text((MARGEM + 40, y + 30), DIAS_CURTOS[dia.weekday()],
               font=_fonte("bold", 30), fill=cor_dia)
        d.text((MARGEM + 40, y + 66), str(dia.day),
               font=_fonte("serif_bold", 46), fill=cor_dia)

        x_conteudo = MARGEM + 190
        d.line([x_conteudo - 32, y + 26, x_conteudo - 32, y + alt - 26],
               fill=VERDE_CLARO, width=3)

        if not sessoes:
            texto = "livre" if dia.weekday() in atende_em else "não atende"
            d.text((x_conteudo, y + 40), texto, font=_fonte("regular", 34), fill=CINZA)
        else:
            yy = y + 34
            for s in sessoes:
                confirmada = s.status == StatusSessao.CONFIRMADA
                cor_ponto = VERDE if confirmada else DOURADO

                d.text((x_conteudo, yy), formatar_hora(s.inicio),
                       font=_fonte("bold", 44), fill=TINTA)
                d.text((x_conteudo + 150, yy + 8),
                       s.paciente.rotulo if anonima else _primeiro_nome(s.paciente.nome),
                       font=_fonte("regular", 38), fill=TINTA)

                d.ellipse(
                    [LARGURA - MARGEM - 60, yy + 18, LARGURA - MARGEM - 40, yy + 38],
                    fill=cor_ponto,
                )
                yy += 82

        y += alt + 16

    # ---- rodapé: legenda ---------------------------------------------------
    y += 26
    d.ellipse([MARGEM, y + 6, MARGEM + 20, y + 26], fill=VERDE)
    d.text((MARGEM + 34, y), "confirmou", font=_fonte("regular", 28), fill=CINZA)
    d.ellipse([MARGEM + 250, y + 6, MARGEM + 270, y + 26], fill=DOURADO)
    d.text((MARGEM + 284, y), "aguardando confirmação",
           font=_fonte("regular", 28), fill=CINZA)

    caminho = Path(caminho_saida)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    img.save(caminho, "JPEG", quality=90, optimize=True)
    return caminho
