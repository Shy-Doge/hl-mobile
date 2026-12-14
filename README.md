# HL Mobile

Half-Life a correr no browser do telemóvel: motor [Xash3D FWGS](https://github.com/FWGS/xash3d-fwgs) compilado para WebAssembly, com os controlos táteis nativos do motor, ecrã inteiro em horizontal e saves persistentes.

Não inclui ficheiros do jogo. Usas os da tua cópia do Half-Life (Steam).

## Como usar (Android, tudo no telemóvel)

1. No Termux:
   ```sh
   cd hl-mobile
   python3 serve.py          # http://localhost:8080
   ```
2. Abre `http://localhost:8080` no Chrome do telemóvel.
3. **Importar ZIP da pasta valve**: escolhe um ZIP com a pasta `valve` do teu Half-Life
   (`Steam/steamapps/common/Half-Life/valve`). Só é preciso uma vez.
4. **▶ Jogar**: entra em ecrã inteiro e em horizontal.
5. Opcional: no menu do Chrome, *Adicionar ao ecrã principal*, para abrir como app, em ecrã inteiro e offline.

Os controlos táteis (joystick, saltar, disparar, etc.) são os do próprio Xash3D. Podes mudar a posição e o tamanho em **Opções → Touch** no menu do jogo. Também funciona com comando Bluetooth.

## Como funciona

| Ficheiro | O que faz |
|---|---|
| `js/zip.js` | Lê ZIPs grandes ficheiro a ficheiro (`Blob.slice` + `DecompressionStream`), sem carregar tudo para a RAM. |
| `js/store.js` | Grava os ficheiros diretamente no formato IDBFS do Emscripten (IndexedDB `/hl`). |
| `js/game.js` | Arranca o motor, monta `/hl` com IDBFS (`autoPersist`), por isso saves e `config.cfg` ficam guardados. |
| `js/app.js` | Interface, ecrã inteiro, bloqueio em horizontal, resolução. |
| `sw.js` | Cache offline do motor (PWA). |
| `engine/` | Build WebAssembly do Xash3D FWGS (pacote npm `xash3d-fwgs` 1.2.2, MIT) e `engine/hl/` com o client/server do `hlsdk-portable` compilados para wasm. |

Os imports do pacote `xash3d-fwgs` foram ajustados com extensões `.js` para funcionarem como ES modules sem bundler.

## Limitações

- Opposing Force e Blue Shift usam o código de jogo do Half-Life: são experimentais.
- iPhone: funciona no Safari 16.4+, mas sem bloqueio de orientação. Adiciona ao ecrã principal para ter ecrã inteiro.
- O jogo inteiro fica na RAM durante a sessão (~400–600 MB). Em telemóveis com pouca memória, escolhe *Resolução: Baixa* e fecha outras apps.
