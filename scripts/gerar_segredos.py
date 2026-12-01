"""Gera e preenche as senhas e chaves do .env que ainda estão vazias.

    python -m scripts.gerar_segredos

Só preenche o que está vazio ou ainda tem o valor de exemplo. Nunca troca uma
senha que você já definiu. As chaves ficam só no arquivo .env, no seu computador.
"""
from __future__ import annotations

import re
import secrets
import sys
from pathlib import Path

from cryptography.fernet import Fernet

RAIZ = Path(__file__).resolve().parent.parent
ARQUIVO = RAIZ / ".env"

PADROES = {"", "troque-esta-senha", "troque-esta-senha-do-banco", "troque-este-token"}

GERADORES = {
    "ADMIN_SENHA": lambda: secrets.token_urlsafe(12),
    "SECRET_KEY": lambda: secrets.token_urlsafe(32),
    "WEBHOOK_SEGREDO": lambda: secrets.token_urlsafe(32),
    "EVOLUTION_API_KEY": lambda: secrets.token_hex(32),
    "POSTGRES_PASSWORD": lambda: secrets.token_hex(16),
    "DADOS_CHAVE": lambda: Fernet.generate_key().decode(),
}


def main() -> None:
    if not ARQUIVO.exists():
        sys.exit("Não achei o .env. Rode antes: Copy-Item .env.example .env")

    linhas = ARQUIVO.read_text(encoding="utf-8").splitlines()
    gerados: dict[str, str] = {}
    for i, linha in enumerate(linhas):
        achou = re.match(r"^([A-Z_]+)=(.*)$", linha)
        if not achou or achou.group(1) not in GERADORES:
            continue
        chave, valor = achou.group(1), achou.group(2).strip().strip('"')
        if valor in PADROES:
            gerados[chave] = GERADORES[chave]()
            linhas[i] = f"{chave}={gerados[chave]}"

    if not gerados:
        print("Nada a fazer: todas as senhas já estão preenchidas.")
        return

    ARQUIVO.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    print("Preenchi no .env:", ", ".join(gerados))
    if "ADMIN_SENHA" in gerados:
        print(f"\nSenha do painel (anote): {gerados['ADMIN_SENHA']}")
    if "DADOS_CHAVE" in gerados:
        print("\nGUARDE UMA CÓPIA do DADOS_CHAVE (abra o .env). Sem ela, as respostas "
              "da pesquisa salvas ficam ilegíveis para sempre.")


if __name__ == "__main__":
    main()
