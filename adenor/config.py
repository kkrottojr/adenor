"""Configurações do Adenor.

Nada aqui aponta para um sistema real: a URL do discador e a pasta de
coordenação vêm de variáveis de ambiente (ou de um config.json ao lado do
executável). Os valores padrão são apenas exemplos.
"""
import json
import os
import sys
from pathlib import Path


def _pasta_do_programa() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def _carregar_arquivo() -> dict:
    arq = _pasta_do_programa() / "config.json"
    try:
        return json.loads(arq.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


_ARQ = _carregar_arquivo()


def _cfg(chave: str, padrao):
    """Ordem de prioridade: variável de ambiente ADENOR_<CHAVE> > config.json > padrão."""
    valor = os.environ.get(f"ADENOR_{chave}")
    if valor is not None:
        return type(padrao)(valor) if not isinstance(padrao, bool) else valor.lower() in ("1", "true", "sim")
    return _ARQ.get(chave.lower(), padrao)


NOME_APP = "Adenor"

# Modo simulação: faz todo o caminho, mas NÃO clica em Cancelar nem em Reciclar.
SIMULAR = _cfg("SIMULAR", True)

# --- Sistema de discagem (genérico) -----------------------------------------
BASE = _cfg("URL_BASE", "https://discador.exemplo.com/app/#/supervisao/")
ROTA_PAINEL = _cfg("ROTA_PAINEL", "painel")
URL_PAINEL = BASE + ROTA_PAINEL
URL_MAILINGS = BASE + _cfg("ROTA_MAILINGS", "mailings")

# --- Tempos -----------------------------------------------------------------
INTERVALO_SEG = 5               # intervalo entre leituras do painel
ESPERA_VERIFICACAO_SEG = 20     # depois do aviso, quanto esperar antes de escalar
ESPERA_APOS_FALHA_SEG = 120     # não insiste no mesmo mailing logo após uma falha

# --- Coordenação entre várias máquinas -------------------------------------
COORD_DIR = Path(_cfg("PASTA_COORDENACAO", str(Path.home() / "Adenor_coordenacao")))
VEZ_VALIDADE_SEG = 300          # trava abandonada há mais que isso pode ser assumida
RESULTADO_VALIDO_SEG = 60       # resultado de outra máquina vale por esse tempo
ESPERA_OUTRO_SEG = 60           # quanto esperar outra máquina terminar

VARRER_MAILINGS = True          # além dos ociosos, varre todos os mailings travados

# --- Navegador ---------------------------------------------------------------
PERFIL_DIR = Path.home() / "Adenor_perfil_chrome"
TAMANHO_TELA = {"width": 1600, "height": 900}

# --- Registro ---------------------------------------------------------------
LOG_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / NOME_APP
LOG_ARQ = LOG_DIR / "adenor.log"

QUEM = f"{os.environ.get('USERNAME', '?')} ({os.environ.get('COMPUTERNAME', '?')})"

# --- Regras de negócio --------------------------------------------------------
STATUS_TRAVADO = "AGUARDANDO TENTATIVA"
ROTULOS_NAO_TABULADOS = {"NAO TABULADOS", "NAO TABULADO", "SEM TABULACAO", "SEM TABULACOES"}

# --- Pop-ups -----------------------------------------------------------------
MAX_ITENS_POPUP = 8
MAX_BALOES = 4
