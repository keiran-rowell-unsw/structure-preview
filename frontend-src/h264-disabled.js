// Structure Preview does not expose Mol* MP4 export. Keeping this tiny API stub
// prevents the unused H.264 encoder and embedded WebAssembly from entering the
// browser bundle while satisfying Mol*'s static extension import.
export async function createH264MP4Encoder() {
  throw new Error('MP4 export is disabled in Structure Preview');
}
