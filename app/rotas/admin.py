"""Páginas de administração, protegidas por login.

Mostram pacientes só por apelido e código. Nome real e telefone ficam no
WhatsApp dela e na planilha da pesquisa, não aqui.
"""
from __future__ import annotations

from datetime import UTC, datetime, time

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import config
from ..disponibilidade import listar_vagas
from ..imagem_agenda import gerar_imagem
from ..models import Bloqueio, MensagemEnviada, RegraDisponibilidade, Sessao, StatusSessao
from ..notificacoes import enviar_resumo_agenda
from ..seguranca import destino_seguro, exigir_login, ip_do_cliente, limitador, senha_confere, senha_padrao_em_uso
from ..tempo import DIAS_SEMANA, agora_local, formatar_completo, para_local
from ..web import obter_db, templates

rotas = APIRouter()
protegidas = APIRouter(dependencies=[Depends(exigir_login)])


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------

@rotas.get("/", include_in_schema=False)
def raiz():
    return RedirectResponse("/entrar")


@rotas.get("/entrar", response_class=HTMLResponse)
def pagina_entrar(request: Request, proximo: str = Query(default="/painel")):
    return templates.TemplateResponse(
        request, "entrar.html",
        {"config": config, "proximo": destino_seguro(proximo), "erro": None,
         "senha_padrao": senha_padrao_em_uso()},
    )


@rotas.post("/entrar", response_class=HTMLResponse)
def entrar(request: Request, senha: str = Form(...), proximo: str = Form(default="/painel")):
    contexto = {"config": config, "proximo": destino_seguro(proximo), "senha_padrao": senha_padrao_em_uso()}
    if not limitador.permitir(f"login:{ip_do_cliente(request)}", 5, 900):
        return templates.TemplateResponse(
            request, "entrar.html", {**contexto, "erro": "Muitas tentativas. Espere 15 minutos."},
            status_code=429,
        )
    if not senha_confere(senha):
        return templates.TemplateResponse(
            request, "entrar.html", {**contexto, "erro": "Senha incorreta."}, status_code=401
        )
    request.session.clear()
    request.session["admin"] = True
    return RedirectResponse(destino_seguro(proximo), status_code=303)


@rotas.get("/sair")
def sair(request: Request):
    request.session.clear()
    return RedirectResponse("/entrar", status_code=303)


# ---------------------------------------------------------------------------
# Painel
# ---------------------------------------------------------------------------

@protegidas.get("/painel", response_class=HTMLResponse)
def painel(request: Request, db: Session = Depends(obter_db)):
    proximas = db.scalars(
        select(Sessao)
        .where(Sessao.status.in_([StatusSessao.AGENDADA, StatusSessao.CONFIRMADA]))
        .order_by(Sessao.inicio)
    ).all()
    linhas = [
        {"id": s.id, "quando": formatar_completo(s.inicio), "paciente": s.paciente.rotulo,
         "codigo": s.paciente.codigo or "—", "status": s.status.value, "origem": s.origem or "—"}
        for s in proximas
    ]
    return templates.TemplateResponse(request, "painel.html", {"linhas": linhas, "config": config})


@protegidas.post("/painel/sessao/{sessao_id}")
def mudar_status(sessao_id: int, novo_status: str = Form(...), db: Session = Depends(obter_db)):
    sessao = db.get(Sessao, sessao_id)
    if sessao is None:
        raise HTTPException(404, "Sessão não encontrada.")
    try:
        sessao.status = StatusSessao(novo_status)
    except ValueError as erro:
        raise HTTPException(400, "Status inválido.") from erro
    db.commit()
    return RedirectResponse("/painel", status_code=303)


@protegidas.get("/agenda.jpg")
def agenda_jpg(db: Session = Depends(obter_db)):
    caminho = gerar_imagem(db, config.OUTBOX_DIR / "agenda-previa.jpg", anonima=True)
    return FileResponse(caminho, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@protegidas.post("/painel/resumo")
def forcar_resumo(db: Session = Depends(obter_db)):
    enviar_resumo_agenda(db, marca=agora_local().strftime("%Y%m%d-%H%M%S"))
    return RedirectResponse("/painel", status_code=303)


# ---------------------------------------------------------------------------
# Configuração remota
# ---------------------------------------------------------------------------

@protegidas.get("/config", response_class=HTMLResponse)
def pagina_config(request: Request, db: Session = Depends(obter_db)):
    from ..monitor import diagnosticar

    regras = db.scalars(
        select(RegraDisponibilidade).order_by(RegraDisponibilidade.dia_semana, RegraDisponibilidade.hora_inicio)
    ).all()
    bloqueios = db.scalars(select(Bloqueio).order_by(Bloqueio.inicio)).all()
    hoje = agora_local().date()
    tudo_bem, problemas = diagnosticar()
    vagas = listar_vagas(db)
    ultimas = db.scalars(select(MensagemEnviada).order_by(MensagemEnviada.id.desc()).limit(15)).all()

    return templates.TemplateResponse(
        request, "config.html",
        {
            "config": config,
            "dias_semana": DIAS_SEMANA,
            "regras": [{"id": r.id, "dia": DIAS_SEMANA[r.dia_semana], "inicio": r.hora_inicio,
                        "fim": r.hora_fim, "ativa": r.ativa} for r in regras],
            "bloqueios": [{"id": b.id,
                           "inicio": para_local(b.inicio).strftime("%d/%m/%Y %H:%M"),
                           "fim": para_local(b.fim).strftime("%d/%m/%Y %H:%M"),
                           "motivo": b.motivo or "—",
                           "passado": para_local(b.fim).date() < hoje} for b in bloqueios],
            "tudo_bem": tudo_bem,
            "problemas": problemas,
            "total_vagas": len(vagas),
            "proxima_vaga": formatar_completo(vagas[0].inicio) if vagas else None,
            "mensagens": [{"quando": para_local(m.enviada_em).strftime("%d/%m %H:%M"), "tipo": m.tipo,
                           "destino": m.destinatario, "sucesso": m.sucesso,
                           "detalhe": (m.detalhe or "")[:120]} for m in ultimas],
        },
    )


@protegidas.post("/config/regra")
def criar_regra(dia_semana: int = Form(...), hora_inicio: str = Form(...), hora_fim: str = Form(...),
                db: Session = Depends(obter_db)):
    if not (0 <= dia_semana <= 6) or hora_inicio >= hora_fim:
        raise HTTPException(400, "Confira o dia e se a hora de início vem antes da hora de fim.")
    db.add(RegraDisponibilidade(dia_semana=dia_semana, hora_inicio=hora_inicio, hora_fim=hora_fim))
    db.commit()
    return RedirectResponse("/config", status_code=303)


@protegidas.post("/config/regra/{regra_id}/remover")
def remover_regra(regra_id: int, db: Session = Depends(obter_db)):
    regra = db.get(RegraDisponibilidade, regra_id)
    if regra is not None:
        db.delete(regra)
        db.commit()
    return RedirectResponse("/config", status_code=303)


@protegidas.post("/config/bloqueio")
def criar_bloqueio(data_inicio: str = Form(...), data_fim: str = Form(...), motivo: str = Form(default=""),
                   db: Session = Depends(obter_db)):
    tz = config.tz()
    try:
        d_ini = datetime.strptime(data_inicio, "%Y-%m-%d").date()
        d_fim = datetime.strptime(data_fim, "%Y-%m-%d").date()
    except ValueError as erro:
        raise HTTPException(400, "Data inválida.") from erro
    if d_fim < d_ini:
        raise HTTPException(400, "A data final precisa ser igual ou depois da inicial.")
    db.add(Bloqueio(
        inicio=datetime.combine(d_ini, time(0, 0), tzinfo=tz).astimezone(UTC),
        fim=datetime.combine(d_fim, time(23, 59, 59), tzinfo=tz).astimezone(UTC),
        motivo=motivo[:160] or None,
    ))
    db.commit()
    return RedirectResponse("/config", status_code=303)


@protegidas.post("/config/bloqueio/{bloqueio_id}/remover")
def remover_bloqueio(bloqueio_id: int, db: Session = Depends(obter_db)):
    bloqueio = db.get(Bloqueio, bloqueio_id)
    if bloqueio is not None:
        db.delete(bloqueio)
        db.commit()
    return RedirectResponse("/config", status_code=303)


@rotas.get("/saude")
def saude():
    """Público, para monitor externo (UptimeRobot). Não detalha os problemas."""
    from ..monitor import diagnosticar

    tudo_bem, _ = diagnosticar()
    return JSONResponse({"ok": tudo_bem}, status_code=200 if tudo_bem else 503)
