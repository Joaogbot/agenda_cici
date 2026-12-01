"""As duas planilhas.

**Contatos** (você e ela acessam): código, apelido e as caixinhas
"Recebe avisos" e "Participa da pesquisa". Nenhum nome real, nenhum telefone.

**Pesquisa** (só ela acessa): nome real, frequência da pesquisa, a caixinha
"Pedir relatório" e o histórico das respostas.

Regra de quem manda em cada coluna, para nunca haver dúvida:

- Colunas de preferência (as caixinhas e a frequência) moram na planilha.
  A sincronização lê a planilha e atualiza o banco. A exceção é quando ela
  muda algo por comando no WhatsApp: aí `Paciente.ajuste_local` fica True e,
  na próxima sincronização, o banco vence e escreve na planilha.
- Colunas informativas (código, apelido, nome, contagem de respostas) moram no
  banco e são sempre reescritas.
- A aba de respostas só recebe linhas novas; nada é apagado.

A planilha é reescrita a cada sincronização. Se alguém editar uma caixinha
exatamente no segundo entre a leitura e a escrita, essa edição se perde — com
uma sincronização a cada poucos minutos, é um risco aceitável e conhecido.
"""
from __future__ import annotations

import csv
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import config
from .models import Paciente, RespostaPesquisa
from .pacientes import garantir_codigo, normalizar_texto
from .pesquisa import FREQUENCIAS, PERGUNTAS, ler_resposta, normalizar_frequencia, rotulo_frequencia
from .tempo import DIAS_SEMANA, agora_local, para_local

log = logging.getLogger("planilhas")

CONTATOS = "contatos"
PESQUISA = "pesquisa"

ABA_CONTATOS = "Contatos"
ABA_PACIENTES = "Pacientes"
ABA_RESPOSTAS = "Respostas"

COLUNAS_CONTATOS = ["Código", "Apelido", "Recebe avisos", "Participa da pesquisa",
                    "Aceitou avisos no cadastro", "Desde"]
COLUNAS_PACIENTES = ["Código", "Nome", "Apelido", "Frequência", "Pedir relatório",
                     "Respostas", "Última resposta"]
COLUNAS_RESPOSTAS = (["Data", "Dia da semana", "Código", "Nome"]
                     + [p.rotulo for p in PERGUNTAS] + ["Comentário", "Atenção"])

VERDADEIRO = {"true", "verdadeiro", "sim", "x", "1", "✓", "yes"}


def marcado(valor) -> bool:
    if isinstance(valor, bool):
        return valor
    return normalizar_texto(str(valor)) in VERDADEIRO


# ---------------------------------------------------------------------------
# Onde as planilhas moram
# ---------------------------------------------------------------------------

class Backend:
    def ler(self, planilha: str, aba: str) -> list[list[str]]:
        raise NotImplementedError

    def escrever(self, planilha: str, aba: str, linhas: list[list]) -> None:
        raise NotImplementedError

    def acrescentar(self, planilha: str, aba: str, linhas: list[list]) -> None:
        raise NotImplementedError


class BackendLocal(Backend):
    """Arquivos CSV em dados/planilhas/. Para testar sem conta Google:
    abra o CSV, troque FALSE por TRUE, e veja o sistema reagir."""

    def __init__(self, pasta: Path | None = None) -> None:
        self.pasta = pasta or (config.DADOS_DIR / "planilhas")
        self.pasta.mkdir(parents=True, exist_ok=True)

    def _arquivo(self, planilha: str, aba: str) -> Path:
        return self.pasta / f"{planilha} - {aba}.csv"

    @staticmethod
    def _celula(valor) -> str:
        if isinstance(valor, bool):
            return "TRUE" if valor else "FALSE"
        return "" if valor is None else str(valor)

    def ler(self, planilha, aba):
        arquivo = self._arquivo(planilha, aba)
        if not arquivo.exists():
            return []
        with arquivo.open(encoding="utf-8", newline="") as f:
            return list(csv.reader(f))

    def escrever(self, planilha, aba, linhas):
        with self._arquivo(planilha, aba).open("w", encoding="utf-8", newline="") as f:
            csv.writer(f).writerows([[self._celula(c) for c in linha] for linha in linhas])

    def acrescentar(self, planilha, aba, linhas):
        existentes = self.ler(planilha, aba)
        with self._arquivo(planilha, aba).open("a", encoding="utf-8", newline="") as f:
            escritor = csv.writer(f)
            if not existentes:
                escritor.writerow(COLUNAS_RESPOSTAS)
            escritor.writerows([[self._celula(c) for c in linha] for linha in linhas])


class BackendGoogle(Backend):
    """Google Planilhas por conta de serviço.

    Cada planilha precisa estar compartilhada com o e-mail da conta de serviço
    (como Editor). A planilha da pesquisa fica na conta dela e é compartilhada
    só com essa conta de serviço — você não precisa estar na lista.
    """

    COLUNAS_CAIXINHA = {
        ABA_CONTATOS: ["Recebe avisos", "Participa da pesquisa"],
        ABA_PACIENTES: ["Pedir relatório"],
    }
    COLUNAS_LISTA = {ABA_PACIENTES: ("Frequência", [rotulo_frequencia(f) for f in FREQUENCIAS])}

    def __init__(self) -> None:
        import gspread  # importado aqui para o resto do sistema não depender dele

        self._gspread = gspread
        self._gc = gspread.service_account(filename=config.GOOGLE_CREDENCIAIS)
        self._ids = {CONTATOS: config.PLANILHA_CONTATOS_ID, PESQUISA: config.PLANILHA_PESQUISA_ID}
        self._formatadas: set[tuple[str, str]] = set()

    def _aba(self, planilha: str, aba: str):
        documento = self._gc.open_by_key(self._ids[planilha])
        try:
            return documento.worksheet(aba)
        except self._gspread.WorksheetNotFound:
            return documento.add_worksheet(title=aba, rows=500, cols=12)

    def _formatar(self, ws, aba: str, cabecalho: list[str]) -> None:
        """Uma vez por processo: cabeçalho em negrito e congelado, caixinhas e lista."""
        if (ws.spreadsheet.id, aba) in self._formatadas:
            return
        pedidos = []

        def faixa(coluna: int) -> dict:
            return {"sheetId": ws.id, "startRowIndex": 1, "endRowIndex": 500,
                    "startColumnIndex": coluna, "endColumnIndex": coluna + 1}

        for nome in self.COLUNAS_CAIXINHA.get(aba, []):
            if nome in cabecalho:
                pedidos.append({"setDataValidation": {
                    "range": faixa(cabecalho.index(nome)),
                    "rule": {"condition": {"type": "BOOLEAN"}, "showCustomUi": True}}})
        if aba in self.COLUNAS_LISTA:
            nome, opcoes = self.COLUNAS_LISTA[aba]
            if nome in cabecalho:
                pedidos.append({"setDataValidation": {
                    "range": faixa(cabecalho.index(nome)),
                    "rule": {"condition": {"type": "ONE_OF_LIST",
                                           "values": [{"userEnteredValue": o} for o in opcoes]},
                             "showCustomUi": True, "strict": True}}})
        if pedidos:
            ws.spreadsheet.batch_update({"requests": pedidos})
        ws.freeze(rows=1)
        ws.format("1:1", {"textFormat": {"bold": True}})
        self._formatadas.add((ws.spreadsheet.id, aba))

    def ler(self, planilha, aba):
        return self._aba(planilha, aba).get_all_values()

    def escrever(self, planilha, aba, linhas):
        ws = self._aba(planilha, aba)
        ws.clear()  # limpa valores; as caixinhas (validação) continuam
        ws.update(values=linhas, range_name="A1", value_input_option="USER_ENTERED")
        if linhas:
            self._formatar(ws, aba, [str(c) for c in linhas[0]])

    def acrescentar(self, planilha, aba, linhas):
        ws = self._aba(planilha, aba)
        if not ws.get_all_values():
            ws.update(values=[COLUNAS_RESPOSTAS], range_name="A1")
            self._formatar(ws, aba, COLUNAS_RESPOSTAS)
        ws.append_rows(linhas, value_input_option="USER_ENTERED")


def obter_backend() -> Backend | None:
    if config.PLANILHAS_MODO == "google":
        return BackendGoogle()
    if config.PLANILHAS_MODO == "local":
        return BackendLocal()
    return None


# ---------------------------------------------------------------------------
# Sincronização
# ---------------------------------------------------------------------------

@dataclass
class Estado:
    """Para o monitor saber se a planilha parou de sincronizar."""

    ultima_ok: datetime | None = None
    ultimo_erro: str | None = None


estado = Estado()


@dataclass
class Resultado:
    pacientes: int = 0
    respostas_exportadas: int = 0
    relatorios: list[str] = field(default_factory=list)


def _por_codigo(linhas: list[list[str]]) -> dict[str, dict[str, str]]:
    """Transforma a tabela lida em {código: {coluna: valor}}."""
    if not linhas:
        return {}
    cabecalho = [c.strip() for c in linhas[0]]
    saida = {}
    for linha in linhas[1:]:
        registro = {cabecalho[i]: (linha[i] if i < len(linha) else "") for i in range(len(cabecalho))}
        codigo = registro.get("Código", "").strip().upper()
        if codigo:
            saida[codigo] = registro
    return saida


def _ordem(p: Paciente) -> int:
    return p.id


def sincronizar(
    db: Session,
    backend: Backend,
    ao_pedir_relatorio: Callable[[Paciente], bool] | None = None,
) -> Resultado:
    resultado = Resultado()
    pacientes = sorted(db.scalars(select(Paciente)).all(), key=_ordem)
    for p in pacientes:
        garantir_codigo(db, p)

    # --- Contatos --------------------------------------------------------
    lidos = _por_codigo(backend.ler(CONTATOS, ABA_CONTATOS))
    linhas = [COLUNAS_CONTATOS]
    for p in pacientes:
        registro = lidos.get(p.codigo)
        if registro is not None and not p.ajuste_local:
            p.recebe_avisos = marcado(registro.get("Recebe avisos", ""))
            p.participa_pesquisa = marcado(registro.get("Participa da pesquisa", ""))
        linhas.append([
            p.codigo, p.apelido or "", p.recebe_avisos, p.participa_pesquisa,
            "sim" if p.aceita_avisos else "não",
            para_local(p.criado_em).strftime("%d/%m/%Y"),
        ])
    backend.escrever(CONTATOS, ABA_CONTATOS, linhas)

    # --- Pacientes da pesquisa (só ela vê) ------------------------------
    lidos = _por_codigo(backend.ler(PESQUISA, ABA_PACIENTES))
    pedidos: list[Paciente] = []
    for p in pacientes:
        registro = lidos.get(p.codigo)
        if registro is None or p.ajuste_local:
            continue
        frequencia = normalizar_frequencia(registro.get("Frequência", ""))
        if frequencia:
            p.frequencia_pesquisa = frequencia
        if marcado(registro.get("Pedir relatório", "")):
            pedidos.append(p)

    for p in pedidos:
        enviado = ao_pedir_relatorio(p) if ao_pedir_relatorio else False
        if enviado:
            resultado.relatorios.append(p.codigo)

    respostas = db.scalars(select(RespostaPesquisa).order_by(RespostaPesquisa.respondida_em)).all()
    contagem: dict[int, list[RespostaPesquisa]] = {}
    for r in respostas:
        contagem.setdefault(r.paciente_id, []).append(r)

    linhas = [COLUNAS_PACIENTES]
    for p in pacientes:
        dela = contagem.get(p.id, [])
        ultima = para_local(dela[-1].respondida_em).strftime("%d/%m/%Y") if dela else ""
        # Pedido atendido volta a ficar desmarcado. Pedido que falhou continua
        # marcado e é tentado de novo na próxima sincronização.
        pedir = p in pedidos and p.codigo not in resultado.relatorios
        linhas.append([
            p.codigo, p.nome, p.apelido or "", rotulo_frequencia(p.frequencia_pesquisa),
            pedir, len(dela), ultima,
        ])
    backend.escrever(PESQUISA, ABA_PACIENTES, linhas)

    # --- Respostas novas -------------------------------------------------
    novas = [r for r in respostas if not r.exportada]
    if novas:
        linhas = []
        for r in novas:
            dados = ler_resposta(r)
            quando = para_local(r.respondida_em)
            linhas.append(
                [quando.strftime("%d/%m/%Y %H:%M"), DIAS_SEMANA[quando.weekday()],
                 r.paciente.codigo, r.paciente.nome]
                + [dados.get(p.chave, "") for p in PERGUNTAS]
                + [dados.get("comentario") or "", "sim" if r.atencao else ""]
            )
        backend.acrescentar(PESQUISA, ABA_RESPOSTAS, linhas)
        for r in novas:
            r.exportada = True
        resultado.respostas_exportadas = len(novas)

    for p in pacientes:
        p.ajuste_local = False
    db.commit()

    resultado.pacientes = len(pacientes)
    return resultado


def sincronizar_com_registro(db: Session, backend: Backend, ao_pedir_relatorio=None) -> Resultado | None:
    """Versão para o agendador: nunca levanta exceção, registra o estado."""
    try:
        resultado = sincronizar(db, backend, ao_pedir_relatorio)
    except Exception as erro:  # noqa: BLE001
        db.rollback()
        estado.ultimo_erro = f"{type(erro).__name__}"
        log.error("Sincronização das planilhas falhou: %s", type(erro).__name__)
        return None
    estado.ultima_ok = agora_local()
    estado.ultimo_erro = None
    return resultado
