// Downloads game data from the Pixelsuft/hl repo (em-xash browser port).
// The game images live in the repo as one ZIP split into 10 MB parts:
//   <folder>/<name>-0.zip ... <folder>/<name>-N.zip
// The ZIPs contain a normal `valve/` folder, so they go straight into importZip().
// raw.githubusercontent.com sends `Access-Control-Allow-Origin: *`, so this also
// works when the site is hosted on GitHub Pages.

const BASE = 'https://raw.githubusercontent.com/Pixelsuft/hl/main/';
const PART_SIZE = 10485760;

export const REMOTE_GAMES = [
  { id: 'halva_en', label: 'Half-Life EN', folder: 'halva_en_out', parts: 21, bytes: 214283501 },
  { id: 'halva_rus', label: 'Half-Life RUS', folder: 'halva_rus_out', parts: 29, bytes: 303881453 },
  { id: 'opposing_force_en', label: 'Opposing Force EN (experimental)', folder: 'opposing_force_en_out', parts: 22, bytes: 221191140 },
  { id: 'opposing_force_rus', label: 'Opposing Force RUS (experimental)', folder: 'opposing_force_rus_out', parts: 22, bytes: 223479923 },
];

/**
 * Downloads every part of a split ZIP and joins them into one Blob.
 * @param {object} game one of REMOTE_GAMES
 * @param {(done:number, total:number, name:string)=>void} [onProgress]
 * @returns {Promise<Blob>} the complete ZIP
 */
export async function downloadRemoteZip(game, onProgress) {
  const parts = [];
  for (let i = 0; i < game.parts; i++) {
    const url = `${BASE}${game.folder}/${game.id}-${i}.zip`;
    onProgress?.(Math.min(i * PART_SIZE, game.bytes), game.bytes, `parte ${i + 1}/${game.parts}`);
    const r = await fetch(url);
    if (!r.ok) throw new Error(`Falha ao descarregar ${url} (HTTP ${r.status})`);
    parts.push(await r.blob());
  }
  onProgress?.(game.bytes, game.bytes, `${game.parts} partes`);
  return new Blob(parts);
}
