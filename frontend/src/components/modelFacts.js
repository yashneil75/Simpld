// What Settings → Models says about a model, shared by its rows and the comparison.

export function formatSize(bytes) {
  if (bytes == null) return 'Size unknown';
  if (bytes < 1e9) return `${Math.round(bytes / 1e6)} MB`;
  return `${(bytes / 1e9).toFixed(1)} GB`;
}

const streams = (model) => model.engine === 'simpld';

// How much free memory a model needs, in words.
export function memoryNeeds(model) {
  if (model.min_ram_gb == null) return 'Depends on the SSD streaming mode';
  if (streams(model)) return `${model.min_ram_gb} GB free. More makes it faster.`;
  return `${model.min_ram_gb} GB RAM, or ${model.min_vram_gb} GB on a graphics card`;
}

// [label, tone] where tone is compatible, may-be-slow or insufficient-memory.
export function compatibility(model, system) {
  if (!system || model.min_ram_gb == null) return null;
  // What the computer has, less what the system itself needs. Free memory would count a loaded model against the others.
  const gpu = system.gpu_type;
  const vram = (system.vram_total_gb ?? 0) - 1;
  const ram = system.ram_total_gb - 4;
  if (gpu === 'discrete') {
    if (vram >= model.min_vram_gb) return ['Runs well on this computer', 'compatible'];
    return ram >= model.min_ram_gb ? ['Works, but a bit slow here', 'may-be-slow'] : ['Too big for this computer', 'insufficient-memory'];
  }
  // An iGPU's memory is shared system RAM, so it needs the RAM target.
  if (gpu === 'integrated') {
    // Less room for the expert cache means more reading from the SSD.
    if (streams(model) && ram >= model.min_ram_gb && ram < model.min_vram_gb) return ['Works, but a bit slow here', 'may-be-slow'];
    return ram >= model.min_ram_gb ? ['Runs on this computer', 'compatible'] : ['Too big for this computer', 'insufficient-memory'];
  }
  return ram >= model.min_ram_gb ? ['Works, but slow here', 'may-be-slow'] : ['Too big for this computer', 'insufficient-memory'];
}

export const ENGINES = { simpld: 'Simpld', llama: 'llama.cpp' };

const times = (ratio) => (ratio < 10 ? ratio.toFixed(1).replace(/\.0$/, '') : Math.round(ratio).toString());

// What someone gains and gives up by going from one model to another, in plain sentences.
// Says nothing about a fact either side is missing.
export function tradeoffs(from, to) {
  const lines = [];
  const size = (model) => model.size_bytes ?? model.remote_bytes;
  const ratio = size(to) / size(from);
  if (ratio > 1.05) lines.push(`${to.label} takes ${formatSize(size(to) - size(from))} more disk space (${times(ratio)}× the size).`);
  else if (ratio < 0.95) lines.push(`${to.label} takes ${formatSize(size(from) - size(to))} less disk space.`);
  if (from.min_ram_gb != null && to.min_ram_gb != null && from.min_ram_gb !== to.min_ram_gb) {
    const more = to.min_ram_gb - from.min_ram_gb;
    lines.push(`It needs about ${Math.abs(more)} GB ${more > 0 ? 'more' : 'less'} memory.`);
  }
  const speeds = [from.speed?.output, to.speed?.output];
  if (speeds[0] && speeds[1]) {
    const change = speeds[1] / speeds[0];
    if (change < 0.95) lines.push(`On this computer it writes about ${times(1 / change)}× slower.`);
    else if (change > 1.05) lines.push(`On this computer it writes about ${times(change)}× faster.`);
    else lines.push('On this computer they write at about the same speed.');
  }
  for (const score of to.scores) {
    const other = from.scores.find((item) => item.name === score.name);
    if (!other) continue;
    const gain = score.value - other.value;
    lines.push(`It scores ${Math.abs(gain).toFixed(1)} points ${gain >= 0 ? 'higher' : 'lower'} in ${score.name}, in tests by each version’s makers. They tested separately, so take it as a rough guide.`);
  }
  if (from.vision !== to.vision) lines.push(to.vision ? 'It can see pictures, which the other can’t.' : 'It can’t see pictures, which the other can.');
  if (to.ctx > from.ctx * 1.05) lines.push('It can keep more of a long chat in mind.');
  else if (to.ctx < from.ctx * 0.95) lines.push('It keeps less of a long chat in mind.');
  return lines;
}
