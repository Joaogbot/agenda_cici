"""Configuração central. Tudo vem de variáveis de ambiente (arquivo .env)."""
import os
from pathlib import Path
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    env_file = BASE_DIR / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        chave, valor = line.split("=", 1)
        os.environ.setdefault(chave.strip(), valor.strip().strip('"').strip("'"))


_load_dotenv()


def _env(chave: str, padrao: str) -> str:
    return os.environ.get(chave, padrao)


def _env_int(chave: str, padrao: int) -> int:
    try:
        return int(os.environ.get(chave, padrao))
    except ValueError:
        return padrao


def _env_bool(chave: str, padrao: bool) -> bool:
    valor = os.environ.get(chave)
    if valor is None:
        return padrao
    return valor.strip().lower() in {"1", "true", "sim", "yes", "on"}


class Config:
    # --- Identidade do consultório -----------------------------------------
    NOME_PROFISSIONAL = _env("NOME_PROFISSIONAL", "Dra. Marisa Andrade")
    CRP = _env("CRP", "CRP 00/000000")
    APRESENTACAO = _env(
        "APRESENTACAO",
        "Atendimento psicológico online, com hora marcada e sigilo garantido.",
    )

    # --- Fuso e agenda ------------------------------------------------------
    TIMEZONE = _env("TIMEZONE", "America/Sao_Paulo")
    DURACAO_SESSAO_MIN = _env_int("DURACAO_SESSAO_MIN", 50)
    INTERVALO_ENTRE_SESSOES_MIN = _env_int("INTERVALO_ENTRE_SESSOES_MIN", 10)
    ANTECEDENCIA_MINIMA_HORAS = _env_int("ANTECEDENCIA_MINIMA_HORAS", 4)
    HORIZONTE_DIAS = _env_int("HORIZONTE_DIAS", 21)

    # Horários do resumo da agenda enviado para ela. Fixos, nunca de madrugada.
    HORARIOS_RESUMO = [
        int(h) for h in _env("HORARIOS_RESUMO", "7,13,20").split(",") if h.strip()
    ]

    # --- Endereço e acesso --------------------------------------------------
    BASE_URL = _env("BASE_URL", "http://localhost:8000")

    # Senha das páginas /painel e /config. Troque antes de colocar no ar.
    ADMIN_SENHA = _env("ADMIN_SENHA", "troque-esta-senha")

    # Assina o cookie de login. Vazio = um valor novo a cada reinício
    # (funciona, mas desloga você sempre que o servidor reinicia).
    SECRET_KEY = _env("SECRET_KEY", "")

    # --- Marcação pelo WhatsApp ---------------------------------------------
    # Número do assistente (o chip novo), só dígitos. Vai na mensagem que ela
    # encaminha para quem quer marcar.
    TELEFONE_ASSISTENTE = _env("TELEFONE_ASSISTENTE", "")
    HORARIOS_POR_MENSAGEM = _env_int("HORARIOS_POR_MENSAGEM", 6)
    # Uma conversa parada há mais que isso recomeça do zero.
    CONVERSA_VALIDADE_HORAS = _env_int("CONVERSA_VALIDADE_HORAS", 6)
    # Proteção contra abuso: consultas futuras por telefone e números novos
    # que podem começar uma marcação por hora.
    MARCACOES_ATIVAS_POR_TELEFONE = _env_int("MARCACOES_ATIVAS_POR_TELEFONE", 2)
    NOVOS_CONTATOS_POR_HORA = _env_int("NOVOS_CONTATOS_POR_HORA", 15)

    # --- WhatsApp -----------------------------------------------------------
    # console   = grava em outbox/ e imprime no terminal (para testar)
    # evolution = Evolution API, sem custo por mensagem (não oficial)
    # cloudapi  = Cloud API oficial da Meta (paga por template)
    WHATSAPP_MODO = _env("WHATSAPP_MODO", "console")

    # Evolution API
    EVOLUTION_URL = _env("EVOLUTION_URL", "http://localhost:8080")
    EVOLUTION_API_KEY = _env("EVOLUTION_API_KEY", "")
    EVOLUTION_INSTANCIA = _env("EVOLUTION_INSTANCIA", "consultorio")

    # Parte secreta da URL do webhook: /webhook/evolution/<WEBHOOK_SEGREDO>.
    # Quem não sabe o segredo não consegue fingir ser ela.
    WEBHOOK_SEGREDO = _env("WEBHOOK_SEGREDO", "")

    # Cloud API oficial (alternativa paga)
    WHATSAPP_TOKEN = _env("WHATSAPP_TOKEN", "")
    WHATSAPP_PHONE_NUMBER_ID = _env("WHATSAPP_PHONE_NUMBER_ID", "")
    WHATSAPP_API_VERSION = _env("WHATSAPP_API_VERSION", "v21.0")
    META_APP_SECRET = _env("META_APP_SECRET", "")
    META_VERIFY_TOKEN = _env("META_VERIFY_TOKEN", "")
    IDIOMA_TEMPLATE = _env("IDIOMA_TEMPLATE", "pt_BR")

    # Pausa entre um envio e outro no aviso coletivo, em segundos.
    # Mandar tudo de uma vez é o que mais leva número a ser banido.
    AVISO_PAUSA_MIN = _env_int("AVISO_PAUSA_MIN", 5)
    AVISO_PAUSA_MAX = _env_int("AVISO_PAUSA_MAX", 12)

    # --- Pessoas ------------------------------------------------------------
    # WhatsApp PESSOAL dela, só dígitos, com 55 e DDD.
    TELEFONE_PROFISSIONAL = _env("TELEFONE_PROFISSIONAL", "5511999999999")

    # Alertas para quem cuida do sistema. O Telegram é recomendado: se o
    # WhatsApp do assistente cair, o alerta não pode depender dele.
    TELEGRAM_BOT_TOKEN = _env("TELEGRAM_BOT_TOKEN", "")
    TELEGRAM_CHAT_ID = _env("TELEGRAM_CHAT_ID", "")
    TELEFONE_ADMIN = _env("TELEFONE_ADMIN", "")
    MONITOR_INTERVALO_MIN = _env_int("MONITOR_INTERVALO_MIN", 30)
    # O monitor testa o próprio processo por dentro. O endereço público (com
    # HTTPS) fica a cargo de um monitor externo, como o UptimeRobot.
    MONITOR_URL = _env("MONITOR_URL", "http://127.0.0.1:8000")

    # --- Planilhas ----------------------------------------------------------
    # desligado = o banco é a única fonte
    # local     = arquivos CSV em dados/planilhas (para testar sem Google)
    # google    = Google Planilhas, por conta de serviço
    PLANILHAS_MODO = _env("PLANILHAS_MODO", "desligado")
    GOOGLE_CREDENCIAIS = _env("GOOGLE_CREDENCIAIS", str(BASE_DIR / "credenciais-google.json"))
    PLANILHA_CONTATOS_ID = _env("PLANILHA_CONTATOS_ID", "")
    PLANILHA_PESQUISA_ID = _env("PLANILHA_PESQUISA_ID", "")
    PLANILHAS_SYNC_MIN = _env_int("PLANILHAS_SYNC_MIN", 5)

    # --- Pesquisa de humor --------------------------------------------------
    PESQUISA_HORA = _env_int("PESQUISA_HORA", 19)
    PESQUISA_VALIDADE_DIAS = _env_int("PESQUISA_VALIDADE_DIAS", 3)

    # Chave que cifra as respostas no banco. Gere com:
    #   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    # Se perder esta chave, as respostas guardadas ficam ilegíveis.
    DADOS_CHAVE = _env("DADOS_CHAVE", "")

    # --- Banco e pastas -----------------------------------------------------
    DATABASE_URL = _env("DATABASE_URL", f"sqlite:///{BASE_DIR / 'agenda.db'}")
    OUTBOX_DIR = BASE_DIR / "outbox"
    DADOS_DIR = BASE_DIR / "dados"

    # Em produção os logs registram que algo foi enviado, nunca o conteúdo.
    LOG_CONTEUDO = _env_bool("LOG_CONTEUDO", False)

    # Métodos de instância, não de classe: leem o valor que estiver no objeto,
    # inclusive quando um teste troca uma configuração.
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.TIMEZONE)

    def link_assistente(self) -> str | None:
        """Abre a conversa com o assistente já com o texto escrito. Não é uma
        página: no celular, o link abre direto o WhatsApp."""
        if not self.TELEFONE_ASSISTENTE:
            return None
        return f"https://wa.me/{self.TELEFONE_ASSISTENTE}?text=Oi%2C%20quero%20marcar%20uma%20consulta"

    def usa_https(self) -> bool:
        return self.BASE_URL.startswith("https://")


config = Config()
