"""Peças compartilhadas pelas rotas."""
from fastapi.templating import Jinja2Templates

from .config import BASE_DIR
from .models import SessionLocal

templates = Jinja2Templates(directory=str(BASE_DIR / "app" / "templates"))


def obter_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
