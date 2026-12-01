"""Envio pelo WhatsApp.

Três canais, mesma interface. O resto do sistema não sabe qual está em uso.

- console   : grava em outbox/ e imprime no terminal. Para testar sem nada.
- evolution : Evolution API (Baileys). Sem custo e sem templates, mas não é
              oficial: viola os termos da Meta e o número pode ser banido.
              É o canal escolhido para o consultório, com um chip dedicado.
- cloudapi  : Cloud API oficial da Meta. Confiável, mas cobra por template e
              exige template aprovado fora da janela de 24 horas.

Toda mensagem é uma `Mensagem`: um tipo, o texto pronto e os parâmetros.
Canais de texto livre usam o texto; a Cloud API usa o tipo para escolher o
template e os parâmetros para preenchê-lo.
"""
from __future__ import annotations

import base64
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import httpx

from .config import config
from .telefones import mascarar, mascarar_no_texto, normalizar

log = logging.getLogger("whatsapp")


class EnvioFalhou(Exception):
    pass


@dataclass
class Mensagem:
    tipo: str
    texto: str
    parametros: list[str] = field(default_factory=list)
    imagem: Path | None = None


class Remetente:
    def enviar(self, destino: str, mensagem: Mensagem) -> str:
        raise NotImplementedError

    # Atalhos para respostas dentro da conversa.
    def enviar_texto(self, destino: str, texto: str) -> str:
        return self.enviar(destino, Mensagem("resposta", texto))

    def enviar_imagem(self, destino: str, caminho: Path, legenda: str = "") -> str:
        return self.enviar(destino, Mensagem("resposta", legenda, imagem=Path(caminho)))


def _registrar_log(canal: str, destino: str, mensagem: Mensagem) -> None:
    if config.LOG_CONTEUDO:
        log.info("[%s] %s → %s: %s", canal, mensagem.tipo, mascarar(destino), mensagem.texto[:80])
    else:
        log.info("[%s] %s → %s", canal, mensagem.tipo, mascarar(destino))


# ---------------------------------------------------------------------------
# Console
# ---------------------------------------------------------------------------

class RemetenteConsole(Remetente):
    """Modo de teste: nada sai para a internet, tudo aparece no terminal."""

    def __init__(self, pasta: Path | None = None) -> None:
        self.pasta = pasta or config.OUTBOX_DIR
        self.pasta.mkdir(parents=True, exist_ok=True)

    def enviar(self, destino: str, mensagem: Mensagem) -> str:
        carimbo = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        arquivo = self.pasta / f"{carimbo}.json"
        payload = {
            "destino": destino,
            "tipo": mensagem.tipo,
            "texto": mensagem.texto,
            "imagem": str(mensagem.imagem) if mensagem.imagem else None,
        }
        arquivo.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        print("\n" + "─" * 62)
        print(f"  WHATSAPP → {destino}   [{mensagem.tipo}]")
        print("─" * 62)
        if mensagem.imagem:
            print(f"  [imagem] {mensagem.imagem}")
        for linha in mensagem.texto.splitlines():
            print(f"  {linha}")
        print("─" * 62 + "\n")
        return arquivo.name


# ---------------------------------------------------------------------------
# Evolution API
# ---------------------------------------------------------------------------

class RemetenteEvolution(Remetente):
    """Evolution API v2. Documentação: doc.evolution-api.com"""

    def __init__(self, cliente: httpx.Client | None = None) -> None:
        if not config.EVOLUTION_API_KEY:
            raise EnvioFalhou("Falta EVOLUTION_API_KEY no arquivo .env.")
        self.base = config.EVOLUTION_URL.rstrip("/")
        self.instancia = config.EVOLUTION_INSTANCIA
        self.cliente = cliente or httpx.Client(
            headers={"apikey": config.EVOLUTION_API_KEY}, timeout=60
        )

    def _postar(self, caminho: str, corpo: dict) -> dict:
        try:
            resposta = self.cliente.post(f"{self.base}{caminho}/{self.instancia}", json=corpo)
        except httpx.HTTPError as erro:
            raise EnvioFalhou(f"Evolution fora do ar ({type(erro).__name__})") from erro
        if resposta.status_code >= 400:
            # A resposta de erro pode ecoar o número; nunca o conteúdo da mensagem.
            raise EnvioFalhou(
                f"Evolution respondeu {resposta.status_code}: "
                f"{mascarar_no_texto(resposta.text[:200])}"
            )
        try:
            return resposta.json()
        except ValueError:
            return {}

    def enviar(self, destino: str, mensagem: Mensagem) -> str:
        numero = normalizar(destino)
        if mensagem.imagem is not None:
            conteudo = base64.b64encode(Path(mensagem.imagem).read_bytes()).decode()
            dados = self._postar(
                "/message/sendMedia",
                {
                    "number": numero,
                    "mediatype": "image",
                    "mimetype": "image/jpeg",
                    "caption": mensagem.texto,
                    "fileName": Path(mensagem.imagem).name,
                    "media": f"data:image/jpeg;base64,{conteudo}",
                },
            )
        else:
            dados = self._postar(
                "/message/sendText",
                {"number": numero, "text": mensagem.texto, "linkPreview": True},
            )
        _registrar_log("evolution", destino, mensagem)
        return str((dados.get("key") or {}).get("id", "enviada"))

    def estado_conexao(self) -> str:
        """'open' quando o celular está conectado. Qualquer outra coisa é problema."""
        try:
            resposta = self.cliente.get(
                f"{self.base}/instance/connectionState/{self.instancia}"
            )
            dados = resposta.json()
        except (httpx.HTTPError, ValueError):
            return "inacessivel"
        estado = (dados.get("instance") or {}).get("state") or dados.get("state")
        return str(estado or "desconhecido")


# ---------------------------------------------------------------------------
# Cloud API oficial
# ---------------------------------------------------------------------------

# Tipo de mensagem → template aprovado na Meta. Só os que saem fora da janela.
TEMPLATES_META = {
    "nova_marcacao": "nova_marcacao",
    "agenda": "agenda_da_semana",
    "link": "link_de_marcacao",
    "confirmacao": "lembrete_sessao",
    "lembrete": "lembrete_sessao",
    "pesquisa": "convite_pesquisa",
    "aviso": "aviso_consultorio",
    "alerta": "alerta_sistema",
    "atencao_pesquisa": "atencao_pesquisa",
}


class RemetenteCloudAPI(Remetente):
    def __init__(self) -> None:
        if not config.WHATSAPP_TOKEN or not config.WHATSAPP_PHONE_NUMBER_ID:
            raise EnvioFalhou("Faltam WHATSAPP_TOKEN e WHATSAPP_PHONE_NUMBER_ID no .env.")
        self.base = (
            f"https://graph.facebook.com/{config.WHATSAPP_API_VERSION}"
            f"/{config.WHATSAPP_PHONE_NUMBER_ID}"
        )
        self.headers = {"Authorization": f"Bearer {config.WHATSAPP_TOKEN}"}

    def _postar(self, payload: dict) -> str:
        resposta = httpx.post(f"{self.base}/messages", headers=self.headers, json=payload, timeout=30)
        if resposta.status_code >= 400:
            raise EnvioFalhou(f"{resposta.status_code}: {mascarar_no_texto(resposta.text[:200])}")
        return resposta.json()["messages"][0]["id"]

    def _subir_midia(self, caminho: Path) -> str:
        with open(caminho, "rb") as arquivo:
            resposta = httpx.post(
                f"{self.base}/media",
                headers=self.headers,
                files={"file": (caminho.name, arquivo, "image/jpeg")},
                data={"messaging_product": "whatsapp", "type": "image/jpeg"},
                timeout=60,
            )
        if resposta.status_code >= 400:
            raise EnvioFalhou(f"upload da imagem: {resposta.status_code}")
        return resposta.json()["id"]

    def enviar(self, destino: str, mensagem: Mensagem) -> str:
        numero = normalizar(destino)
        template = TEMPLATES_META.get(mensagem.tipo)

        if template is None:  # resposta dentro da janela: texto livre
            if mensagem.imagem is not None:
                corpo = {"id": self._subir_midia(Path(mensagem.imagem))}
                if mensagem.texto:
                    corpo["caption"] = mensagem.texto
                payload = {"messaging_product": "whatsapp", "to": numero, "type": "image", "image": corpo}
            else:
                payload = {
                    "messaging_product": "whatsapp",
                    "to": numero,
                    "type": "text",
                    "text": {"preview_url": True, "body": mensagem.texto},
                }
            return self._postar(payload)

        componentes: list[dict] = []
        if mensagem.imagem is not None:
            componentes.append(
                {
                    "type": "header",
                    "parameters": [{"type": "image", "image": {"id": self._subir_midia(Path(mensagem.imagem))}}],
                }
            )
        if mensagem.parametros:
            componentes.append(
                {"type": "body", "parameters": [{"type": "text", "text": p} for p in mensagem.parametros]}
            )
        payload = {
            "messaging_product": "whatsapp",
            "to": numero,
            "type": "template",
            "template": {"name": template, "language": {"code": config.IDIOMA_TEMPLATE}},
        }
        if componentes:
            payload["template"]["components"] = componentes
        return self._postar(payload)


def obter_remetente() -> Remetente:
    if config.WHATSAPP_MODO == "evolution":
        return RemetenteEvolution()
    if config.WHATSAPP_MODO == "cloudapi":
        return RemetenteCloudAPI()
    return RemetenteConsole()
