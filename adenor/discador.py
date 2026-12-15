"""Leitura e ações na interface web do sistema de discagem (via Playwright).

As telas são lidas pelo TEXTO dos cabeçalhos (Nome, Serviço, Status, Id...),
e não por posições fixas de coluna; assim o agente aguenta mudanças de layout.
Os seletores ficam juntos em SELETORES para facilitar a adaptação a outro sistema.
"""
import re
import time

from .config import BASE, ROTULOS_NAO_TABULADOS, URL_MAILINGS
from .util import log, normalizar

SELETORES = {
    "fechar_aba": "button[title='Fechar aba']:visible",
    "link_operador": "table tbody tr td a",
    "dialogo": ".q-dialog:visible, [role='dialog']:visible",
    "botoes_dialogo": (".q-dialog button:visible, [role='dialog'] button:visible, "
                       ".q-dialog [role='button']:visible"),
    "notificacao": ".q-notification:visible",
    "botao_cancelar": "[title='Cancelar']",
    "botao_reciclar": "[title='Reciclar']",
    "linha_com_caixa": "tr:has([role='checkbox'])",
    "caixa": "[role='checkbox']",
    "senha": "input[type='password']:visible",
}

RE_PAINEL = re.compile(r"OPERADORES\s*:", re.I)

# Lê a tabela de operadores do painel de supervisão.
JS_LER_OPERADORES = r"""
() => {
  const norm = s => (s || '').replace(/\s+/g, ' ').trim();
  const semAcento = s => norm(s).normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
  const textoProprio = e => norm([...e.childNodes].filter(n => n.nodeType === 3)
                                    .map(n => n.textContent).join(' '));
  const m = norm(document.body.innerText).match(/OPERADORES\s*:\s*(\d+)/i);
  if (!m) return null;
  const qtd = parseInt(m[1], 10);
  for (const tab of document.querySelectorAll('table')) {
    const ths = [...tab.querySelectorAll('thead th')]
      .map(th => semAcento(textoProprio(th) || th.textContent));
    const iN = ths.indexOf('nome'), iS = ths.indexOf('servico'), iT = ths.indexOf('status');
    if (iN < 0 || iS < 0 || iT < 0 || ths.indexOf('ramal') < 0) continue;
    const linhas = [...tab.querySelectorAll('tbody tr')].map(tr => {
      const tds = [...tr.children];
      const txt = i => (tds[i] ? norm(tds[i].textContent) : '');
      return { nome: txt(iN), servico: txt(iS), status: txt(iT) };
    }).filter(l => l.nome);
    return { qtd, total: linhas.length, linhas };
  }
  return { qtd, total: 0, linhas: [] };
}
"""

# Lê a tabela de mailings (listas de discagem) visível na tela.
JS_LER_MAILINGS = r"""
() => {
  const norm = s => (s || '').replace(/\s+/g, ' ').trim();
  const semAcento = s => norm(s).normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
  const visivel = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  for (const tab of document.querySelectorAll('table')) {
    if (!visivel(tab)) continue;
    // o cabeçalho tem várias linhas: usa a que tem Id, Serviço e Status
    let iId = -1, iS = -1, iT = -1;
    for (const tr of tab.querySelectorAll('thead tr')) {
      const ths = [...tr.children].map(th => semAcento(th.textContent));
      if (ths.includes('id') && ths.includes('servico') && ths.includes('status')) {
        iId = ths.indexOf('id'); iS = ths.indexOf('servico'); iT = ths.indexOf('status');
        break;
      }
    }
    if (iId < 0) continue;
    return [...tab.querySelectorAll('tbody tr')].map(tr => {
      const tds = [...tr.children];
      const txt = i => (tds[i] ? norm(tds[i].textContent) : '');
      return { id: txt(iId), servico: txt(iS), status: txt(iT) };
    }).filter(l => /^\d+$/.test(l.id));
  }
  return null;
}
"""


# ---------------------------------------------------------------------------
# Painel de supervisão
# ---------------------------------------------------------------------------
def fechar_paineis(page) -> None:
    """Fecha abas laterais que o sistema deixa abertas (até 10)."""
    for _ in range(10):
        btn = page.locator(SELETORES["fechar_aba"])
        if btn.count() == 0:
            return
        try:
            btn.first.click(timeout=2000)
        except Exception:
            pass
        page.wait_for_timeout(700)


def esperar_painel(page, timeout_ms=60000) -> bool:
    try:
        page.get_by_text(RE_PAINEL).first.wait_for(state="visible", timeout=timeout_ms)
        return True
    except Exception:
        return False


def ler_ociosos(page):
    """Retorna (qtd_informada, linhas_lidas, [ {nome, servico} ociosos ]) ou None."""
    r = page.evaluate(JS_LER_OPERADORES)
    if r is None:
        return None
    ociosos = [{"nome": l["nome"], "servico": l["servico"]}
               for l in r["linhas"] if re.match(r"\s*ocioso", l["status"], re.I)]
    return r["qtd"], r["total"], ociosos


def obter_carteira(page, nome: str) -> str:
    """Abre o cadastro do operador e extrai a carteira do grupo 'OPERADORES <CARTEIRA> [n]'."""
    fechar_paineis(page)
    link = page.locator(SELETORES["link_operador"]).filter(
        has_text=re.compile(rf"^\s*{re.escape(nome)}\s*$", re.I)).first
    link.click(timeout=10000)
    grupo = None
    try:
        fim = time.time() + 15
        while time.time() < fim:
            txt = page.evaluate("() => document.body.innerText")
            m = re.search(r"\bGrupo\s*\n+\s*(OPERADORES\b[^\n]*)", txt, re.I)
            if m and normalizar(nome) in normalizar(txt):
                grupo = m.group(1).strip()
                break
            page.wait_for_timeout(500)
    finally:
        fechar_paineis(page)
    if not grupo:
        raise RuntimeError("não encontrei o campo Grupo no cadastro do operador")
    m = re.match(r"OPERADORES\s+(.+?)\s*(\[\d+\])?\s*$", grupo, re.I)
    if not m:
        raise RuntimeError(f"grupo fora do padrão 'OPERADORES [CARTEIRA]': {grupo}")
    return m.group(1).strip()


def carteira_combina(carteira: str, servico: str) -> bool:
    """O nome do serviço contém a carteira como palavra inteira?"""
    return f" {normalizar(carteira)} " in f" {normalizar(servico)} "


# ---------------------------------------------------------------------------
# Tela de mailings
# ---------------------------------------------------------------------------
def esperar_tabela_mailings(t, timeout_s=20):
    fim = time.time() + timeout_s
    while time.time() < fim:
        linhas = t.evaluate(JS_LER_MAILINGS)
        if linhas or t.get_by_text(re.compile("Sem dados", re.I)).count():
            return linhas or []
        t.wait_for_timeout(500)
    return t.evaluate(JS_LER_MAILINGS) or []


def confirmar_dialogo(t, timeout_ms=6000):
    """Clica no botão de confirmação do diálogo aberto. Recusa botões desconhecidos."""
    preferidos = ["SIM", "CONFIRMAR", "OK", "YES", "CONTINUAR"]
    fim = time.time() + timeout_ms / 1000
    while time.time() < fim:
        btns = t.locator(SELETORES["botoes_dialogo"])
        n = btns.count()
        if n:
            textos = [normalizar(btns.nth(i).inner_text()) for i in range(n)]
            for alvo in preferidos:
                if alvo in textos:
                    btns.nth(textos.index(alvo)).click()
                    return alvo
            raise RuntimeError(f"diálogo sem botão de confirmação conhecido: {textos}")
        t.wait_for_timeout(300)
    return None


def limpar_dialogo_preso(t) -> None:
    """Se sobrou um diálogo aberto de um ciclo anterior, resolve antes de continuar."""
    dlg = t.locator(SELETORES["dialogo"])
    if not dlg.count():
        return
    try:
        texto = " ".join(dlg.first.inner_text().split())[:200]
    except Exception:
        texto = "?"
    log(f'  Diálogo aberto na tela de Mailings: "{texto}"')
    try:
        botao = confirmar_dialogo(t, 1500)
        log(f"  Diálogo resolvido com {botao}.")
    except Exception:
        t.keyboard.press("Escape")
        log("  Diálogo fechado com Esc.")
    t.wait_for_timeout(1500)


def abrir_aba_mailings(t, aba: str):
    """aba = 'ATIVOS' ou 'INATIVOS'. Devolve as linhas da tabela já atualizada."""
    limpar_dialogo_preso(t)
    fechar_paineis(t)
    abas = t.get_by_text(re.compile(r"^\s*MAILINGS ATIVOS\s*$", re.I)).first
    if "supervisao/mailings" not in t.url or "mailing-reciclar" in t.url:
        t.goto(URL_MAILINGS)
    try:
        abas.wait_for(timeout=10000)
    except Exception:
        # Tela travada: recarrega.
        t.goto(URL_MAILINGS)
        t.reload()
        abas.wait_for(timeout=30000)
    t.get_by_text(re.compile(rf"^\s*MAILINGS {aba}\s*$", re.I)).first.click()
    t.wait_for_timeout(800)
    try:
        t.get_by_role("button", name=re.compile("ATUALIZAR", re.I)).first.click(timeout=5000)
    except Exception as e:
        log(f"  Botão ATUALIZAR não respondeu ({str(e).splitlines()[0]}): recarregando Mailings.")
        t.reload()
        abas.wait_for(timeout=30000)
        t.get_by_text(re.compile(rf"^\s*MAILINGS {aba}\s*$", re.I)).first.click()
        t.wait_for_timeout(800)
    t.wait_for_timeout(1500)
    return esperar_tabela_mailings(t)


def linha_do_mailing(t, mailing_id):
    return t.locator("tbody tr:visible").filter(
        has=t.locator("td:first-child", has_text=re.compile(rf"^\s*{mailing_id}\s*$"))).first


def e_nao_tabulado(rotulo: str) -> bool:
    return " ".join(normalizar(rotulo).split()) in ROTULOS_NAO_TABULADOS


def ajustar_caixas_reciclagem(t) -> dict:
    """Na tela de reciclagem, deixa marcada SOMENTE a caixa 'Não tabulados'
    e confere o resultado antes de seguir (falha alto se algo ficou diferente)."""
    t.get_by_text(re.compile("Reciclar Mailing", re.I)).first.wait_for(timeout=20000)
    t.wait_for_timeout(800)
    linhas = t.locator(SELETORES["linha_com_caixa"])
    n = linhas.count()
    achou = False
    for i in range(n):
        tr = linhas.nth(i)
        rotulo = normalizar(tr.locator("td").first.inner_text())
        caixa = tr.locator(SELETORES["caixa"]).first
        quero = e_nao_tabulado(rotulo)
        achou = achou or quero
        if (caixa.get_attribute("aria-checked") == "true") != quero:
            caixa.click()
            t.wait_for_timeout(250)
    if not achou:
        raise RuntimeError("não encontrei a caixa NÃO TABULADOS")

    estado = {}
    for i in range(n):
        tr = linhas.nth(i)
        rotulo = normalizar(tr.locator("td").first.inner_text())
        marcado = tr.locator(SELETORES["caixa"]).first.get_attribute("aria-checked") == "true"
        estado[rotulo] = marcado
        if marcado != e_nao_tabulado(rotulo):
            raise RuntimeError(f"a caixa {rotulo} não ficou como deveria")
    return estado


def cancelar_mailing(t, m) -> None:
    linha = linha_do_mailing(t, m["id"])
    linha.locator(SELETORES["botao_cancelar"]).first.click(timeout=10000)
    botao = confirmar_dialogo(t)
    log(f"    cancelar {m['id']}: confirmação = {botao or 'sem diálogo'}")
    # Confere: o mailing tem que sair dos ativos (ou aparecer como cancelado).
    fim = time.time() + 20
    while time.time() < fim:
        t.wait_for_timeout(1500)
        linhas = abrir_aba_mailings(t, "ATIVOS")
        atual = next((l for l in linhas if l["id"] == m["id"]), None)
        if atual is None or "CANCEL" in atual["status"].upper():
            return
    raise RuntimeError("continua nos mailings ativos depois do cancelamento")


def reciclar_mailing(t, m) -> None:
    fim = time.time() + 25
    while True:
        linhas = abrir_aba_mailings(t, "INATIVOS")
        if any(l["id"] == m["id"] for l in linhas):
            break
        if time.time() > fim:
            raise RuntimeError("não apareceu em MAILINGS INATIVOS")
        t.wait_for_timeout(2000)
    linha_do_mailing(t, m["id"]).locator(SELETORES["botao_reciclar"]).first.click(timeout=10000)
    ajustar_caixas_reciclagem(t)
    if m["id"] not in t.evaluate("() => document.body.innerText"):
        raise RuntimeError("a tela de reciclagem aberta não é deste mailing")
    t.get_by_role("button", name=re.compile(r"^\s*RECICLAR\s*$", re.I)).last.click()
    botao = confirmar_dialogo(t, 25000)
    t.wait_for_timeout(2500)
    avisos = t.locator(SELETORES["notificacao"])
    textos = [avisos.nth(i).inner_text() for i in range(avisos.count())]
    log(f"    reciclar {m['id']}: confirmação = {botao or 'sem diálogo'}; "
        f"mensagens do sistema = {textos or 'nenhuma'}")
    if any(re.search(r"erro|falha|n[aã]o foi poss", x, re.I) for x in textos):
        raise RuntimeError("o sistema mostrou erro: " + " | ".join(textos))


def simular_reciclagem(t, m) -> None:
    """Modo simulação: abre a tela de reciclagem e ajusta as caixas, sem confirmar."""
    fechar_paineis(t)
    t.goto(f"{BASE}mailings/mailing-reciclar/{m['id']}")
    estado = ajustar_caixas_reciclagem(t)
    log(f"    [simulação] {m['id']}: caixas = {estado} (RECICLAR não foi clicado)")
    t.goto(URL_MAILINGS)
