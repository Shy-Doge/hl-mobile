// Starts the Xash3D FWGS WebAssembly engine with the game data stored by store.js.
import { Xash3D } from '../engine/index.js';
import { MOUNT } from './store.js';

const ENGINE = new URL('../engine/', import.meta.url).href;
const HL_SERVER = ENGINE + 'hl/hl_emscripten_wasm32.wasm';

// Names the engine asks for -> where they live in this site.
const FILES = {
  'xash.wasm': ENGINE + 'xash.wasm',
  'filesystem_stdio.wasm': ENGINE + 'filesystem_stdio.wasm',
  'libref_webgl2.wasm': ENGINE + 'libref_webgl2.wasm',
  'libref_soft.wasm': ENGINE + 'libref_soft.wasm',
  'cl_dlls/menu_emscripten_wasm32.wasm': ENGINE + 'libmenu.wasm',
  'cl_dlls/client_emscripten_wasm32.wasm': ENGINE + 'hl/client_emscripten_wasm32.wasm',
  'dlls/hl_emscripten_wasm32.wasm': HL_SERVER,
  // Expansions use the Half-Life game code as a fallback (experimental).
  'dlls/opfor_emscripten_wasm32.wasm': HL_SERVER,
  'dlls/bshift_emscripten_wasm32.wasm': HL_SERVER,
};

const EXTRA_LIBS = {
  gearbox: ['dlls/opfor_emscripten_wasm32.wasm'],
  bshift: ['dlls/bshift_emscripten_wasm32.wasm'],
};

function syncfs(FS, populate) {
  return new Promise((resolve, reject) => FS.syncfs(populate, (err) => (err ? reject(err) : resolve())));
}

/**
 * @param {object} o
 * @param {HTMLCanvasElement} o.canvas
 * @param {string} o.game       game folder, e.g. "valve"
 * @param {number} o.width
 * @param {number} o.height
 * @param {'gles3compat'|'soft'} o.renderer
 * @param {string[]} o.extraArgs
 * @param {(line:string)=>void} o.log
 * @param {(text:string)=>void} o.status
 */
export async function startGame(o) {
  const args = [
    '-windowed',
    '-width', String(o.width),
    '-height', String(o.height),
    '+touch_enable', '1',
    ...(o.game && o.game !== 'valve' ? ['-game', o.game] : []),
    ...o.extraArgs,
  ];

  o.status('A carregar o motor…');
  const xash = new Xash3D({
    canvas: o.canvas,
    renderer: o.renderer,
    arguments: args,
    filesMap: { ...FILES },
    dynamicLibraries: [...(EXTRA_LIBS[o.game] || [])],
    module: {
      locateFile: (p) => FILES[p] ?? ENGINE + p,
      print: o.log,
      printErr: o.log,
      onExit: () => location.reload(),
    },
  });
  await xash.init();

  const { FS } = xash.em;
  o.status('A ler os ficheiros do jogo…');
  FS.mkdir(MOUNT);
  FS.mount(FS.filesystems.IDBFS, { autoPersist: true }, MOUNT);
  await syncfs(FS, true);

  // Engine add-ons (menu graphics, touch button icons). Only written once so it is not
  // re-saved to IndexedDB on every launch.
  if (!FS.analyzePath(MOUNT + '/extras.pk3').exists) {
    const r = await fetch(ENGINE + 'valve/extras.pk3');
    if (!r.ok) throw new Error('Falha ao descarregar extras.pk3');
    FS.writeFile(MOUNT + '/extras.pk3', new Uint8Array(await r.arrayBuffer()));
  }

  FS.chdir(MOUNT);

  // Saves and settings are persisted automatically (autoPersist); flush again when the
  // app goes to the background, because the phone may kill the tab.
  const flush = () => syncfs(FS, false).catch((e) => o.log('Erro a gravar: ' + e));
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'hidden') flush();
  });
  window.addEventListener('pagehide', flush);

  o.status('');
  xash.main();
  return xash;
}
