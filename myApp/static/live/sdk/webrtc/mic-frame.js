export function encodeMicFrame(pcm, metadata) {
  const bytes = new Uint8Array(pcm.buffer || pcm, pcm.byteOffset || 0, pcm.byteLength);
  if (!metadata) {
    const frame = new Uint8Array(1 + bytes.byteLength);
    frame.set(bytes, 1); // existing tagged-v1 tag 0: A without timestamps
    return frame.buffer;
  }
  // A and B are the microphone (3, 4); S is a shared screen's own sound (7),
  // counted on the microphone's clock.
  if (!['A', 'B', 'S'].includes(metadata.lane) || !Number.isSafeInteger(metadata.sample) || metadata.sample < 0) throw new Error('invalid microphone lane or sample counter');
  const frame = new Uint8Array(9 + bytes.byteLength);
  frame[0] = metadata.lane === 'B' ? 4 : metadata.lane === 'S' ? 7 : 3;
  new DataView(frame.buffer).setBigUint64(1, BigInt(metadata.sample), true);
  frame.set(bytes, 9);
  return frame.buffer;
}

