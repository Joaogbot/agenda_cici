"""Números de telefone brasileiros.

Dois problemas reais que este módulo resolve:

1. A paciente digita "(11) 98877-6655" e o WhatsApp precisa de "5511988776655".
2. O nono dígito. Números de celular antigos às vezes chegam do WhatsApp sem
   o 9 ("551188776655"). Comparar por igualdade simples faria o sistema não
   reconhecer a própria profissional mandando um comando.
"""
from __future__ import annotations

import re


def so_digitos(valor: str) -> str:
    return re.sub(r"\D", "", valor or "")


def normalizar(valor: str) -> str:
    """Leva para o formato 55 + DDD + número. Não inventa dígitos."""
    digitos = so_digitos(valor).lstrip("0")
    if len(digitos) in (10, 11):  # DDD + número, sem o 55
        digitos = "55" + digitos
    return digitos


def variantes(valor: str) -> set[str]:
    """O mesmo número com e sem o nono dígito, quando é celular brasileiro."""
    numero = normalizar(valor)
    saida = {numero}
    if numero.startswith("55"):
        ddd, resto = numero[2:4], numero[4:]
        if len(resto) == 9 and resto.startswith("9"):
            saida.add(f"55{ddd}{resto[1:]}")
        elif len(resto) == 8 and resto[0] in "6789":
            saida.add(f"55{ddd}9{resto}")
    return saida


def mesmo_numero(a: str, b: str) -> bool:
    if not a or not b:
        return False
    return bool(variantes(a) & variantes(b))


def mascarar(valor: str) -> str:
    """Para logs e telas do administrador: só os quatro últimos dígitos."""
    digitos = so_digitos(valor)
    return f"••••{digitos[-4:]}" if len(digitos) >= 4 else "••••"


def mascarar_no_texto(texto: str) -> str:
    """Esconde qualquer sequência longa de dígitos (telefones em mensagens de erro)."""
    return re.sub(r"\d{8,}", lambda m: mascarar(m.group()), texto or "")
