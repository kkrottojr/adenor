# Arquitetura do Adenor

## Threads

```mermaid
flowchart LR
    subgraph Processo Adenor
        M[Thread principal<br/>agente.vigiar] -->|fila| P[Thread Popup<br/>Tkinter]
        A[Thread vigia_avisos<br/>a cada 2 s] -->|fila| P
        B[Thread bandeja<br/>pystray] -->|fila| P
        B -->|Event parar| M
    end
    M <-->|Playwright| C[(Chrome<br/>aba painel + aba mailings)]
    M <-->|travas / resultados| D[(Pasta compartilhada<br/>na rede)]
    A <-->|presença / avisos| D
```

- A interface (Tkinter) só pode ser usada pela thread que a criou, então as outras threads **só colocam comandos numa fila**, e a thread do Popup consome essa fila a cada 200 ms.
- O sinal de parada (`threading.Event`) é compartilhado. Todas as esperas usam `parar.wait(n)`, por isso "Sair" encerra o agente na hora.
- O Chrome usa **duas abas**: uma fica sempre no painel de supervisão (leitura) e a outra só trabalha na tela de mailings (ação). Assim a leitura dos operadores não é interrompida.

## Ciclo do agente

```mermaid
flowchart TD
    S([a cada 5 s]) --> L{Painel visível?}
    L -- não --> LG[Traz o Chrome para a frente<br/>e pede login] --> S
    L -- sim --> R[Lê operadores ociosos]
    R --> V[Quem voltou a trabalhar: esconde o balão]
    V --> E{Ocioso há mais de 20 s<br/>desde o aviso?}
    E -- sim --> U[Balão vermelho:<br/>verificação humana]
    E -- não --> N
    U --> N[Para cada NOVO ocioso]
    N --> CT[Descobre a carteira<br/>no cadastro do operador]
    CT --> T[tratar_carteira]
    T --> AV[Balão com o resultado]
    AV --> VR[Varredura: recicla qualquer<br/>mailing travado]
    VR --> S
```

## Tratamento de um mailing

```mermaid
sequenceDiagram
    participant A as Adenor
    participant D as Pasta compartilhada
    participant W as Discador (web)
    A->>D: cria MAILING_123.vez (O_CREAT|O_EXCL)
    alt outra máquina já tem a vez
        D-->>A: FileExistsError
        A->>D: espera MAILING_123.resultado.json
    else a vez é minha
        A->>W: relê mailings ativos (ainda está travado?)
        A->>W: Cancelar + confirmar
        A->>W: espera aparecer em INATIVOS
        A->>W: Reciclar, marca só "Não tabulados", confere as caixas
        A->>W: RECICLAR + confirmar, lê as notificações
        A->>D: grava resultado (.tmp → os.replace) e o histórico
        A->>D: apaga MAILING_123.vez
    end
```

## Decisões de projeto

| Decisão | Por quê |
|---|---|
| Ler tabelas pelo texto dos cabeçalhos (JS injetado) | O layout do sistema muda; a posição das colunas não é confiável. |
| Confirmar diálogos só com botões conhecidos (`SIM`, `CONFIRMAR`, `OK`...) | Diante de um diálogo inesperado é melhor falhar do que clicar em algo errado. |
| Verificar o estado depois de cada ação | A interface às vezes "aceita" o clique sem efetuar. Conferir evita relatar sucesso falso. |
| Pasta de rede em vez de servidor/banco | Zero infraestrutura nova: funciona com o que a operação já tinha. |
| Trava com expiração (5 min) | Se uma máquina cair no meio do tratamento, outra assume. |
| Fila de pendentes | Cancelado e não reciclado é o pior estado (lista parada). Ele é sempre retomado. |
| Modo simulação | Permite validar o caminho completo na operação real, sem risco. |
| Perfil persistente do Chrome | O supervisor faz login uma vez e o agente reaproveita a sessão. |
