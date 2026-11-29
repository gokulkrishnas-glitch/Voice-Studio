/** Render a short synthetic conditioning clip locally from a studio reference. */
export async function shapeReference(
  seed: string,
  pitch: number,
  color: number,
) {
  const source = await fetch(`/api/cast/${encodeURIComponent(seed)}/audio`);
  if (!source.ok)
    throw new Error(
      "Could not load the studio reference. Refresh and try again.",
    );
  const rate = 24000;
  const decoder = new OfflineAudioContext(1, 1, rate);
  const original = await decoder.decodeAudioData(await source.arrayBuffer());
  const speed = Math.pow(2, pitch / 12);
  const frames = Math.ceil(rate * Math.min(30, original.duration / speed));
  const context = new OfflineAudioContext(1, frames, rate);
  const player = context.createBufferSource();
  const filter = context.createBiquadFilter();
  player.buffer = original;
  player.playbackRate.value = speed;
  filter.type = "highshelf";
  filter.frequency.value = 1800;
  filter.gain.value = color;
  player.connect(filter).connect(context.destination);
  player.start();
  const samples = (await context.startRendering()).getChannelData(0);
  return pcmFile(samples, rate, "studio-design.wav");
}

export function pcmFile(samples: Float32Array, rate: number, filename: string) {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const data = new DataView(buffer);
  const label = (offset: number, text: string) =>
    Array.from(text).forEach((c, i) =>
      data.setUint8(offset + i, c.charCodeAt(0)),
    );
  label(0, "RIFF");
  data.setUint32(4, buffer.byteLength - 8, true);
  label(8, "WAVE");
  label(12, "fmt ");
  data.setUint32(16, 16, true);
  data.setUint16(20, 1, true);
  data.setUint16(22, 1, true);
  data.setUint32(24, rate, true);
  data.setUint32(28, rate * 2, true);
  data.setUint16(32, 2, true);
  data.setUint16(34, 16, true);
  label(36, "data");
  data.setUint32(40, samples.length * 2, true);
  let peak = 1;
  for (const sample of samples) peak = Math.max(peak, Math.abs(sample));
  samples.forEach((sample, i) =>
    data.setInt16(44 + i * 2, Math.round((sample / peak) * 32766), true),
  );
  return new File([buffer], filename, { type: "audio/wav" });
}
