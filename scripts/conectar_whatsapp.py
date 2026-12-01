"""Conecta o número do assistente à Evolution API, de longe.

O chip está com a profissional, em outra cidade. Este script evita que ela
precise escanear QR code: ele pede um **código de pareamento** de 8 letras,
você lê o código para ela por telefone e ela digita no celular.

Passos que o script faz:

1. cria a instância na Evolution (se ainda não existir);
2. aponta o webhook para o sistema, com o segredo na URL;
3. pede o código de pareamento para o número do assistente;
4. espera o celular conectar e confirma.

Uso:

    python -m scripts.conectar_whatsapp 5511999998888

O número é o do ASSISTENTE (o chip novo), não o WhatsApp pessoal dela.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import config  # noqa: E402
from app.telefones import normalizar  # noqa: E402


def _cliente() -> httpx.Client:
    if not config.EVOLUTION_API_KEY:
        sys.exit("Defina EVOLUTION_API_KEY no .env primeiro.")
    return httpx.Client(base_url=config.EVOLUTION_URL.rstrip("/"),
                        headers={"apikey": config.EVOLUTION_API_KEY}, timeout=30)


def criar_instancia(cliente: httpx.Client) -> None:
    existentes = cliente.get("/instance/fetchInstances").json()
    nomes = {str((i.get("instance") or i).get("instanceName") or (i.get("name")))
             for i in (existentes if isinstance(existentes, list) else [])}
    if config.EVOLUTION_INSTANCIA in nomes:
        print(f"• Instância '{config.EVOLUTION_INSTANCIA}' já existe.")
        return
    r = cliente.post("/instance/create", json={"instanceName": config.EVOLUTION_INSTANCIA,
                                               "qrcode": False, "integration": "WHATSAPP-BAILEYS"})
    r.raise_for_status()
    print(f"• Instância '{config.EVOLUTION_INSTANCIA}' criada.")


def configurar_webhook(cliente: httpx.Client) -> None:
    if not config.WEBHOOK_SEGREDO:
        sys.exit("Defina WEBHOOK_SEGREDO no .env (um texto longo e aleatório).")
    # Dentro do Docker Compose a Evolution enxerga o app pelo nome do serviço,
    # sem passar pela internet. Fora do Compose, defina WEBHOOK_BASE_INTERNA.
    base = os.environ.get("WEBHOOK_BASE_INTERNA", "http://app:8000").rstrip("/")
    url_interna = f"{base}/webhook/evolution/{config.WEBHOOK_SEGREDO}"
    corpo = {"enabled": True, "url": url_interna, "events": ["MESSAGES_UPSERT"],
             "byEvents": False, "base64": False}
    destino = f"/webhook/set/{config.EVOLUTION_INSTANCIA}"
    # As versões 2.x mudaram o formato; tenta o atual e cai para o antigo.
    r = cliente.post(destino, json={"webhook": corpo})
    if r.status_code >= 400:
        r = cliente.post(destino, json=corpo)
    if r.status_code >= 400:
        print(f"! Não consegui configurar o webhook ({r.status_code}). Configure pelo painel da "
              f"Evolution (/manager), com a URL:\n  {url_interna}\n  e o evento MESSAGES_UPSERT.")
        return
    print("• Webhook configurado (o segredo está na URL; não compartilhe).")


def parear(cliente: httpx.Client, numero: str) -> None:
    r = cliente.get(f"/instance/connect/{config.EVOLUTION_INSTANCIA}", params={"number": numero})
    r.raise_for_status()
    dados = r.json()
    codigo = dados.get("pairingCode")
    if not codigo:
        print("! A Evolution não devolveu código de pareamento. Resposta:", list(dados))
        return
    print("\n" + "=" * 56)
    print(f"   CÓDIGO DE PAREAMENTO:   {codigo[:4]}-{codigo[4:]}")
    print("=" * 56)
    print("""
Leia o código para ela, por telefone. No celular dela:

  1. Abrir o WhatsApp Business (o do número do assistente)
  2. Tocar nos três pontinhos (ou em Configurações, no iPhone)
  3. Dispositivos conectados  →  Conectar dispositivo
  4. Tocar em "Conectar com número de telefone" (embaixo do leitor de QR)
  5. Digitar o código de 8 letras

O código vale poucos minutos. Se vencer, rode o script de novo.
""")


def esperar_conexao(cliente: httpx.Client, minutos: int = 5) -> None:
    print("Esperando o celular conectar", end="", flush=True)
    fim = time.time() + minutos * 60
    while time.time() < fim:
        estado = cliente.get(f"/instance/connectionState/{config.EVOLUTION_INSTANCIA}").json()
        if ((estado.get("instance") or {}).get("state") or estado.get("state")) == "open":
            print("\n✓ Conectado. O assistente já pode enviar e receber mensagens.")
            return
        print(".", end="", flush=True)
        time.sleep(5)
    print("\n! Não conectou a tempo. Rode o script de novo para gerar outro código.")


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    numero = normalizar(sys.argv[1])
    with _cliente() as cliente:
        criar_instancia(cliente)
        configurar_webhook(cliente)
        parear(cliente, numero)
        esperar_conexao(cliente)


if __name__ == "__main__":
    main()
