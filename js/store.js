// Game data storage. Writes straight into the IndexedDB layout used by Emscripten's
// IDBFS, so the engine can mount it with FS.syncfs() and keep saves/config there too.
// Format (Emscripten IDBFS, DB_VERSION 21): database name = mount point, object store
// "FILE_DATA", key = absolute path, value = { timestamp: Date, mode, contents? }.

import { listZip, readEntry } from './zip.js';

export const MOUNT = '/hl';
const DB_VERSION = 21;
const STORE = 'FILE_DATA';
const MODE_DIR = 0o40777;
const MODE_FILE = 0o100666;

// Files the web engine can never use (native libraries / executables).
const SKIP_EXT = /\.(dll|exe|so|dylib|pdb|lib|exp|bat|sh|vpk)$/i;

function openDB() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(MOUNT, DB_VERSION);
    req.onupgradeneeded = () => {
      const db = req.result;
      const store = db.objectStoreNames.contains(STORE)
        ? req.transaction.objectStore(STORE)
        : db.createObjectStore(STORE);
      if (!store.indexNames.contains('timestamp')) {
        store.createIndex('timestamp', 'timestamp', { unique: false });
      }
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

function txDone(tx) {
  return new Promise((resolve, reject) => {
    tx.oncomplete = () => resolve();
    tx.onerror = tx.onabort = () => reject(tx.error || new Error('Falha ao gravar no IndexedDB'));
  });
}

/** Lists the game folders (those containing liblist.gam) that are installed. */
export async function installedGames() {
  const db = await openDB();
  try {
    const tx = db.transaction(STORE, 'readonly');
    const keys = await new Promise((resolve, reject) => {
      const r = tx.objectStore(STORE).getAllKeys(IDBKeyRange.bound(MOUNT + '/', MOUNT + '/￿'));
      r.onsuccess = () => resolve(r.result);
      r.onerror = () => reject(r.error);
    });
    const games = [];
    let saves = 0;
    for (const k of keys) {
      const m = /^\/hl\/([^/]+)\/liblist\.gam$/i.exec(k);
      if (m) games.push(m[1]);
      if (/\/save\/[^/]+\.sav$/i.test(k)) saves++;
    }
    return { games: games.sort(), files: keys.length, saves };
  } finally {
    db.close();
  }
}

export async function wipe() {
  await new Promise((resolve, reject) => {
    const r = indexedDB.deleteDatabase(MOUNT);
    r.onsuccess = () => resolve();
    r.onerror = () => reject(r.error);
    r.onblocked = () => reject(new Error('Fecha outros separadores com o jogo aberto e tenta de novo.'));
  });
}

/**
 * Imports a ZIP containing a game folder (e.g. valve/ with liblist.gam).
 * Anything above the game folder (e.g. "Half-Life/") is stripped.
 * @param {File} file
 * @param {(done:number, total:number, name:string)=>void} onProgress
 */
export async function importZip(file, onProgress) {
  const entries = await listZip(file);
  let prefix = '';

  // Zipped the *contents* of valve/ instead of the folder itself: liblist.gam at the top.
  const names = entries.map((e) => e.name.replace(/\\/g, '/'));
  if (names.some((n) => /^liblist\.gam$/i.test(n)) && !names.some((n) => /\/liblist\.gam$/i.test(n))) {
    prefix = 'valve/';
    for (const e of entries) e.name = prefix + e.name.replace(/\\/g, '/');
  }

  // Find the root: the folder that contains the game folders (those with liblist.gam).
  const roots = entries
    .map((e) => e.name.replace(/\\/g, '/'))
    .map((n) => /^(.*?)([^/]+)\/liblist\.gam$/i.exec(n))
    .filter(Boolean)
    .map((m) => m[1])
    .filter((r) => !r.startsWith('__MACOSX'));
  if (!roots.length) {
    throw new Error('Não encontrei "liblist.gam" no ZIP. O ZIP tem de conter a pasta "valve" do Half-Life.');
  }
  const root = roots.sort((a, b) => a.length - b.length)[0];

  const files = entries.filter((e) => {
    const n = e.name.replace(/\\/g, '/');
    // Empty files named like a folder the engine writes into (the Pixelsuft/hl ZIPs
    // contain an empty file "valve/SAVE") would hide the real folder: skip them.
    if (e.size === 0 && /(^|\/)save$/i.test(n)) return false;
    return !e.dir && n.startsWith(root) && !n.includes('__MACOSX/') && !SKIP_EXT.test(n);
  });
  const totalBytes = files.reduce((s, e) => s + e.size, 0);

  const db = await openDB();
  try {
    const now = new Date();
    const dirs = new Set();
    let doneBytes = 0;
    let batch = [];
    let batchBytes = 0;

    const flush = async () => {
      if (!batch.length) return;
      const tx = db.transaction(STORE, 'readwrite');
      const store = tx.objectStore(STORE);
      for (const [path, value] of batch) store.put(value, path);
      await txDone(tx);
      batch = [];
      batchBytes = 0;
    };

    for (const e of files) {
      const rel = e.name.replace(/\\/g, '/').slice(root.length).replace(/^\/+/, '');
      const path = `${MOUNT}/${rel}`;

      // parent directories
      const parts = path.split('/');
      for (let i = 3; i < parts.length; i++) {
        const d = parts.slice(0, i).join('/');
        if (!dirs.has(d)) {
          dirs.add(d);
          batch.push([d, { timestamp: now, mode: MODE_DIR }]);
        }
      }

      const contents = await readEntry(file, e);
      batch.push([path, { timestamp: now, mode: MODE_FILE, contents }]);
      batchBytes += contents.byteLength;
      doneBytes += e.size;
      onProgress?.(doneBytes, totalBytes, rel);

      if (batchBytes > 16 * 1024 * 1024 || batch.length > 400) await flush();
    }
    await flush();
  } finally {
    db.close();
  }
  return { files: files.length, bytes: totalBytes };
}
