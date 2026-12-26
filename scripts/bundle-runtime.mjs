// Bundle the pinned mainline llama.cpp server into runtime/llama, and the pinned Simpld
// runtime into runtime/simpld-runtime, for development and Tauri packaging
// (tauri.conf.json copies them to resources/backend/).
//
//   node scripts/bundle-runtime.mjs [windows-cuda|windows-vulkan|macos-metal|linux-cuda|linux-vulkan]
//
// The Vulkan builds are bundled for both the CUDA and Vulkan targets.
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { createReadStream, createWriteStream } from 'node:fs';
import { cp, mkdir, mkdtemp, readdir, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, relative, resolve } from 'node:path';
import { pipeline } from 'node:stream/promises';

const target = process.argv[2] || ({
  darwin: 'macos-metal', win32: 'windows-vulkan', linux: 'linux-vulkan',
})[process.platform];
const llamaRelease = 'b13522';
const llamaRepo = 'ggml-org/llama.cpp';
const llamaAsset = {
  'windows-cuda': `llama-${llamaRelease}-bin-win-vulkan-x64.zip`,
  'windows-vulkan': `llama-${llamaRelease}-bin-win-vulkan-x64.zip`,
  'macos-metal': `llama-${llamaRelease}-bin-macos-arm64.tar.gz`,
  'linux-cuda': `llama-${llamaRelease}-bin-ubuntu-vulkan-x64.tar.gz`,
  'linux-vulkan': `llama-${llamaRelease}-bin-ubuntu-vulkan-x64.tar.gz`,
}[target];
if (!llamaAsset) {
  throw new Error(`Unknown llama.cpp build: ${target}`);
}

// The Simpld runtime: an InferSSD fork that reads a model's experts from the SSD.
const simpldRelease = '261226.854';
const simpldRepo = 'yashneil75/simpld-runtimes';
const [simpldBuild, simpldSha256] = {
  windows: ['windows-x64-vulkan.zip', '7fa9e1ffa05362948b8f23007a7835fac8a8b96d2afcdd8d1dba71cb9a1ad6f4'],
  macos: ['macos-arm64.tar.gz', '057059f036194c8add4260f2188a098d11cb7e7c12e80612ef6e0471ca910b9d'],
  linux: ['linux-x64-vulkan.tar.gz', 'ae3b177743012732491f00f62f8f225bb779e58da1d41c4f0fd6132544ad0562'],
}[target.split('-')[0]];
const simpldAsset = `inferssd-${simpldRelease}-${simpldBuild}`;

// Windows' own bsdtar extracts zips; a GNU tar earlier on PATH cannot.
const tar = process.platform === 'win32'
  ? join(process.env.SystemRoot ?? 'C:\\Windows', 'System32', 'tar.exe')
  : 'tar';

// GitHub's raw host and the release CDN sometimes reset a connection; retry
// network failures (not HTTP errors) a couple of times.
async function open(url, attempts = 3) {
  for (let attempt = 1; ; attempt++) {
    let response;
    try {
      response = await fetch(url);
    } catch (error) {
      if (attempt >= attempts) throw error;
      await new Promise((resolve) => setTimeout(resolve, 2000 * attempt));
      continue;
    }
    if (!response.ok) throw new Error(`Download failed for ${url}: HTTP ${response.status}`);
    return response;
  }
}

async function fetchTo(url, file, attempts = 3) {
  for (let attempt = 1; ; attempt++) {
    try {
      const response = await open(url);
      await pipeline(response.body, createWriteStream(file));
      return;
    } catch (error) {
      if (attempt >= attempts || String(error).includes('HTTP ')) throw error;
      await new Promise((resolve) => setTimeout(resolve, 2000 * attempt));
    }
  }
}

function extract(archive, into) {
  const result = spawnSync(tar, ['-xf', archive, '-C', into], { stdio: 'inherit' });
  if (result.error || result.status !== 0) {
    throw result.error ?? new Error(`${tar} exited with status ${result.status}`);
  }
}

const scratch = await mkdtemp(join(tmpdir(), 'simpld-runtime-'));
try {
  const destination = resolve('runtime/llama');
  const archive = join(scratch, llamaAsset);
  const extracted = join(scratch, 'llama-files');
  await fetchTo(`https://github.com/${llamaRepo}/releases/download/${llamaRelease}/${llamaAsset}`, archive);
  await mkdir(extracted);
  extract(archive, extracted);
  const engineFiles = [];
  for (const entry of await readdir(extracted, { recursive: true, withFileTypes: true })) {
    if (!entry.isFile() && !entry.isSymbolicLink()) continue;
    const file = relative(extracted, join(entry.parentPath ?? entry.path, entry.name));
    const name = entry.name;
    // Only llama-server runs: the other tools' libraries (cli, bench, quantize, ...) are left out.
    const otherTool = /^(?:lib)?llama-(?!server-impl\.)[\w-]+-impl\.(?:dll|dylib|so(?:\..*)?)$/i.test(name);
    const wanted = /^llama-server(?:\.exe)?$/i.test(name)
      || (/^.*\.(?:dll|dylib|so(?:\..*)?)$/i.test(name) && !otherTool)
      || /^(LICENSE.*|NOTICE)$/i.test(name);
    if (wanted) engineFiles.push(file);
  }
  if (!engineFiles.some((f) => /(?:^|[\\/])llama-server(?:\.exe)?$/.test(f))) {
    throw new Error(`llama-server is missing from the ${target} build`);
  }
  await rm(destination, { recursive: true, force: true });
  await mkdir(destination, { recursive: true });
  for (const file of engineFiles) {
    await cp(join(extracted, file), join(destination, file.split(/[\\/]/).at(-1)), {
      dereference: false, verbatimSymlinks: true,
    });
  }
  await writeFile(join(destination, 'BUILD'), `${llamaRelease} ${llamaAsset} (${llamaRepo})\n`);
  console.log(`llama.cpp ${llamaRelease} (${target}) -> ${destination}`);

  const simpldArchive = join(scratch, simpldAsset);
  const simpldFiles = join(scratch, 'simpld-files');
  const simpldDestination = resolve('runtime/simpld-runtime');
  await fetchTo(`https://github.com/${simpldRepo}/releases/download/${simpldRelease}/${simpldAsset}`, simpldArchive);
  const hash = createHash('sha256');
  await pipeline(createReadStream(simpldArchive), hash);
  if (hash.digest('hex') !== simpldSha256) throw new Error(`${simpldAsset} does not match its checksum`);
  await mkdir(simpldFiles);
  extract(simpldArchive, simpldFiles);
  // The package is one folder with its own Python; it runs from wherever it is.
  const [folder] = await readdir(simpldFiles);
  await rm(simpldDestination, { recursive: true, force: true });
  await cp(join(simpldFiles, folder), simpldDestination, {
    recursive: true, dereference: false, verbatimSymlinks: true,
  });
  await writeFile(join(simpldDestination, 'BUILD'), `${simpldRelease} ${simpldAsset} (${simpldRepo})\n`);
  console.log(`Simpld runtime ${simpldRelease} (${target}) -> ${simpldDestination}`);
} finally {
  await rm(scratch, { recursive: true, force: true });
}
