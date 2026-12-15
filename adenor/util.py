"""Funções de apoio: texto, registro (log) e integração com o Windows."""
import ctypes
import re
import sys
import threading
import unicodedata
from datetime import datetime
from pathlib import Path

from .config import LOG_ARQ, LOG_DIR, NOME_APP

_log_lock = threading.Lock()


def recurso(nome: str) -> Path:
    """Caminho de um arquivo em assets/, funcionando também dentro do executável."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "assets" / nome


def sem_acento(s: str) -> str:
    s = unicodedata.normalize("NFD", s or "")
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def normalizar(s: str) -> str:
    """'Não Tabulados ' -> 'NAO TABULADOS'. Usado em todas as comparações de texto da tela."""
    return re.sub(r"[^A-Z0-9]+", " ", sem_acento(s).upper()).strip()


def log(msg: str) -> None:
    linha = f"[{datetime.now():%d/%m %H:%M:%S}] {msg}"
    if sys.stdout is not None:          # no executável sem janela não há stdout
        try:
            print(linha, flush=True)
        except Exception:
            pass
    try:
        with _log_lock:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            with open(LOG_ARQ, "a", encoding="utf-8") as f:
                f.write(linha + "\n")
    except Exception:
        pass


def preparar_log() -> None:
    """Gira o registro quando passa de ~1 MB."""
    try:
        if LOG_ARQ.exists() and LOG_ARQ.stat().st_size > 1_000_000:
            LOG_ARQ.replace(LOG_ARQ.with_suffix(".log.old"))
    except Exception:
        pass


def mensagem_windows(texto: str, erro: bool = False) -> None:
    ctypes.windll.user32.MessageBoxW(0, texto, NOME_APP, 16 if erro else 64)


def ja_esta_aberto() -> bool:
    """Instância única: um mutex nomeado do Windows impede abrir duas vezes."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    ja_esta_aberto.mutex = k32.CreateMutexW(None, False, "Local\\Adenor_Agente")
    return ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS
