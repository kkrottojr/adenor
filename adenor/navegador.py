"""Controle do Chrome: abrir com perfil persistente e esconder/mostrar a janela.

A janela fica "fora da tela" enquanto o agente trabalha, para não atrapalhar o
supervisor, e volta para a frente quando o sistema pede login de novo.
"""
import ctypes

from .config import PERFIL_DIR, TAMANHO_TELA, URL_PAINEL
from .util import log

FORA_DA_TELA = -32000


def janela_chrome(page, estado: str) -> None:
    """estado = 'fundo' (move para fora da tela) ou 'frente' (traz de volta).
    Usa o protocolo DevTools (CDP) do próprio Chrome."""
    try:
        s = page.context.new_cdp_session(page)
        wid = s.send("Browser.getWindowForTarget")["windowId"]
        b = s.send("Browser.getWindowBounds", {"windowId": wid})["bounds"]
        fora = b.get("left", 0) <= FORA_DA_TELA + 100
        if b.get("windowState") != "normal":
            s.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": "normal"}})
        if estado == "fundo" and not fora:
            s.send("Browser.setWindowBounds",
                   {"windowId": wid, "bounds": {"left": FORA_DA_TELA, "top": FORA_DA_TELA}})
        elif estado == "frente":
            s.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"left": 60, "top": 40}})
        s.detach()
    except Exception as e:
        log(f"Não consegui mudar a janela do Chrome ('{estado}'): {e}")
    if estado == "frente":
        trazer_chrome_pelo_windows()


def trazer_chrome_pelo_windows() -> None:
    """Plano B via API do Windows: acha janelas do Chrome fora da tela e as traz de volta."""
    try:
        import ctypes.wintypes as wt
        u = ctypes.windll.user32
        achadas = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
        def cada(h, _):
            classe = ctypes.create_unicode_buffer(64)
            u.GetClassNameW(h, classe, 64)
            r = wt.RECT()
            u.GetWindowRect(h, ctypes.byref(r))
            if (classe.value == "Chrome_WidgetWin_1" and u.IsWindowVisible(h)
                    and not u.IsIconic(h) and u.GetWindowTextLengthW(h)
                    and r.left <= FORA_DA_TELA + 2000):
                achadas.append(h)
            return True

        u.EnumWindows(cada, 0)
        for h in achadas:
            u.SetWindowPos(h, 0, 60, 40, 0, 0, 5)   # SWP_NOSIZE | SWP_NOZORDER
            u.ShowWindow(h, 9)                       # SW_RESTORE
            u.SetForegroundWindow(h)
    except Exception as e:
        log(f"Não consegui trazer o Chrome para a frente pelo Windows: {e}")


def abrir_navegador(p):
    """Chrome com perfil próprio: o login feito uma vez fica salvo entre execuções."""
    PERFIL_DIR.mkdir(parents=True, exist_ok=True)
    ctx = p.chromium.launch_persistent_context(
        str(PERFIL_DIR), channel="chrome", headless=False, viewport=TAMANHO_TELA,
        args=[f"--window-size={TAMANHO_TELA['width']},{TAMANHO_TELA['height'] + 140}"],
    )
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    janela_chrome(page, "fundo")
    page.goto(URL_PAINEL)
    return ctx, page
