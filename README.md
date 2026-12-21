# HL Mobile

Half-Life a correr no browser do telemóvel: motor [Xash3D FWGS](https://github.com/FWGS/xash3d-fwgs) compilado para WebAssembly, com os controlos táteis nativos do motor, ecrã inteiro em horizontal e saves persistentes.

Não inclui ficheiros do jogo: descarrega-os do projeto [em-xash (Pixelsuft/hl)](https://github.com/Pixelsuft/hl) ou importa um ZIP da tua cópia do Half-Life (Steam).

## Como usar (Android, tudo no telemóvel)

1. No Termux:
   ```sh
   cd hl-mobile
   python3 serve.py          # http://localhost:8080
   ```
2. Abre `http://localhost:8080` no Chrome do telemóvel.
3. Escolhe uma das duas formas de obter os dados (só é preciso uma vez):
   - **⬇ Descarregar e instalar**: busca os ficheiros do repositório
     [Pixelsuft/hl](https://github.com/Pixelsuft/hl) (ZIPs partidos em partes de 10 MB,
     ~214 MB para o Half-Life EN) e instala-os no browser. Precisas de internet e de
     ~1 GB de espaço livre durante o processo.
   - **Importar ZIP da pasta valve**: escolhe um ZIP com a pasta `valve` do teu Half-Life
     (`Steam/steamapps/common/Half-Life/valve`).
4. **▶ Jogar**: entra em ecrã inteiro e em horizontal.
5. Opcional: no menu do Chrome, *Adicionar ao ecrã principal*, para abrir como app, em ecrã inteiro e offline.

Os controlos táteis (joystick, saltar, disparar, etc.) são os do próprio Xash3D. Podes mudar a posição e o tamanho em **Opções → Touch** no menu do jogo. Também funciona com comando Bluetooth.

## Multijogador

O motor suporta Half-Life Deathmatch (protocolo Xash 49 e GoldSrc 48), mas o
browser não sabe enviar UDP — por isso o multijogador usa um **bridge**: um
programa Python sem dependências que corre no mesmo aparelho e passa os
pacotes para a rede.

1. Corre o bridge, no telemóvel (Termux) ou no PC onde abras a página:
   ```sh
   python3 serve.py            # site + bridge na mesma porta (recomendado)
   python3 tools/bridge.py     # só o bridge, em ws://127.0.0.1:8090/relay
   ```
2. Abre a página (GitHub Pages ou localhost) → **Multijogador → Procurar
   servidores**. O Chrome pode perguntar se a página pode aceder à rede
   local: permite. *(Funciona mesmo em https porque os browsers exemptem
   `ws://127.0.0.1` das regras de mixed content.)*
3. **Internet**: a lista é a pública da comunidade FWGS
   ([xash.su/server-list](https://xash.su/server-list)) — a mesma que o motor
   usa como master. Cada linha mostra mapa, jogadores e ping (sondados por
   A2S através do bridge). Toca numa linha para entrar.
4. **LAN**: varre a rede local (portas 27015–27024) e mostra o que responder.
5. **Manual**: liga a qualquer `ip:porto`.
6. **Menus do jogo**: com o bridge ligado, o browser *interno* do jogo
   (Multiplayer → Servidores Internet / LAN Games) também se enche — a bridge
   faz-se passar pelo master UDP (`addmaster 127.0.0.1:27010`, e `27011` para
   GoldSrc) que o motor dentro do WASM não consegue contactar por si.

Para jogar contra amigos **pela internet sem estarem na mesma rede**: um de
vocês aloja o bridge num servidor com `wss://` (Docker + reverse proxy ou um
túnel cloudflared — ver [`docs/bridge.md`](docs/bridge.md)) e os restantes
colam o endereço `wss://…/relay` no campo *Bridge*.

## Como funciona

| Ficheiro | O que faz |
|---|---|
| `js/zip.js` | Lê ZIPs grandes ficheiro a ficheiro (`Blob.slice` + `DecompressionStream`), sem carregar tudo para a RAM. |
| `js/dl.js` | Descarrega os dados do jogo do repositório [Pixelsuft/hl](https://github.com/Pixelsuft/hl) (ZIP partido em partes de 10 MB via `raw.githubusercontent.com`). |
| `js/store.js` | Grava os ficheiros diretamente no formato IDBFS do Emscripten (IndexedDB `/hl`). |
| `js/game.js` | Arranca o motor, monta `/hl` com IDBFS (`autoPersist`), por isso saves e `config.cfg` ficam guardados. |
| `js/app.js` | Interface, ecrã inteiro, bloqueio em horizontal, resolução. |
| `js/relay.js` | Rede do multijogador: cada datagrama que o motor envia vira um quadro WebSocket para o bridge (`Net` do engine + transporte). |
| `js/a2s.js` | A2S_INFO: pedidos de informação dos servidores (nomes, mapas, jogadores) e leitura de respostas simples e partidas. |
| `js/browser.js` | Painel de multijogador: lista pública FWGS, varrimento LAN, ligações manuais. |
| `tools/bridge.py` | Bridge WebSocket↔UDP (stdlib apenas). O `serve.py` embute-o; para hosting público há `tools/Dockerfile`. Protocolo em `docs/bridge.md`. |
| `tests/` | Testes do bridge, do parser A2S/quadros (node) e uma prova de vida A2S contra a lista pública (`tests/run.sh`). |
| `sw.js` | Cache offline do motor (PWA). |
| `engine/` | Build WebAssembly do Xash3D FWGS (pacote npm `xash3d-fwgs` 1.2.2, MIT) e `engine/hl/` com o client/server do `hlsdk-portable` compilados para wasm. |

Os imports do pacote `xash3d-fwgs` foram ajustados com extensões `.js` para funcionarem como ES modules sem bundler.

## Hosting (GitHub Pages)

O workflow [`.github/workflows/pages.yml`](.github/workflows/pages.yml) publica o site no GitHub Pages
a cada push para `main` (não há build: o repositório é servido como está).

1. No repositório, vai a **Settings → Pages** e escolhe **Source: GitHub Actions**.
2. Faz push para `main` — o action publica em `https://<utilizador>.github.io/<repo>/`.

Tudo usa caminhos relativos, por isso funciona em subpastas do Pages. O download dos dados
do jogo vem do `raw.githubusercontent.com` do Pixelsuft/hl, que envia cabeçalhos CORS,
portanto também funciona a partir do Pages.

## Site puro no GitHub Pages (zero infra)

Sem bridge nem `serve.py` — só o site no Pages, nada a correr em lado
nenhum — o jogo funciona **a solo** e o painel multijogador mostra a **lista
de servidores internet em direto** (nomes, mapas, jogadores; vem da lista
pública da FWGS por HTTPS). O que **não** funciona é entrar em servidores,
sondar ping e os menus do jogo: o Half-Life fala UDP e os browsers não
conseguem enviar UDP por si só — não existe forma serverless disto hoje
(o Cloudflare Workers recebe UDP mas não o sabe enviar). Por isso o motor
WebAssembly precisa sempre de alguém que faça a ponte UDP↔WebSocket: o
`serve.py` (página servida localmente) ou o `tools/bridge.py` (página no
Pages + script na mesma máquina). Sem ponte, o painel avisa antes de tentar
uma junção que nunca ia responder.

## Versão e releases

- O texto da versão (`HL Mobile versão …` no log e nos popups de diagnóstico)
  deixa de ser um número: o workflow do Pages escreve `<branch>@<commit>` em
  `js/version.js` e no `VERSION` do service worker em cada deploy. Localmente
  (`serve.py`) mostra `dev`.
- Cada push para `main` publica também um **GitHub Release** (workflow
  `release.yml`): o título e as notas vêm da descrição do último commit e o
  anexo `hl-mobile-site.zip` é o site completo, pronto a servir por HTTP.

## Limitações

- Opposing Force e Blue Shift usam o código de jogo do Half-Life: são experimentais.
- iPhone: funciona no Safari 16.4+, mas sem bloqueio de orientação. Adiciona ao ecrã principal para ter ecrã inteiro.
- O jogo inteiro fica na RAM durante a sessão (~400–600 MB). Em telemóveis com pouca memória, escolhe *Resolução: Baixa* e fecha outras apps.
- Multijogador:
  - precisa do bridge a correr no mesmo aparelho (ou de um `wss://` próprio); sem ele, o modo solo não muda nada;
  - o bridge só fala IPv4 — servidores apenas-IPv6 da lista são ignorados;
  - o browser de servidores *Internet* dentro do jogo usa o master virtual da
    bridge (funciona com o bridge ligado; ver `docs/bridge.md`); sem bridge
    fica vazio — usa então o painel deste site, que dispensa bridge para
    mostrar a lista;
  - os servidores `gs` da lista (Steam) podem recusar clientes sem autenticação
    Steam — para testar junções, escolhe um servidor **Xash** (sem a etiqueta
    `Steam` no painel); também não uses `-dev 1` nos argumentos: o motor faz
    *debug print* do socket IPv6 interno a cada frame e a consola enche-se de
    `NET_QueuePacket: No such file or directory`, que é ruído, não um erro;
  - alojar partida dentro do browser (listen server) ainda não é suportado; o anfitrião deve correr um servidor dedicado (Xash3D normal também serve).
