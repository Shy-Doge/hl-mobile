// Minimal streaming ZIP reader for very large archives (hundreds of MB) on phones.
// Reads the central directory with Blob.slice and inflates one entry at a time with
// DecompressionStream, so the whole archive is never held in memory.

const SIG_EOCD = 0x06054b50;
const SIG_EOCD64_LOCATOR = 0x07064b50;
const SIG_EOCD64 = 0x06064b50;
const SIG_CENTRAL = 0x02014b50;
const SIG_LOCAL = 0x04034b50;

async function readBytes(blob, start, end) {
  return new DataView(await blob.slice(start, end).arrayBuffer());
}

function u64(view, off) {
  return Number(view.getBigUint64(off, true));
}

/**
 * @param {Blob} blob
 * @returns {Promise<Array<{name:string, method:number, flags:number, compSize:number, size:number, offset:number, dir:boolean}>>}
 */
export async function listZip(blob) {
  const tailLen = Math.min(blob.size, 65536 + 22);
  const tailStart = blob.size - tailLen;
  const tail = await readBytes(blob, tailStart, blob.size);

  let eocd = -1;
  for (let i = tail.byteLength - 22; i >= 0; i--) {
    if (tail.getUint32(i, true) === SIG_EOCD) { eocd = i; break; }
  }
  if (eocd < 0) throw new Error('Não é um ficheiro ZIP válido.');

  let count = tail.getUint16(eocd + 10, true);
  let cdSize = tail.getUint32(eocd + 12, true);
  let cdOffset = tail.getUint32(eocd + 16, true);

  if (count === 0xffff || cdSize === 0xffffffff || cdOffset === 0xffffffff) {
    const loc = eocd - 20;
    if (loc < 0 || tail.getUint32(loc, true) !== SIG_EOCD64_LOCATOR) {
      throw new Error('ZIP64 inválido.');
    }
    const eocd64Off = u64(tail, loc + 8);
    const z = await readBytes(blob, eocd64Off, eocd64Off + 56);
    if (z.getUint32(0, true) !== SIG_EOCD64) throw new Error('ZIP64 inválido.');
    count = u64(z, 32);
    cdSize = u64(z, 40);
    cdOffset = u64(z, 48);
  }

  const cd = await readBytes(blob, cdOffset, cdOffset + cdSize);
  const dec = new TextDecoder('utf-8');
  const entries = [];
  let p = 0;
  for (let n = 0; n < count; n++) {
    if (cd.getUint32(p, true) !== SIG_CENTRAL) throw new Error('Diretório central do ZIP corrompido.');
    const flags = cd.getUint16(p + 8, true);
    const method = cd.getUint16(p + 10, true);
    let compSize = cd.getUint32(p + 20, true);
    let size = cd.getUint32(p + 24, true);
    const nameLen = cd.getUint16(p + 28, true);
    const extraLen = cd.getUint16(p + 30, true);
    const commentLen = cd.getUint16(p + 32, true);
    let offset = cd.getUint32(p + 42, true);
    const name = dec.decode(new Uint8Array(cd.buffer, cd.byteOffset + p + 46, nameLen));

    // ZIP64 extended information extra field
    let e = p + 46 + nameLen;
    const eEnd = e + extraLen;
    while (e + 4 <= eEnd) {
      const id = cd.getUint16(e, true);
      const len = cd.getUint16(e + 2, true);
      if (id === 0x0001) {
        let q = e + 4;
        if (size === 0xffffffff) { size = u64(cd, q); q += 8; }
        if (compSize === 0xffffffff) { compSize = u64(cd, q); q += 8; }
        if (offset === 0xffffffff) { offset = u64(cd, q); q += 8; }
      }
      e += 4 + len;
    }

    entries.push({ name, method, flags, compSize, size, offset, dir: name.endsWith('/') });
    p += 46 + nameLen + extraLen + commentLen;
  }
  return entries;
}

/**
 * @param {Blob} blob
 * @param {{method:number, flags:number, compSize:number, offset:number, name:string}} entry
 * @returns {Promise<Uint8Array>}
 */
export async function readEntry(blob, entry) {
  if (entry.flags & 1) throw new Error(`Ficheiro encriptado no ZIP: ${entry.name}`);
  const h = await readBytes(blob, entry.offset, entry.offset + 30);
  if (h.getUint32(0, true) !== SIG_LOCAL) throw new Error(`Cabeçalho local inválido: ${entry.name}`);
  const start = entry.offset + 30 + h.getUint16(26, true) + h.getUint16(28, true);
  const data = blob.slice(start, start + entry.compSize);

  if (entry.method === 0) return new Uint8Array(await data.arrayBuffer());
  if (entry.method === 8) {
    const stream = data.stream().pipeThrough(new DecompressionStream('deflate-raw'));
    return new Uint8Array(await new Response(stream).arrayBuffer());
  }
  throw new Error(`Método de compressão não suportado (${entry.method}) em ${entry.name}. Usa ZIP normal (deflate).`);
}
