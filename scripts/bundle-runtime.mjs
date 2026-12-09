// Download the pinned inference server into runtime/llama (llama.cpp's
// llama-server and its libraries). The backend runs it from there in
// development, and electron-builder ships it as resources/backend/llama beside
// the backend.
//
//   node scripts/bundle-runtime.mjs [windows-cuda|windows-vulkan|macos-metal|linux-cuda|linux-vulkan]
//
// To support a new model architecture, raise `release` to a llama.cpp build
// that has it (https://github.com/ggml-org/llama.cpp/releases).
import { spawnSync } from 'node:child_process';
import { createWriteStream } from 'node:fs';
import { cp, mkdir, mkdtemp, readdir, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { pipeline } from 'node:stream/promises';

const repo = 'ggml-org/llama.cpp';
// b12969 is the first build with Qwen4 support.
const release = 'b13084';
const target = process.argv[2] || ({
  darwin: 'macos-metal', win32: 'windows-vulkan', linux: 'linux-vulkan',
})[process.platform];
const assets = {
  'windows-cuda': [
    `llama-${release}-bin-win-cuda-12.4-x64.zip`,
    'cudart-llama-bin-win-cuda-12.4-x64.zip',
  ],
  'windows-vulkan': [`llama-${release}-bin-win-vulkan-x64.zip`],
  // The macOS builds include Metal.
  'macos-metal': [`llama-${release}-bin-macos-${process.arch}.tar.gz`],
  'linux-cuda': [
    `llama-${release}-bin-ubuntu-cuda-12.8-x64.tar.gz`,
    `cudart-llama-${release}-bin-ubuntu-cuda-12.8-x64.tar.gz`,
  ],
  'linux-vulkan': [`llama-${release}-bin-ubuntu-vulkan-x64.tar.gz`],
}[target];

if (!assets) throw new Error(`Unknown llama.cpp build: ${target}`);

// Windows' own bsdtar extracts zips; a GNU tar earlier on PATH cannot.
const tar = process.platform === 'win32'
  ? join(process.env.SystemRoot ?? 'C:\\Windows', 'System32', 'tar.exe')
  : 'tar';

async function fetchTo(url, file) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`Download failed for ${url}: HTTP ${response.status}`);
  await pipeline(response.body, createWriteStream(file));
}

function extract(archive, into) {
  const result = spawnSync(tar, ['-xf', archive, '-C', into], { stdio: 'inherit' });
  if (result.error || result.status !== 0) {
    throw result.error ?? new Error(`Could not extract ${archive}`);
  }
}

const destination = resolve('runtime/llama');
await rm(destination, { recursive: true, force: true });
await mkdir(destination, { recursive: true });
const scratch = await mkdtemp(join(tmpdir(), 'simpld-runtime-'));
try {
  for (const asset of assets) {
    const archive = join(scratch, asset);
    await fetchTo(`https://github.com/${repo}/releases/download/${release}/${asset}`, archive);
    const extracted = join(scratch, `${asset}-files`);
    await mkdir(extracted);
    extract(archive, extracted);

    const files = await readdir(extracted, { recursive: true });
    const runtimeFiles = files.filter((file) => {
      const name = file.split(/[\\/]/).at(-1);
      return /^(llama-server(?:\.exe)?|.*\.dll|.*\.dylib|.*\.so(?:\..*)?|.*\.metal|LICENSE.*)$/i.test(name);
    });
    if (!runtimeFiles.length) throw new Error(`No runtime files in ${asset}`);
    for (const file of runtimeFiles) {
      const name = file.split(/[\\/]/).at(-1);
      await cp(join(extracted, file), join(destination, name), {
        dereference: false, verbatimSymlinks: true,
      });
    }
    if (asset === assets[0] && !runtimeFiles.some((f) => /(?:^|[\\/])llama-server(?:\.exe)?$/.test(f))) {
      throw new Error(`llama-server is missing from ${asset}`);
    }
  }
  const license = await fetch(`https://raw.githubusercontent.com/${repo}/${release}/LICENSE`);
  if (!license.ok) throw new Error(`Could not fetch llama.cpp license: HTTP ${license.status}`);
  await writeFile(join(destination, 'LICENSE-llama.cpp'), await license.text());
  await writeFile(join(destination, 'BUILD'), `${release} ${target}\n`);
  console.log(`llama.cpp ${release} (${target}) -> ${destination}`);
} finally {
  await rm(scratch, { recursive: true, force: true });
}
