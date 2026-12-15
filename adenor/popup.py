"""Balões de fala do mascote, empilhados no canto inferior direito da tela.

O Tkinter roda numa thread própria; o resto do programa só coloca comandos
numa fila (thread-safe), e a thread da interface consome a fila a cada 200 ms.
"""
import ctypes
import queue
import threading
import tkinter as tk
import traceback
from datetime import datetime

from PIL import Image, ImageDraw, ImageTk

from .config import MAX_BALOES, MAX_ITENS_POPUP, NOME_APP
from .util import log, recurso

COR_FUNDO = "#0b1f3d"
COR_LINHA = "#1a4475"
COR_CIANO = "#38d4ff"
COR_OURO = "#ffc94a"
COR_URGENTE = "#ff5d5d"
COR_TEXTO = "#f2f9ff"
COR_SUAVE = "#9cc4e8"
COR_RODAPE = "#6787ad"
COR_CHAVE = "#ff00fe"   # cor "transparente" da janela (vira buraco)
CORES_TIPO = {"info": COR_CIANO, "alerta": COR_OURO, "urgente": COR_URGENTE}


def area_util_tela(root):
    """Área da tela sem a barra de tarefas (esq, topo, dir, base)."""
    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long)]
    try:
        r = RECT()
        ctypes.windll.user32.SystemParametersInfoW(48, 0, ctypes.byref(r), 0)  # SPI_GETWORKAREA
        return r.left, r.top, r.right, r.bottom
    except Exception:
        return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


def rosto_redondo(diametro: int):
    """Imagem do mascote recortada em círculo (com antisserrilhado)."""
    try:
        img = Image.open(recurso("adenor_rosto.png")).convert("RGB")
    except Exception:
        img = Image.new("RGB", (256, 256), COR_CIANO)
    img = img.resize((diametro, diametro), Image.LANCZOS)
    s = 4
    mask = Image.new("L", (diametro * s, diametro * s), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, diametro * s - 1, diametro * s - 1), fill=255)
    return img, mask.resize((diametro, diametro), Image.LANCZOS)


class Popup(threading.Thread):
    LARG_BALAO = 300
    RABO = 14
    ROSTO = 112
    PAD = 16
    ESPACO = 8

    def __init__(self):
        super().__init__(daemon=True)
        self.fila = queue.Queue()
        self.root = None
        self.baloes = []
        self.ultimo_alerta = None

    # ---- API usada pelas outras threads ------------------------------------
    def falar(self, titulo, mensagem=None, itens=None, tipo="info",
              fechar_em_ms=None, chave=None, substituir=False):
        """itens: lista de (nome, detalhe). chave identifica o assunto do balão
        (ex.: o nome do operador); com substituir=True o balão anterior some."""
        self.fila.put(("falar", dict(titulo=titulo, mensagem=mensagem, itens=itens or [],
                                     tipo=tipo, fechar_em_ms=fechar_em_ms, chave=chave,
                                     substituir=substituir, hora=datetime.now())))

    def mostrar_ultimo(self):
        self.fila.put(("ultimo", None))

    def esconder(self, chave=None, inclusive_info=False):
        self.fila.put(("esconder", (chave, inclusive_info)))

    # ---- Thread da interface ------------------------------------------------
    def run(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.rosto = rosto_redondo(self.ROSTO)
        self.root.after(200, self._poll)
        self.root.mainloop()

    def _poll(self):
        try:
            while True:
                cmd, dados = self.fila.get_nowait()
                try:
                    if cmd == "falar":
                        if dados["tipo"] != "info":
                            self.ultimo_alerta = dados
                        if dados.get("substituir") and dados.get("chave"):
                            for b in [b for b in self.baloes if b["chave"] == dados["chave"]]:
                                self._fechar(b)
                        self._novo_balao(dados)
                    elif cmd == "ultimo":
                        if self.ultimo_alerta:
                            self._novo_balao(dict(self.ultimo_alerta, chave=None))
                        else:
                            self._novo_balao(dict(
                                titulo="Nenhum aviso até agora.",
                                mensagem="Ninguém ficou ocioso desde que eu abri.",
                                itens=[], tipo="info", fechar_em_ms=5000, chave=None,
                                hora=datetime.now()))
                    else:  # esconder
                        chave, inclusive_info = dados
                        for b in list(self.baloes):
                            if chave is not None and b["chave"] != chave:
                                continue
                            if not inclusive_info and b["tipo"] == "info":
                                continue
                            self._fechar(b)
                except Exception:
                    log("Erro no pop-up:\n" + traceback.format_exc())
        except queue.Empty:
            pass
        self.root.after(200, self._poll)

    def _fechar(self, b):
        if b not in self.baloes:
            return
        if b.get("timer"):
            try:
                self.root.after_cancel(b["timer"])
            except Exception:
                pass
        try:
            b["janela"].destroy()
        except Exception:
            pass
        self.baloes.remove(b)
        self._reposicionar()

    def _reposicionar(self, novo=None):
        """Empilha os balões de baixo para cima, alinhados à direita."""
        _esq, _topo, dir_, base = area_util_tela(self.root)
        y = base - 12
        for b in reversed(self.baloes):
            y -= b["H"]
            x = dir_ - b["W"] - 12
            if b is novo:
                self._animar_entrada(b, x, y)
            else:
                try:
                    b["janela"].geometry(f"{b['W']}x{b['H']}+{x}+{y}")
                except Exception:
                    pass
            y -= self.ESPACO

    def _animar_entrada(self, b, x, y_final, passo=0):
        """Sobe 24 px e aparece aos poucos (fade-in) em 10 quadros."""
        if b not in self.baloes:
            return
        frac = min(1.0, passo / 10)
        w = b["janela"]
        w.geometry(f"{b['W']}x{b['H']}+{x}+{int(y_final + 24 * (1 - frac))}")
        w.attributes("-alpha", 0.97 * frac)
        if frac < 1.0:
            w.after(18, self._animar_entrada, b, x, y_final, passo + 1)

    def _novo_balao(self, d):
        destaque = CORES_TIPO.get(d["tipo"], COR_CIANO)
        BW, RABO, F, PAD = self.LARG_BALAO, self.RABO, self.ROSTO, self.PAD
        W = BW + RABO + F + 8
        larg_texto = BW - 2 * PAD

        w = tk.Toplevel(self.root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg=COR_CHAVE)
        w.attributes("-transparentcolor", COR_CHAVE)
        w.attributes("-alpha", 0.0)
        b = {"janela": w, "tipo": d["tipo"], "chave": d.get("chave"), "W": W, "H": 0, "timer": None}

        c = tk.Canvas(w, width=W, height=10, bg=COR_CHAVE, highlightthickness=0, bd=0)
        c.pack()

        # 1) Texto: escreve primeiro para saber a altura do balão.
        y = PAD
        c.create_text(PAD, y, anchor="nw", text=NOME_APP.upper(), fill=destaque,
                      font=("Segoe UI", 9, "bold"))
        y += 20
        t = c.create_text(PAD, y, anchor="nw", text=d["titulo"], width=larg_texto,
                          fill=COR_TEXTO, font=("Segoe UI Semibold", 12))
        y = c.bbox(t)[3] + 8
        if d["mensagem"]:
            t = c.create_text(PAD, y, anchor="nw", text=d["mensagem"], width=larg_texto,
                              fill=COR_SUAVE, font=("Segoe UI", 10))
            y = c.bbox(t)[3] + 8

        itens = d["itens"]
        extras = max(0, len(itens) - MAX_ITENS_POPUP)
        for nome, detalhe in itens[:MAX_ITENS_POPUP]:
            c.create_oval(PAD + 1, y + 7, PAD + 7, y + 13, fill=destaque, outline="")
            t = c.create_text(PAD + 14, y, anchor="nw", text=nome, width=larg_texto - 14,
                              fill=COR_TEXTO, font=("Segoe UI", 10, "bold"))
            y = c.bbox(t)[3]
            if detalhe:
                t = c.create_text(PAD + 14, y, anchor="nw", text=detalhe, width=larg_texto - 14,
                                  fill=destaque, font=("Segoe UI", 9))
                y = c.bbox(t)[3]
            y += 7
        if extras:
            t = c.create_text(PAD + 14, y, anchor="nw", text=f"+ {extras} outros",
                              fill=COR_SUAVE, font=("Segoe UI", 9, "italic"))
            y = c.bbox(t)[3] + 6

        t = c.create_text(PAD, y + 2, anchor="nw", fill=COR_RODAPE, font=("Segoe UI", 8),
                          text=f"{d['hora']:%H:%M:%S}")
        y = c.bbox(t)[3] + PAD

        fechar = c.create_text(BW - PAD + 2, PAD - 2, anchor="ne", text="✕",
                               fill=COR_SUAVE, font=("Segoe UI", 11, "bold"))
        c.tag_bind(fechar, "<Enter>", lambda e: (c.itemconfigure(fechar, fill=COR_TEXTO),
                                                 c.configure(cursor="hand2")))
        c.tag_bind(fechar, "<Leave>", lambda e: (c.itemconfigure(fechar, fill=COR_SUAVE),
                                                 c.configure(cursor="")))
        c.tag_bind(fechar, "<Button-1>", lambda e: self._fechar(b))

        H = max(int(y), F + 8)
        if H > y:
            c.move("all", 0, H - y)
        c.configure(height=H)
        b["H"] = H

        # 2) Fundo desenhado com Pillow: balão arredondado, "rabo" e rosto redondo.
        fundo = Image.new("RGB", (W, H), COR_CHAVE)
        dr = ImageDraw.Draw(fundo)
        dr.rounded_rectangle((0, 0, BW - 1, H - 1), radius=18, fill=COR_FUNDO,
                             outline=destaque, width=2)
        dr.rounded_rectangle((4, 4, BW - 5, H - 5), radius=15, outline=COR_LINHA, width=1)
        cx = BW + RABO + 4 + F // 2
        cy = H - F // 2 - 4
        ponta = (BW + RABO, cy)
        a, bb = (BW - 2, cy - 11), (BW - 2, cy + 11)
        dr.polygon([a, ponta, bb], fill=COR_FUNDO)
        dr.line([a, ponta, bb], fill=destaque, width=2)
        r = F // 2 + 4
        dr.ellipse((cx - r, cy - r, cx + r, cy + r), fill=destaque)
        img_rosto, mascara = self.rosto
        fundo.paste(img_rosto, (cx - F // 2, cy - F // 2), mascara)

        foto = ImageTk.PhotoImage(fundo)
        w._foto = foto  # mantém referência (senão o Tk perde a imagem)
        c.tag_lower(c.create_image(0, 0, anchor="nw", image=foto))
        c.tag_bind("all", "<Double-Button-1>", lambda e: self._fechar(b))

        self.baloes.append(b)
        while len(self.baloes) > MAX_BALOES:
            self._fechar(self.baloes[0])
        self._reposicionar(novo=b)
        if d["fechar_em_ms"]:
            b["timer"] = self.root.after(d["fechar_em_ms"], lambda: self._fechar(b))
