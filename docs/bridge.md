# Protocolo do bridge HL Mobile (WebSocket <-> UDP)

O motor Xash3D dentro do WebAssembly não tem rede própria: cada chamada de
`socket/sendto/recvfrom` é delegada para JavaScript (`engine/net/net.js` +
`js/relay.js`). O **bridge** (`tools/bridge.py`, também embutido no `serve.py`)
é o programa que transforma esses pedidos em UDP real.

```
browser (WASM)  --WebSocket-->  bridge  --UDP-->  servidor Half-Life
       ^                        (127.0.0.1         (LAN ou internet)
       |                         ou wss://...)
   quadros binários
```

## Porquê 127.0.0.1 funciona mesmo em páginas https

Os browsers consideram `ws://127.0.0.1` um endereço fidedigno (*trustworthy*),
por isso uma página servida por HTTPS — como o GitHub Pages — pode abrir uma
WebSocket para um bridge no mesmo aparelho sem erros de *mixed content*. É o
que torna o multijogador utilizável sem certificado nem alojamento extra:
corre-se o bridge no telemóvel (Termux) ou no PC, e já está. O Chrome pode
pedir uma permissão «aceder à rede local» na primeira ligação — permite-se.

## Quadro de datagramas (frame binário)

Todos os quadros binários, nos dois sentidos:

| bytes | conteúdo                          |
|-------|-----------------------------------|
| 0     | versão = `1`                      |
| 1     | família = `1` (IPv4)              |
| 2–5   | endereço IPv4 (host order, 4 octetos) |
| 6–7   | porto, big-endian                 |
| 8–    | payload do datagrama UDP          |

- Cliente → bridge: o endereço de **destino** do datagrama.
- Bridge → cliente: o endereço de **origem** de quem respondeu
  (o motor precisa de ver o IP real do servidor).

Exceções tratadas pelo bridge:
- destino `0.0.0.0` ou porto `0` → ignorado em silêncio
  (placeholder do motor para multicast IPv6);
- payload vazio → ignorado;
- destino `255.255.255.255` → enviado com `SO_BROADCAST` (varrimento LAN);
- > 3000 datagramas/s por sessão → excedente descartado (UDP-like).

## Controlo (quadros de texto JSON)

| pedido                        | resposta                                                  |
|-------------------------------|-----------------------------------------------------------|
| `{"op":"ping","t":<x>}`       | `{"op":"pong","t":<x>}`                                   |
| `{"op":"info"}`               | `{"op":"info","bridge":"hlbridge","version":"…","udp_port":N,"sid":"…"}` |
| `{"op":"close"}`              | (encerra a sessão e destrói a stickiness)                 |
| JSON inválido/op desconhecido | `{"op":"error","msg":"…"}`                                |

Ping de controlo WebSocket (opcode 0x9) recebe pong (0xA) normalmente.

## Stickiness de sessão (`?sid=`)

Cada página abre a WebSocket com `?sid=<id>` (gerado e guardado em
`sessionStorage`). A cada sid corresponde um socket UDP privado:

- vários jogadores podem usar o mesmo bridge sem se confundirem;
- se a página recarregar e reconectar com o mesmo sid dentro de 180 s, o
  MESMO socket é reaproveitado — o servidor de jogo nunca vê o endereço do
  cliente mudar a meio da partida;
- durante a recolha, o socket continua a ouvir (os pacotes que chegam sem
  ninguém ligado perdem-se, como UDP merece);
- `{"op":"close"}` destrói imediatamente.

## Alojar um bridge público

Para jogar pela internet com amigos, basta um bridge acessível por `wss://`
(o `s` é obrigatório em páginas https):

```sh
docker build -t hlbridge tools/          # na raíz do repositório
docker run -d --name hlbridge -p 8090:8090 hlbridge
```

E pôr o bridge atrás de TLS — nginx/caddy/traefik ou um túnel cloudflared:

```sh
cloudflared tunnel --url http://localhost:8090   # dá um wss:// à borla
```

Depois é só partilhar `wss://o.teu.host/relay` — cada jogador cola o endereço
no campo *Bridge* do painel de multijogador.

## Formato da lista pública

O painel usa a lista HTTP da comunidade FWGS
(`https://xash.su/server-list/v1/servers/<gamedir>`) — a mesma que o motor
traz como *masterstatic* por omissão:

```
# valve server list
ip 51.91.249.12:27017     <- servidor Xash (protocolo 49)
gs 104.239.127.57:27015   <- servidor GoldSrc/Steam (protocolo 48)
```

Comentários com `#` ou `//`; entradas IPv6 são ignoradas pelo bridge.

## Master virtual (lista de servidores dentro do jogo)

O menu *Servidores Internet* do jogo não usa HTTP: envia por UDP um
`A2M_SCAN_REQUEST` (`1\xff0.0.0.0:0\0` + info) aos masters registados — e o
WASM não tem TCP, logo o motor nunca falaria com a lista HTTP da FWGS.

A bridge faz-se passar por esse master: `js/app.js` executa ao arrancar

```
addmaster 127.0.0.1:27010      ; servidores Xash  (protocolo 49)
addmaster 127.0.0.1:27011 gs   ; servidores GoldSrc/Steam (48)
```

Quando um datagrama para estas portas começa por `1\xff`, a bridge **não**
o envia para a rede: responde com a mesma lista FWGS que o painel usa
(obtida por HTTP, cache de `MASTER_CACHE_SECONDS`; gamedir desconhecido cai
para `valve`). A resposta segue exatamente o que `CL_ServerList`
(engine/client/cl_main.c) lê:

```
FF FF FF FF "f\n"                       ; cabeçalho + M2A_SERVERSLIST
[0x7F + chave(4) + reservado(1)]        ; só no pedido de protocolo 49
(ip[4] + porta BE[2])*                  ; um registo por servidor
0.0.0.0:0                               ; terminador (registo com porta 0)
```

Depois o motor sonda cada servidor com A2S pelo caminho normal dos quadros
de datagrama — o mesmo caminho do painel — por isso o ping que aparece no
menu do jogo é o mesmo do painel. O menu *LAN Games* (`localservers`,
broadcast 255.255.255.255:27015+) também funciona com a bridge ligada.
