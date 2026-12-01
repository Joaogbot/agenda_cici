"""Cifra das respostas da pesquisa.

As notas de humor e os comentários são dados de saúde. Ficam cifrados no banco
com Fernet (AES + HMAC), para que uma cópia do arquivo do banco, um backup ou
uma consulta distraída não exponham nada.

Isso protege contra vazamento do banco. Não protege contra quem administra o
servidor e tem a chave — essa separação é de função, não criptográfica, e o
README diz isso com todas as letras.
"""
from __future__ import annotations

import json
import logging
from functools import lru_cache

from cryptography.fernet import Fernet

from .config import config

log = logging.getLogger("cripto")

_ARQUIVO_CHAVE = config.DADOS_DIR / ".chave-dados"


@lru_cache(maxsize=1)
def _fernet() -> Fernet:
    if config.DADOS_CHAVE:
        return Fernet(config.DADOS_CHAVE.encode())

    # Sem chave configurada: cria uma em arquivo, para o modo de teste
    # funcionar sozinho. Em produção, defina DADOS_CHAVE e guarde uma cópia.
    if _ARQUIVO_CHAVE.exists():
        return Fernet(_ARQUIVO_CHAVE.read_bytes().strip())
    _ARQUIVO_CHAVE.parent.mkdir(parents=True, exist_ok=True)
    chave = Fernet.generate_key()
    _ARQUIVO_CHAVE.write_bytes(chave)
    log.warning(
        "DADOS_CHAVE não definida: criei uma chave em %s. "
        "Em produção, defina DADOS_CHAVE no .env e guarde uma cópia.",
        _ARQUIVO_CHAVE,
    )
    return Fernet(chave)


def cifrar(dados: dict) -> str:
    return _fernet().encrypt(json.dumps(dados, ensure_ascii=False).encode()).decode()


def decifrar(texto: str) -> dict:
    return json.loads(_fernet().decrypt(texto.encode()).decode())
