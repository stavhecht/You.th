/** AWS Lambda refuses a request over 6 MB, about 4.5 MB of file, before our code sees it. */
const MAX_BYTES = 4 * 1024 * 1024;
/** Plenty for the article's 1216x832 picture, and well under MAX_BYTES once encoded. */
const MAX_PIXELS = 6_000_000;

/**
 * A photo small enough to upload: itself, or a scaled-down copy.
 *
 * GIFs pass as they are, since redrawing one loses its animation. So does a file
 * the browser cannot read: the server's own message says what is wrong with it.
 */
export async function shrinkImage(file: File): Promise<File> {
  if (file.size <= MAX_BYTES || file.type === "image/gif") return file;
  const picture = await createImageBitmap(file).catch(() => null);
  if (!picture) return file;

  const scale = Math.min(1, Math.sqrt(MAX_PIXELS / (picture.width * picture.height)));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(picture.width * scale);
  canvas.height = Math.round(picture.height * scale);
  const context = canvas.getContext("2d");
  if (!context) return file;
  context.drawImage(picture, 0, 0, canvas.width, canvas.height);
  picture.close();

  const encode = (type: string) =>
    new Promise<Blob | null>((done) => canvas.toBlob(done, type, 0.85));
  let blob = await encode("image/webp");
  if (blob?.type !== "image/webp") {
    // Safari cannot write WebP. JPEG has no transparency and would show it as black.
    context.globalCompositeOperation = "destination-over";
    context.fillStyle = "white";
    context.fillRect(0, 0, canvas.width, canvas.height);
    blob = await encode("image/jpeg");
  }
  return blob ? new File([blob], file.name, { type: blob.type }) : file;
}
