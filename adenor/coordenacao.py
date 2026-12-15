"""Coordenação entre várias máquinas rodando o Adenor ao mesmo tempo.

Não há servidor: a coordenação usa uma pasta compartilhada na rede.
  * <ITEM>.vez            trava ("quem pega primeiro, faz"), criada de forma atômica
                          com O_CREAT | O_EXCL. Trava abandonada expira.
  * <ITEM>.resultado.json resultado do último tratamento, gravado de forma atômica
                          (arquivo .tmp + os.replace), lido pelas outras máquinas.
  * presenca/*.txt        "batimento" de cada máquina (quem está rodando, versão).
  * historico.txt         trilha de auditoria de tudo que foi reciclado.
Se a pasta estiver indisponível, cada máquina segue sozinha (degradação suave).
"""
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from .config import (COORD_DIR, ESPERA_OUTRO_SEG, QUEM, RESULTADO_VALIDO_SEG,
                     SIMULAR, VEZ_VALIDADE_SEG)
from .util import log, normalizar


def _arq_coord(item: str, ext: str) -> Path:
    return COORD_DIR / f"{normalizar(item).replace(' ', '_')}.{ext}"


def _ler_json(caminho):
    try:
        return json.loads(Path(caminho).read_text(encoding="utf-8"))
    except Exception:
        return None


def resultado_recente(item: str):
    r = _ler_json(_arq_coord(item, "resultado.json"))
    if r and time.time() - r.get("quando", 0) < RESULTADO_VALIDO_SEG:
        return r
    return None


def pegar_vez(item: str):
    """True = a vez é minha; False = outra máquina está cuidando;
    None = pasta de coordenação indisponível (sigo sem coordenar)."""
    trava = _arq_coord(item, "vez")
    try:
        COORD_DIR.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(trava, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump({"quem": QUEM, "inicio": time.time()}, f)
                return True
            except FileExistsError:
                info = _ler_json(trava) or {}
                inicio = info.get("inicio") or trava.stat().st_mtime
                if time.time() - inicio > VEZ_VALIDADE_SEG:
                    log(f"  Vez de {item} abandonada por {info.get('quem', '?')}: assumindo.")
                    trava.unlink(missing_ok=True)
                    continue
                return False
        return False
    except OSError as e:
        log(f"  Pasta de coordenação indisponível ({e}). Sigo sem coordenar.")
        return None


def liberar_vez(item: str, res: dict, extra: dict = None) -> None:
    """Publica o resultado, registra no histórico e solta a trava."""
    dados = {"quando": time.time(), "quem": QUEM, "carteira": item,
             "reciclados": res["reciclados"], "falhas": res["falhas"],
             "outros": res.get("outros", [])}
    dados.update(extra or {})
    try:
        tmp = _arq_coord(item, "resultado.tmp")
        tmp.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, _arq_coord(item, "resultado.json"))
        if item.startswith("MAILING"):
            with open(COORD_DIR / "historico.txt", "a", encoding="utf-8") as f:
                motivo = "varredura" if dados.get("origem") == "varredura" else "operador ocioso"
                f.write(f"[{datetime.now():%d/%m/%Y %H:%M:%S}] {QUEM} | {motivo} | mailing "
                        f"{dados.get('id')} {dados.get('servico')} | "
                        + ("reciclado" if res["reciclados"] else f"FALHA: {res['falhas']}")
                        + (" | SIMULAÇÃO" if SIMULAR else "") + "\n")
    except OSError as e:
        log(f"  Não consegui gravar o resultado na pasta de coordenação: {e}")
    finally:
        try:
            _arq_coord(item, "vez").unlink(missing_ok=True)
        except OSError:
            pass


def esperar_outro(item: str, parar):
    """Espera a outra máquina publicar o resultado. Devolve (resultado|None, quem)."""
    info = _ler_json(_arq_coord(item, "vez")) or {}
    desde = info.get("inicio", time.time()) - 5
    fim = time.time() + ESPERA_OUTRO_SEG
    while time.time() < fim and not parar.is_set():
        r = _ler_json(_arq_coord(item, "resultado.json"))
        if r and r.get("quando", 0) >= desde:
            return r, info.get("quem")
        if not _arq_coord(item, "vez").exists():
            r = _ler_json(_arq_coord(item, "resultado.json"))
            return (r if r and r.get("quando", 0) >= desde else None), info.get("quem")
        parar.wait(2)
    return None, info.get("quem")


# ---------------------------------------------------------------------------
# Presença e avisos compartilhados
# ---------------------------------------------------------------------------
def versao_instalada() -> str:
    try:
        return (Path(sys.executable).parent / "versao.txt").read_text(encoding="utf-8").strip()
    except Exception:
        return "?"


def marcar_presenca(situacao: str) -> None:
    try:
        pasta = COORD_DIR / "presenca"
        pasta.mkdir(parents=True, exist_ok=True)
        arq = pasta / f"{os.environ.get('USERNAME', '?')}_{os.environ.get('COMPUTERNAME', '?')}.txt"
        arq.write_text(f"{time.strftime('%d/%m/%Y %H:%M:%S')} | {QUEM} | versão "
                       f"{versao_instalada()} | {situacao}\n", encoding="utf-8")
    except Exception as e:
        log(f"Não consegui gravar a presença em {COORD_DIR}: {e}")


def avisar_reciclagens(popup, vistos: dict) -> None:
    """Mostra em TODAS as máquinas os mailings reciclados pela varredura de qualquer uma."""
    try:
        arquivos = list(COORD_DIR.glob("MAILING_*.resultado.json"))
    except OSError:
        return
    for arq in arquivos:
        r = _ler_json(arq)
        if not r or r.get("origem") != "varredura":
            continue
        if vistos.get(arq.name) == r.get("quando"):
            continue
        vistos[arq.name] = r.get("quando")
        prefixo = "[SIMULAÇÃO] " if SIMULAR else ""
        chave = f"mailing-{r.get('id')}"
        if r.get("reciclados"):
            popup.falar(f"Reciclei o serviço {r['servico']}",
                        f"{prefixo}Ele estava aguardando tentativa. Reciclado só com NÃO TABULADOS.",
                        tipo="info", fechar_em_ms=15000, chave=chave, substituir=True)
        else:
            motivo = r["falhas"][0][1] if r.get("falhas") else "erro desconhecido"
            motivo = (str(motivo).splitlines() or ["erro desconhecido"])[0][:150]
            popup.falar(f"Não consegui reciclar o serviço {r['servico']}", f"⚠ {motivo}",
                        tipo="alerta", fechar_em_ms=60000, chave=chave, substituir=True)


def vigia_avisos(popup, parar, situacao) -> None:
    """Thread: a cada 2 s mostra avisos novos; a cada 30 s marca presença."""
    vistos = {}
    try:
        for arq in COORD_DIR.glob("MAILING_*.resultado.json"):  # não repete avisos antigos
            r = _ler_json(arq)
            if r:
                vistos[arq.name] = r.get("quando")
    except OSError as e:
        log(f"Sem acesso à pasta de coordenação {COORD_DIR}: {e}")
    ultima_presenca = 0
    while not parar.is_set():
        try:
            avisar_reciclagens(popup, vistos)
        except Exception as e:
            log(f"Erro ao ler avisos compartilhados: {e}")
        if time.time() - ultima_presenca > 30:
            marcar_presenca(situacao[0])
            ultima_presenca = time.time()
        parar.wait(2)
