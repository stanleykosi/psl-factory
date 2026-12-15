// Optional Railway build step. Only the signed-off worker and speech model are published.
// No audio, browser session, npm install or external runtime credentials are involved.
import { createHash } from 'node:crypto';
import { mkdir, writeFile } from 'node:fs/promises';

const destination = new URL('../public/voice-en-v1/', import.meta.url);
const pack = 'vosk-model-small-en-us-0.15.tar.gz';
const revision = '0dafd3dd4616e5f3e00cc8c465a96ec655b6a0cd';
const modelHash = 'f0b24bb92a48ca575b6a96500d6b543f0f079c573dfe85bbe16001fc0404e1d8';
const runtimeHash = '29504515526e974f4cb053cf08811c4de5fb2a74007c0a5a957db50eaa8d5d0c';

const credits = [
  'English speech recognition for the PSL Operations Factory.',
  'Vosk Browser 0.0.8, Apache License 2.0.',
  "Bindings and browser utilities. Copyright 2020 Denis Treskunov. Copyright 2021 Ciaran O'Reilly.",
  'https://github.com/ccoreilly/vosk-browser · https://unpkg.com/vosk-browser@0.0.8/?meta',
  'PSL extracts the bundled recognizer worker, restricts network access and supplies a local microphone adapter.',
  'Vosk API by Alpha Cephei Inc. and contributors, Apache License 2.0. https://github.com/alphacep/vosk-api',
  'US English model vosk-model-small-en-us-0.15. Copyright 2020 Alpha Cephei Inc. Apache License 2.0.',
  'https://alphacephei.com/vosk/models · browser packaging from ccoreilly/vosk-browser, revision ' + revision,
  'The model is unmodified. The accompanying LICENSE.txt applies to the engine and model.',
].join('\n');

async function pinned(urls, expected, size) {
  for (const url of urls) {
    try {
      const response = await fetch(url, { signal: AbortSignal.timeout(55000), redirect: 'error' });
      if (!response.ok || Number(response.headers.get('content-length')) > size) {
        await response.body?.cancel();
        continue;
      }
      const chunks = [];
      let received = 0;
      for await (const chunk of response.body) {
        received += chunk.length;
        if (received > size) throw new Error('Unexpected length');
        chunks.push(chunk);
      }
      const bytes = Buffer.concat(chunks);
      if (received === size && createHash('sha256').update(bytes).digest('hex') === expected) return bytes;
    } catch { /* An alternate origin is allowed only for the identical bytes. */ }
  }
  throw new Error('Unavailable asset or integrity mismatch at ' + new URL(urls[0]).hostname);
}

// The pinned release is a UMD wrapper around a single embedded browser worker. Decode
// its worker payload without evaluating the package or shipping the wrapper to the page.
function engine(bytes) {
  const source = bytes.toString('utf8');
  const marker = "createBase64WorkerFactory('";
  const index = source.indexOf(marker);
  const start = index + marker.length;
  const end = source.indexOf("'", start);
  if (index < 0 || end - start < 4000000) throw new Error('Unrecognized speech bundle');
  const worker = Buffer.from(source.slice(start, end), 'base64').toString('utf8');
  if (!worker.includes('retrieveFinalResult') || !worker.includes('downloadAndExtract')) {
    throw new Error('Unrecognized speech worker');
  }
  const guard = [
    '/* eslint-disable */',
    '/* Vosk Browser, Apache-2.0. Extracted by PSL with local network restrictions. See NOTICE.txt. */',
    '(() => {',
    '  const read = self.fetch.bind(self);',
    '  const pack = new URL("./english-f0b24bb9.tar.gz", self.location.href).href;',
    '  const integrity = "sha256-' + Buffer.from(modelHash, 'hex').toString('base64') + '";',
    '  let cacheOnly = false;',
    '  self.fetch = (input) => {',
    '    const url = new URL(input instanceof Request ? input.url : input, self.location.href);',
    '    if (url.protocol === "data:") return read(url);',
    '    if (cacheOnly || url.href !== pack) throw new Error("Unexpected speech asset");',
    '    return read(pack, { credentials: "omit", mode: "same-origin", redirect: "error", integrity });',
    '  };',
    '  self.addEventListener("message", function seal(event) {',
    '    if (event.data?.action === "load") cacheOnly = event.data.cacheOnly === true;',
    '    if (event.data?.action !== "create") return;',
    '    self.removeEventListener("message", seal);',
    '    self.fetch = self.WebSocket = self.XMLHttpRequest = self.importScripts = undefined;',
    '  });',
    '})();',
  ].join('\n');
  return guard + '\n' + worker;
}

async function prepare() {
  const [runtime, model, license] = await Promise.all([
    pinned(['https://cdn.jsdelivr.net/npm/vosk-browser@0.0.8/dist/vosk.js',
            'https://unpkg.com/vosk-browser@0.0.8/dist/vosk.js'], runtimeHash, 5804767),
    pinned(['https://raw.githubusercontent.com/ccoreilly/vosk-browser/' + revision + '/models/' + pack,
            'https://ccoreilly.github.io/vosk-browser/models/' + pack], modelHash, 41184862),
    pinned(['https://www.apache.org/licenses/LICENSE-2.0.txt'],
           'cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30', 11358),
  ]);
  const gitObject = createHash('sha1').update('blob ' + model.length + '\0').update(model).digest('hex');
  if (gitObject !== 'e3d1cd066774967367b0a0f313cbb6379587d353') throw new Error('Unexpected model revision');
  const worker = engine(runtime);
  await mkdir(destination, { recursive: true });
  await Promise.all([
    writeFile(new URL('NOTICE.txt', destination), credits),
    writeFile(new URL('LICENSE.txt', destination), license),
    writeFile(new URL('english-f0b24bb9.tar.gz', destination), model),
  ]);
  await writeFile(new URL('recognizer-29504515.js', destination), worker);
  console.log('Pinned on-device English dictation is available.');
}

// Speech is optional. A failed asset check must never block typed chat or trigger a cloud fallback.
try { await prepare(); }
catch (error) { console.warn('On-device English pack omitted.', error.message); }
