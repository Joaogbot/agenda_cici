"""Converse com o assistente pelo terminal, sem WhatsApp.

Serve para testar e para mostrar o sistema funcionando: você escolhe se está
falando como a profissional ou como uma paciente, digita as mensagens e vê as
respostas como apareceriam no celular.

    python -m scripts.simular                  # como uma paciente nova
    python -m scripts.simular profissional     # como a profissional
    python -m scripts.simular 5511987650001    # como uma paciente já cadastrada

Comandos do simulador: /trocar <número ou "profissional">, /pesquisa (manda a
pesquisa para quem está falando), /sair.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import config  # noqa: E402
from app.conversa import processar  # noqa: E402
from app.models import SessionLocal, criar_tabelas  # noqa: E402
from app.pacientes import por_telefone  # noqa: E402
from app.pesquisa import enviar_convite  # noqa: E402
from app.whatsapp import Remetente  # noqa: E402

VERDE, CINZA, AMARELO, FIM = "\033[32m", "\033[90m", "\033[33m", "\033[0m"


class Tela(Remetente):
    def __init__(self, quem: list[str]) -> None:
        self.quem = quem

    def enviar(self, destino, mensagem) -> str:
        if destino == config.TELEFONE_PROFISSIONAL and self.quem[0] != destino:
            rotulo = f"{AMARELO}  ↳ chegou no WhatsApp DELA:{FIM}"
        elif destino != self.quem[0]:
            rotulo = f"{CINZA}  ↳ chegou para {destino}:{FIM}"
        else:
            rotulo = f"{VERDE}  assistente:{FIM}"
        print(rotulo)
        if mensagem.imagem:
            print(f"     [imagem: {mensagem.imagem}]")
        for linha in mensagem.texto.splitlines():
            print(f"     {linha}")
        print()
        return "simulado"


def main() -> None:
    criar_tabelas()
    alvo = sys.argv[1] if len(sys.argv) > 1 else "5521900000000"
    quem = [config.TELEFONE_PROFISSIONAL if alvo == "profissional" else alvo]
    tela = Tela(quem)
    print(__doc__)

    with SessionLocal() as db:
        while True:
            papel = "profissional" if quem[0] == config.TELEFONE_PROFISSIONAL else f"paciente {quem[0]}"
            try:
                texto = input(f"você ({papel}) > ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not texto:
                continue
            if texto == "/sair":
                break
            if texto.startswith("/trocar"):
                novo = texto.split(maxsplit=1)[1] if " " in texto else "profissional"
                quem[0] = config.TELEFONE_PROFISSIONAL if novo == "profissional" else novo
                continue
            if texto == "/pesquisa":
                paciente = por_telefone(db, quem[0])
                if paciente is None:
                    print("  (só para pacientes cadastradas)\n")
                else:
                    enviar_convite(db, paciente, tela)
                continue
            print()
            processar(db, quem[0], texto, tela)


if __name__ == "__main__":
    main()
