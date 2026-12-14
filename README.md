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

## Como funciona

| Ficheiro | O que faz |
|---|---|
| `js/zip.js` | Lê ZIPs grandes ficheiro a ficheiro (`Blob.slice` + `DecompressionStream`), sem carregar tudo para a RAM. |
| `js/dl.js` | Descarrega os dados do jogo do repositório [Pixelsuft/hl](https://github.com/Pixelsuft/hl) (ZIP partido em partes de 10 MB via `raw.githubusercontent.com`). |
| `js/store.js` | Grava os ficheiros diretamente no formato IDBFS do Emscripten (IndexedDB `/hl`). |
| `js/game.js` | Arranca o motor, monta `/hl` com IDBFS (`autoPersist`), por isso saves e `config.cfg` ficam guardados. |
| `js/app.js` | Interface, ecrã inteiro, bloqueio em horizontal, resolução. |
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

## Limitações

- Opposing Force e Blue Shift usam o código de jogo do Half-Life: são experimentais.
- iPhone: funciona no Safari 16.4+, mas sem bloqueio de orientação. Adiciona ao ecrã principal para ter ecrã inteiro.
- O jogo inteiro fica na RAM durante a sessão (~400–600 MB). Em telemóveis com pouca memória, escolhe *Resolução: Baixa* e fecha outras apps.
