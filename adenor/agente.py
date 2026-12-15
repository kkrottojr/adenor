"""Ciclo principal do agente: perceber -> decidir -> agir -> avisar -> escalar.

A cada INTERVALO_SEG segundos:
  1. lê o painel de supervisão e identifica operadores OCIOSOS;
  2. para cada novo ocioso, descobre a carteira dele e recicla os mailings da
     carteira que estão travados em AGUARDANDO TENTATIVA (cancelar + reciclar
     somente os NÃO TABULADOS);
  3. avisa o supervisor com um balão; se o operador continuar ocioso depois de
     ESPERA_VERIFICACAO_SEG, escala pedindo verificação humana;
  4. varre todos os mailings ativos e recicla qualquer um que esteja travado.
"""
import threading
import time

from playwright.sync_api import sync_playwright

from . import discador as d
from .config import (ESPERA_APOS_FALHA_SEG, ESPERA_VERIFICACAO_SEG, INTERVALO_SEG,
                     LOG_DIR, QUEM, ROTA_PAINEL, SIMULAR, STATUS_TRAVADO, URL_PAINEL,
                     VARRER_MAILINGS)
from .coordenacao import (_arq_coord, _ler_json, esperar_outro, liberar_vez, pegar_vez,
                          resultado_recente, vigia_avisos)
from .navegador import abrir_navegador, janela_chrome
from .util import log, normalizar

# Mailings que foram cancelados mas não chegaram a ser reciclados: tenta de novo
# no próximo ciclo, para nunca deixar uma lista parada.
PENDENTES = {}


def _primeira_linha(e) -> str:
    return str(e).splitlines()[0]


# ---------------------------------------------------------------------------
# Tratamento de um mailing
# ---------------------------------------------------------------------------
def processar_mailing(t, m, origem):
    """Cancela e recicla um mailing travado, coordenando com as outras máquinas.
    Devolve ('ok'|'outro'|'mudou', quem)."""
    chave = f"MAILING {m['id']}"
    vez = pegar_vez(chave)
    if vez is False:
        info = _ler_json(_arq_coord(chave, "vez")) or {}
        return "outro", info.get("quem", "outro computador")

    extra = {"id": m["id"], "servico": m["servico"], "origem": origem}
    try:
        # Confere de novo logo antes de agir: o estado pode ter mudado.
        atual = next((l for l in d.abrir_aba_mailings(t, "ATIVOS") if l["id"] == m["id"]), None)
        if not atual or normalizar(atual["status"]) != STATUS_TRAVADO:
            log(f"    {m['id']} {m['servico']} já não está aguardando tentativa: nada a fazer.")
            if vez:
                _arq_coord(chave, "vez").unlink(missing_ok=True)
            return "mudou", None

        if SIMULAR:
            log(f"    [simulação] cancelaria {m['id']} {m['servico']}")
            d.simular_reciclagem(t, m)
        else:
            try:
                d.cancelar_mailing(t, m)
            except Exception as e:
                raise RuntimeError(f"não consegui cancelar ({_primeira_linha(e)})")
            log(f"    cancelado {m['id']} {m['servico']}")
            try:
                d.reciclar_mailing(t, m)
            except Exception as e:
                PENDENTES[m["id"]] = m
                raise RuntimeError(f"cancelado, mas NÃO reciclado ({_primeira_linha(e)})")
            log(f"    reciclado {m['id']} {m['servico']}")
    except Exception as e:
        log(f"    FALHA no mailing {m['id']} {m['servico']}: {e}")
        if vez:
            liberar_vez(chave, {"reciclados": [], "falhas": [(m["servico"], _primeira_linha(e))]}, extra)
        raise

    if vez:
        liberar_vez(chave, {"reciclados": [m["servico"]], "falhas": []}, extra)
    return "ok", None


def reciclar_carteira(t, carteira: str) -> dict:
    ativos = d.abrir_aba_mailings(t, "ATIVOS")
    alvos = [m for m in ativos
             if normalizar(m["status"]) == STATUS_TRAVADO and d.carteira_combina(carteira, m["servico"])]
    log(f"  Carteira {carteira}: {len(ativos)} mailings ativos, {len(alvos)} aguardando "
        f"tentativa: {[a['servico'] for a in alvos]}")
    res = {"alvos": alvos, "reciclados": [], "falhas": [], "outros": []}
    for m in alvos:
        try:
            situacao, quem = processar_mailing(t, m, origem="ocioso")
            if situacao == "ok":
                res["reciclados"].append(m["servico"])
            elif situacao == "outro":
                res["outros"].append((m["servico"], f"em tratamento por {quem}"))
        except Exception as e:
            res["falhas"].append((m["servico"], _primeira_linha(e)))
    try:
        d.abrir_aba_mailings(t, "ATIVOS")
    except Exception:
        pass
    return res


def reciclar_pendentes(t) -> None:
    for mid, m in list(PENDENTES.items()):
        chave = f"MAILING {mid}"
        if pegar_vez(chave) is False:
            continue
        extra = {"id": mid, "servico": m["servico"], "origem": "varredura"}
        log(f"Tentando de novo reciclar {mid} {m['servico']} (estava cancelado).")
        try:
            d.reciclar_mailing(t, m)
        except Exception as e:
            log(f"    ainda não reciclou {mid}: {_primeira_linha(e)}")
            _arq_coord(chave, "vez").unlink(missing_ok=True)
            continue
        log(f"    reciclado {mid} {m['servico']}")
        PENDENTES.pop(mid, None)
        liberar_vez(chave, {"reciclados": [m["servico"]], "falhas": []}, extra)


def varrer_mailings(t, falhou_em: dict) -> None:
    """Varredura geral: qualquer mailing travado é reciclado, mesmo sem operador ocioso."""
    if PENDENTES:
        reciclar_pendentes(t)
    ativos = d.abrir_aba_mailings(t, "ATIVOS")
    agora = time.time()
    alvos = [m for m in ativos if normalizar(m["status"]) == STATUS_TRAVADO
             and agora - falhou_em.get(m["id"], 0) > ESPERA_APOS_FALHA_SEG]
    for m in alvos:
        log(f"Mailing {m['id']} {m['servico']} está aguardando tentativa: reciclando.")
        try:
            situacao, quem = processar_mailing(t, m, origem="varredura")
            if situacao == "outro":
                log(f"  O Adenor de {quem} já está cuidando dele.")
            falhou_em.pop(m["id"], None)
        except Exception:
            falhou_em[m["id"]] = time.time()


# ---------------------------------------------------------------------------
# Tratamento por carteira (operador ocioso)
# ---------------------------------------------------------------------------
def tratar_carteira(trabalho, carteira, parar, ao_esperar=None):
    """Devolve (resultado, quem_fez). quem_fez=None quando fui eu."""
    r = resultado_recente(carteira)
    if r:
        log(f"  Carteira {carteira}: já tratada há pouco por {r['quem']}.")
        return r, (None if r["quem"] == QUEM else r["quem"])
    vez = pegar_vez(carteira)
    if vez is False:
        log(f"  Carteira {carteira}: outro Adenor está cuidando. Aguardando o resultado...")
        if ao_esperar:
            info = _ler_json(_arq_coord(carteira, "vez")) or {}
            ao_esperar(info.get("quem", "outro computador"))
        r, quem = esperar_outro(carteira, parar)
        if r:
            log(f"  Carteira {carteira}: {r['quem']} reciclou {r['reciclados'] or 'nada'}.")
            return r, r["quem"]
        return None, quem or "outro computador"
    try:
        res = reciclar_carteira(trabalho, carteira)
    except Exception:
        if vez:
            try:
                _arq_coord(carteira, "vez").unlink(missing_ok=True)
            except OSError:
                pass
        raise
    if vez:
        liberar_vez(carteira, res)
    return res, None


def avisar_ocioso(popup, nome, carteira, res, ja_feito=False, quem_fez=None):
    titulo = f'"{nome}" está ocioso'
    prefixo = "[SIMULAÇÃO] " if SIMULAR else ""
    if res is None:
        popup.falar(titulo, f"Carteira {carteira}: reciclando os serviços aguardando tentativa...",
                    tipo="alerta", chave=nome, substituir=True)
        return
    itens = [(s, "") for s in res["reciclados"]]
    itens += [(s, motivo) for s, motivo in res.get("outros", [])]
    itens += [(s, f"⚠ {motivo}") for s, motivo in res["falhas"]]
    if res.get("outros") and not res["reciclados"] and not res["falhas"]:
        popup.falar(titulo, f"Carteira {carteira}: os serviços aguardando tentativa já estão sendo cuidados:",
                    itens=itens, tipo="alerta", chave=nome, substituir=True)
        return
    if res["reciclados"]:
        verbo = "reciclaria" if SIMULAR else "reciclei"
        msg = f"{prefixo}Carteira {carteira}: {verbo} os serviços:"
    elif res["falhas"]:
        msg = f"{prefixo}Carteira {carteira}: tentei reciclar, mas deu problema:"
    else:
        msg = f"Não localizei nenhum serviço da carteira {carteira} aguardando tentativa."
    popup.falar(titulo, msg, itens=itens, tipo="alerta", chave=nome, substituir=True)


# ---------------------------------------------------------------------------
# Laço principal
# ---------------------------------------------------------------------------
def vigiar(popup, parar) -> None:
    with sync_playwright() as p:
        ctx, page = abrir_navegador(p)
        d.esperar_painel(page, 30000)
        trabalho = None          # segunda aba, só para a tela de mailings
        avisou_login = False
        sem_painel_desde = None
        avisou_leitura = False
        estado = {}              # nome -> {aviso_em, escalado}
        carteiras = {}           # cache nome -> carteira
        falhou_em = {}           # mailing -> hora da última falha
        situacao = ["iniciando"]
        threading.Thread(target=vigia_avisos, args=(popup, parar, situacao), daemon=True).start()

        while not parar.is_set():
            try:
                # --- Navegador fechado? reabre. -----------------------------------
                if page.is_closed():
                    log("Janela do Chrome fechada. Abrindo de novo...")
                    try:
                        ctx.close()
                    except Exception:
                        pass
                    ctx, page = abrir_navegador(p)
                    trabalho = None
                    d.esperar_painel(page, 30000)

                # --- Sessão expirada? pede login ao humano. ----------------------
                if not d.esperar_painel(page, 5000):
                    situacao[0] = "sem painel / aguardando login"
                    if sem_painel_desde is None:
                        sem_painel_desde = time.time()
                    tela_login = page.locator(d.SELETORES["senha"]).count() > 0
                    if (tela_login or time.time() - sem_painel_desde > 60) and not avisou_login:
                        log("Painel não apareceu. Faça login na janela do Chrome...")
                        janela_chrome(page, "frente")
                        page.bring_to_front()
                        popup.falar("Preciso que você faça login.",
                                    "Entre no sistema pela janela do Chrome que eu abri. "
                                    "Assim que o painel aparecer, eu começo a vigiar.")
                        avisou_login = True
                    if not tela_login and ROTA_PAINEL not in page.url:
                        page.goto(URL_PAINEL)
                    parar.wait(5)
                    continue

                sem_painel_desde = None
                situacao[0] = "vigiando"
                if avisou_login:
                    popup.esconder(inclusive_info=True)
                    avisou_login = False
                if trabalho is None or trabalho.is_closed():
                    trabalho = ctx.new_page()
                    trabalho.on("dialog", lambda dlg: dlg.dismiss() if SIMULAR else dlg.accept())
                    page.bring_to_front()
                    janela_chrome(page, "fundo")

                # --- Perceber ------------------------------------------------------
                lido = d.ler_ociosos(page)
                if lido is None:
                    if not avisou_leitura:
                        log("Não encontrei o painel OPERADORES na tela.")
                        avisou_leitura = True
                    parar.wait(INTERVALO_SEG)
                    continue
                _qtd, _total, ociosos = lido
                avisou_leitura = False
                atuais = {o["nome"]: o for o in ociosos}

                # Quem voltou a trabalhar: some o balão.
                for nome in list(estado):
                    if nome not in atuais:
                        log(f"{nome} não está mais ocioso.")
                        del estado[nome]
                        popup.esconder(chave=nome)

                # Escalada: continua ocioso depois do aviso -> verificação humana.
                agora = time.time()
                for nome, st in estado.items():
                    if not st["aviso_em"] or st["escalado"]:
                        continue
                    if agora - st["aviso_em"] >= ESPERA_VERIFICACAO_SEG:
                        log(f"{nome} continua ocioso: pedindo verificação humana.")
                        popup.falar(f'"{nome}" continua ocioso',
                                    f"Já se passaram {ESPERA_VERIFICACAO_SEG} segundos desde o meu "
                                    "aviso. Precisa de verificação humana.",
                                    tipo="urgente", chave=nome)
                        st["escalado"] = True

                # --- Decidir e agir para cada novo ocioso ---------------------------
                feitos = {}      # carteira -> resultado (vários ociosos da mesma carteira)
                for nome in [n for n in atuais if n not in estado]:
                    if parar.is_set():
                        break
                    estado[nome] = {"aviso_em": None, "escalado": False}
                    log(f"{nome} ficou ocioso ({atuais[nome]['servico'] or 'sem serviço'}).")
                    popup.falar(f'"{nome}" está ocioso',
                                "Verificando a carteira e os serviços aguardando tentativa...",
                                tipo="alerta", chave=nome)
                    try:
                        if nome not in carteiras:
                            carteiras[nome] = d.obter_carteira(page, nome)
                        carteira = carteiras[nome]
                        ja_feito = carteira in feitos
                        if not ja_feito:
                            def ao_esperar(quem, nome=nome, carteira=carteira):
                                popup.falar(f'"{nome}" está ocioso',
                                            f"Carteira {carteira}: reciclando os serviços aguardando tentativa...",
                                            tipo="alerta", chave=nome, substituir=True)
                            feitos[carteira] = tratar_carteira(trabalho, carteira, parar, ao_esperar)
                            janela_chrome(page, "fundo")
                        res, quem_fez = feitos[carteira]
                        avisar_ocioso(popup, nome, carteira, res, ja_feito, quem_fez)
                    except Exception as e:
                        log(f"  Erro ao tratar {nome}: {e}")
                        popup.falar(f'"{nome}" está ocioso',
                                    f"Não consegui reciclar os serviços: {_primeira_linha(e)}",
                                    tipo="alerta", chave=nome, substituir=True)
                    estado[nome]["aviso_em"] = time.time()

                # --- Varredura geral -----------------------------------------------
                if VARRER_MAILINGS and not parar.is_set():
                    try:
                        varrer_mailings(trabalho, falhou_em)
                    except Exception as e:
                        log(f"Erro na varredura dos mailings: {_primeira_linha(e)}")
                        login = False
                        try:
                            log(f"  Aba de Mailings estava em: {trabalho.url}")
                            trabalho.screenshot(path=str(LOG_DIR / "erro_varredura.png"))
                            login = trabalho.locator(d.SELETORES["senha"]).count() > 0
                        except Exception:
                            pass
                        try:
                            trabalho.close()
                        except Exception:
                            pass
                        trabalho = None
                        if login:
                            log("  A aba de Mailings pediu login: sessão expirada.")
                            try:
                                page.goto(URL_PAINEL)
                            except Exception:
                                pass
                    janela_chrome(page, "fundo")

            except Exception as e:
                if parar.is_set():
                    break
                log(f"Erro no ciclo: {e}")
                try:
                    if not page.is_closed():
                        d.fechar_paineis(page)
                        page.goto(URL_PAINEL)
                except Exception:
                    pass
            parar.wait(INTERVALO_SEG)

        try:
            ctx.close()
        except Exception:
            pass
