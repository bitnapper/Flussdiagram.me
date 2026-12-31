"use strict";

// Only the compiled module survives a selection. The instance owns the entire
// Rust heap, including input and output buffers, and is discarded after use.
let compiled;
async function renderDiagram({ module, model, request }) {
  if (!compiled) {
    const response = await fetch(module);
    if (!response.ok) throw new Error(`Diagramm-Modul: HTTP ${response.status}`);
    compiled = await WebAssembly.compile(await response.arrayBuffer());
  }
  const { exports: api } = await WebAssembly.instantiate(compiled);
  const bytes = new TextEncoder().encode(JSON.stringify([model, request]));
  const input = api.allocate(bytes.length);
  new Uint8Array(api.memory.buffer, input, bytes.length).set(bytes);
  const output = api.render(input, bytes.length);
  const length = new DataView(api.memory.buffer).getUint32(output, true);
  const text = new TextDecoder().decode(new Uint8Array(api.memory.buffer, output + 4, length));
  if (!text.includes("<svg")) throw new Error(text);
  return text;
}

self.onmessage = async ({ data }) => {
  try {
    self.postMessage({ svg: await renderDiagram(data) });
  } catch (error) {
    self.postMessage({ error: error.message });
  }
};
