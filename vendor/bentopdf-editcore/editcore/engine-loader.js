import { ENGINE_BUILD as UPSTREAM_BUILD } from "./engine-version.js";

const ENGINE_BASE =
  "https://cdn.jsdelivr.net/gh/alam00000/bentopdf-pdfium-viewer@3f6b6114b166760de18923d9e737932a5c0adbcb/packages/pdfium/src/vendor/";

let factoryPromise;

async function loadFactory() {
  if (!factoryPromise) {
    factoryPromise = (async () => {
      try {
        return (await import(ENGINE_BASE + "pdfium.js")).default;
      } catch (firstError) {
        const rawBase =
          "https://raw.githubusercontent.com/alam00000/bentopdf-pdfium-viewer/3f6b6114b166760de18923d9e737932a5c0adbcb/packages/pdfium/src/vendor/";
        try {
          return (await import(rawBase + "pdfium.js")).default;
        } catch (secondError) {
          throw new Error(
            "Could not download the pinned BentoPDF PDFium engine. " +
              String(secondError || firstError)
          );
        }
      }
    })();
  }
  return factoryPromise;
}

export const ENGINE_BUILD = "bentopdf-pdfium@3f6b6114b166";

export async function createEngineModule(options) {
  const createModule = await loadFactory();
  const callerLocateFile = options?.locateFile;
  return createModule({
    ...(options || {}),
    locateFile: (file, prefix) => {
      if (file.endsWith(".wasm")) return ENGINE_BASE + "pdfium.wasm";
      return callerLocateFile
        ? callerLocateFile(file, prefix)
        : prefix + file;
    },
  });
}
