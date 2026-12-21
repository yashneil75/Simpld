// Bundle the pinned mainline llama.cpp and QuestWend servers into runtime/llama
// and runtime/questwend for development and Tauri packaging (tauri.conf.json
// copies them to resources/backend/llama and resources/backend/questwend).
//
//   node scripts/bundle-runtime.mjs [windows-cuda|windows-vulkan|macos-metal|linux-cuda|linux-vulkan]
//
// The Vulkan build is bundled for both the CUDA and Vulkan targets.
import { spawnSync } from 'node:child_process';
import { createWriteStream } from 'node:fs';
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
// Eco mode uses QuestWend's qw-server; its Vulkan build is likewise used for
// both CUDA and Vulkan targets.
const questwendRelease = 'b009';
const questwendRepo = 'kishida/questwend';
const questwendAsset = {
  'windows-cuda': `questwend-win-vulkan-x64-${questwendRelease}.zip`,
  'windows-vulkan': `questwend-win-vulkan-x64-${questwendRelease}.zip`,
  'macos-metal': `questwend-macos-metal-arm64-${questwendRelease}.tar.gz`,
  'linux-cuda': `questwend-linux-vulkan-x64-${questwendRelease}.tar.gz`,
  'linux-vulkan': `questwend-linux-vulkan-x64-${questwendRelease}.tar.gz`,
}[target];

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

async function bundleQuestwend(scratch) {
  const destination = resolve('runtime/questwend');
  const archive = join(scratch, questwendAsset);
  const extracted = join(scratch, 'questwend-files');
  await fetchTo(`https://github.com/${questwendRepo}/releases/download/${questwendRelease}/${questwendAsset}`, archive);
  await mkdir(extracted);
  extract(archive, extracted);
  const engineFiles = [];
  for (const entry of await readdir(extracted, { recursive: true, withFileTypes: true })) {
    if (!entry.isFile() && !entry.isSymbolicLink()) continue;
    const file = relative(extracted, join(entry.parentPath ?? entry.path, entry.name));
    const name = entry.name;
    // Only qw-server runs: qw-cli and the bundled READMEs are left out.
    const wanted = /^qw-server(?:\.exe)?$/i.test(name)
      || /^.*\.(?:dll|dylib|so(?:\..*)?)$/i.test(name);
    if (wanted) engineFiles.push(file);
  }
  if (!engineFiles.some((file) => /(?:^|[\\/])qw-server(?:\.exe)?$/.test(file))) {
    throw new Error(`qw-server is missing from the ${target} QuestWend build`);
  }
  await rm(destination, { recursive: true, force: true });
  await mkdir(destination, { recursive: true });
  for (const file of engineFiles) {
    await cp(join(extracted, file), join(destination, file.split(/[\\/]/).at(-1)), {
      dereference: false, verbatimSymlinks: true,
    });
  }
  await writeFile(join(destination, 'BUILD'), `${questwendRelease} ${questwendAsset} (${questwendRepo})\n`);
  console.log(`QuestWend ${questwendRelease} (${target}) -> ${destination}`);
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
  await bundleQuestwend(scratch);
} finally {
  await rm(scratch, { recursive: true, force: true });
}
