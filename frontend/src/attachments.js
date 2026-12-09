/* Files the person attaches to a message (the composer's + button, drop or paste).
 *
 * Pictures go to the backend as data: URLs, already scaled to 720p (long side
 * ≤ 1280, short side ≤ 720) like backend/images.py does, so they stay small.
 * Other files are read as text and written into the message as
 * <attached_file> blocks, which the model reads and the chat shows as chips
 * (backend/store.py title_of skips them too). */

export const MAX_PICTURES = 4;                 // backend/images.py MAX_IMAGES
const MAX_TEXT_BYTES = 256 * 1024;
const MAX_PICTURE_BYTES = 50 * 1024 * 1024;
const BLOCK = /<attached_file name="([^"]*)">\n([\s\S]*?)\n<\/attached_file>/g;

const fit = (width, height) => {
  const scale = Math.min(1, 1280 / Math.max(width, height), 720 / Math.min(width, height));
  return [Math.max(1, Math.round(width * scale)), Math.max(1, Math.round(height * scale))];
};

async function picture(file) {
  if (file.size > MAX_PICTURE_BYTES) throw new Error(`${file.name} is too big to attach (50 MB at most).`);
  let bitmap;
  try {
    bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' });
  } catch {
    throw new Error(`${file.name} isn't a picture Simpld can read.`);
  }
  const [width, height] = fit(bitmap.width, bitmap.height);
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext('2d');
  context.fillStyle = '#fff'; // transparent parts become white, as in images.py
  context.fillRect(0, 0, width, height);
  context.drawImage(bitmap, 0, 0, width, height);
  bitmap.close();
  return { kind: 'image', name: file.name || 'Pasted picture', url: canvas.toDataURL('image/jpeg', 0.85) };
}

async function textFile(file) {
  if (file.size > MAX_TEXT_BYTES) throw new Error(`${file.name} is too big to attach (256 KB of text at most).`);
  const text = await file.text();
  if (text.includes('\u0000')) throw new Error(`${file.name} isn't a text file. Simpld can attach pictures and text files.`);
  return { kind: 'file', name: (file.name || 'file.txt').replaceAll('"', "'"), text: text.replace(/\r\n/g, '\n') };
}

/** Read the picked files: { added: [...attachments], errors: [...messages] }. */
export async function readFiles(files, already = []) {
  const added = [];
  const errors = [];
  let pictures = already.filter((item) => item.kind === 'image').length;
  for (const file of files) {
    const isPicture = file.type.startsWith('image/') && file.type !== 'image/svg+xml';
    if (isPicture && pictures >= MAX_PICTURES) {
      errors.push(`Attach up to ${MAX_PICTURES} pictures to one message.`);
      continue;
    }
    try {
      added.push(await (isPicture ? picture(file) : textFile(file)));
      if (isPicture) pictures += 1;
    } catch (err) {
      errors.push(err.message);
    }
  }
  return { added, errors: [...new Set(errors)] };
}

/** The message's content (text, then its files) and its pictures. */
export function compose(text, attachments) {
  const files = attachments.filter((item) => item.kind === 'file')
    .map((item) => `<attached_file name="${item.name}">\n${item.text}\n</attached_file>`);
  return {
    content: [text, ...files].filter(Boolean).join('\n\n'),
    images: attachments.filter((item) => item.kind === 'image').map((item) => item.url),
  };
}

/** A sent message's own words and the names of the files it attached. */
export function splitAttachments(content = '') {
  const files = [...content.matchAll(BLOCK)].map((match) => match[1]);
  return { text: files.length ? content.replace(BLOCK, '').trim() : content, files };
}
