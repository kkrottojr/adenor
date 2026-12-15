"""Ponto de entrada:  python -m adenor"""
import os
import threading
import traceback

from .agente import vigiar
from .bandeja import iniciar_bandeja
from .config import LOG_ARQ, NOME_APP, SIMULAR
from .popup import Popup
from .util import ja_esta_aberto, log, mensagem_windows, preparar_log


def main():
    if ja_esta_aberto():
        mensagem_windows(f"O {NOME_APP} já está aberto.\n\n"
                         "Procure o ícone dele perto do relógio do Windows.")
        return
    preparar_log()
    log(f"{NOME_APP} iniciado." + (" (MODO SIMULAÇÃO)" if SIMULAR else ""))
    parar = threading.Event()
    popup = Popup()
    popup.start()
    icone = iniciar_bandeja(popup, parar)
    popup.falar(f"Olá! Eu sou o {NOME_APP}.",
                "Vou ficar de olho nos operadores e te aviso quando tiver alguém ocioso. "
                "Estou aqui no ícone perto do relógio.",
                fechar_em_ms=8000)
    try:
        vigiar(popup, parar)
    except Exception:
        log("Erro fatal:\n" + traceback.format_exc())
        mensagem_windows(f"O {NOME_APP} parou por causa de um erro.\n\n"
                         f"Detalhes no registro:\n{LOG_ARQ}", erro=True)
    finally:
        try:
            icone.stop()
        except Exception:
            pass
        log(f"{NOME_APP} encerrado.")
        os._exit(0)


if __name__ == "__main__":
    main()
