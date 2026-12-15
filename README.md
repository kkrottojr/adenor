<p align="center"><img src="assets/adenor_rosto.png" width="120" alt="Adenor"></p>

# Adenor: agente que destrava listas de discagem

Agente de automação para operações de call center ativo. Ele vigia o painel de supervisão do discador e, quando um operador fica **ocioso**, encontra a lista de discagem (mailing) **travada** da carteira desse operador, recicla essa lista e avisa o supervisor. Tudo isso leva segundos, sem ninguém clicar.

**[Ver o estudo de caso →](https://kkrottojr.github.io/adenor/)**

> Versão de portfólio: nomes de sistema, empresa, endereços e caminhos de rede foram trocados por valores genéricos. O código mostra a solução, mas não aponta para nenhum ambiente real.

---

## O problema

Num discador preditivo, cada carteira de clientes tem um ou mais **mailings** (listas de contatos). Quando um mailing fica no status **AGUARDANDO TENTATIVA**, o discador para de entregar ligações para aquela carteira e os operadores ficam **ociosos**, mesmo com contatos ainda não trabalhados na base.

O jeito manual de destravar era:

1. o supervisor perceber no painel que alguém está ocioso;
2. descobrir a carteira do operador;
3. achar os mailings travados da carteira;
4. cancelar cada um e confirmar;
5. ir em mailings inativos, abrir **Reciclar**, desmarcar tudo e deixar marcado **só "Não tabulados"**;
6. confirmar e conferir.

São vários cliques por mailing. Enquanto isso, a operação fica parada, e esse tempo parado custa dinheiro.

## A solução

O Adenor roda na bandeja do Windows, ao lado do relógio, e repete um ciclo a cada 5 segundos:

```
perceber  →  decidir  →  agir  →  avisar  →  escalar
```

| Etapa | O que faz |
|---|---|
| **Perceber** | Lê a tabela de operadores no painel de supervisão e identifica quem está ocioso. |
| **Decidir** | Abre o cadastro do operador, extrai a carteira do grupo `OPERADORES <CARTEIRA>` e filtra os mailings dessa carteira que estão em `AGUARDANDO TENTATIVA`. |
| **Agir** | Cancela o mailing, espera ele aparecer em inativos, abre a reciclagem, deixa marcado **somente "Não tabulados"**, confere as caixas e só então confirma. |
| **Avisar** | Mostra um balão com o mascote: *"MARIA está ocioso. Carteira X: reciclei os serviços A, B"*. |
| **Escalar** | Se o operador continua ocioso 20 s depois do aviso, o balão fica vermelho e pede **verificação humana**. |

Além disso, a cada ciclo ele **varre todos os mailings ativos** e recicla qualquer um que esteja travado, mesmo antes de alguém ficar ocioso.

## Destaques técnicos

- **Automação web resistente a mudanças:** as tabelas são lidas pelo *texto dos cabeçalhos* (Nome, Serviço, Status, Id), não por posição de coluna. Se o sistema mudar a ordem das colunas, o agente continua funcionando.
- **Segurança antes de agir:** confere o status de novo logo antes de cancelar, valida que a tela de reciclagem aberta é do mailing certo, confere as caixas marcadas depois de clicar e lê as notificações do sistema para detectar erro.
- **Recuperação de falhas:** um mailing que foi cancelado mas não chegou a ser reciclado vai para uma fila de pendentes e é tentado de novo no próximo ciclo, para nenhuma lista ficar parada. Mailings que falharam esperam 2 minutos antes de uma nova tentativa.
- **Várias máquinas sem servidor:** vários supervisores podem rodar o Adenor ao mesmo tempo. A coordenação usa uma pasta compartilhada na rede, com trava atômica (`O_CREAT | O_EXCL`, "quem pega primeiro, faz"), expiração de trava abandonada, resultado publicado de forma atômica (`.tmp` + `os.replace`) e degradação suave se a pasta cair.
- **Auditoria:** cada reciclagem fica no `historico.txt` compartilhado (quem, quando, por quê, resultado), e cada máquina grava uma "presença" a cada 30 s, com a versão instalada.
- **Modo simulação:** com `SIMULAR = True`, o agente percorre todo o caminho, inclusive ajustando as caixas de reciclagem, mas **não** clica em Cancelar nem em Reciclar. Isso permite validar todo o comportamento na operação real, sem risco.
- **Interface discreta:** sem janela. Fica um ícone na bandeja e aparecem balões animados com fade-in, empilhados no canto da tela e coloridos por gravidade (info, alerta, urgente). O Chrome trabalha fora da tela e só volta para a frente quando o sistema pede login.
- **Robustez operacional:** instância única (mutex do Windows), reabre o navegador se ele for fechado, detecta sessão expirada, gira o log em 1 MB, tira um print da tela quando dá erro e gera um executável que roda sem Python instalado.

## Arquitetura

```
adenor/
├── __main__.py     ponto de entrada (instância única, bandeja, laço)
├── agente.py       ciclo perceber → decidir → agir → avisar → escalar
├── discador.py     leitura e ações na interface web (Playwright + JS injetado)
├── coordenacao.py  travas e resultados compartilhados entre máquinas
├── navegador.py    Chrome com perfil persistente; janela escondida/visível (CDP + Win32)
├── popup.py        balões de fala (Tkinter + Pillow, em thread própria)
├── bandeja.py      ícone e menu na bandeja do Windows (pystray)
├── config.py       configuração por variável de ambiente / config.json
└── util.py         texto, log, Windows
```

Fluxo detalhado e decisões de projeto: [docs/arquitetura.md](docs/arquitetura.md).

## Stack

Python 3.12 · Playwright (Chrome) · JavaScript injetado no DOM · Tkinter + Pillow · pystray · ctypes/Win32 · Chrome DevTools Protocol · PyInstaller

## Como rodar

```bash
pip install -r requirements.txt
python -m playwright install chrome   # se o Chrome ainda não estiver instalado
copy config.example.json config.json  # e ajuste a URL do discador e a pasta de coordenação
python -m adenor
```

Gerar o executável (pasta, sem janela de console):

```bash
pyinstaller --onedir --windowed --name Adenor --icon assets/adenor.ico ^
    --add-data "assets/adenor_rosto.png;assets" --add-data "assets/adenor.ico;assets" ^
    adenor/__main__.py
```

> O agente foi construído para a interface de um discador específico. Para usar em outro sistema, ajuste os seletores em `discador.py` (dicionário `SELETORES`) e os textos das telas.

## Autor

Junior Casarotto: planejamento e automação de operações.
