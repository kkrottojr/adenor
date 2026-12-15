"""Ícone na bandeja do Windows (perto do relógio)."""
import os
import threading

import pystray
from PIL import Image

from .config import LOG_ARQ, NOME_APP
from .popup import rosto_redondo
from .util import log, recurso


def iniciar_bandeja(popup, parar):
    def sair(icon, _item):
        log("Saindo pelo menu da bandeja.")
        parar.set()
        icon.stop()

    def abrir_registro(_icon, _item):
        try:
            os.startfile(str(LOG_ARQ))
        except Exception:
            pass

    try:
        imagem = Image.open(recurso("adenor.ico"))
    except Exception:
        imagem = rosto_redondo(64)[0]

    menu = pystray.Menu(
        pystray.MenuItem("Ver último aviso", lambda: popup.mostrar_ultimo(), default=True),
        pystray.MenuItem("Abrir registro", abrir_registro),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Sair", sair),
    )
    icon = pystray.Icon(NOME_APP, imagem, f"{NOME_APP} – de olho nos operadores", menu)
    threading.Thread(target=icon.run, daemon=True).start()
    return icon
