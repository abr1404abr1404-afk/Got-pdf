const ENGINE_BASE = new URL("./pdfium/", import.meta.url).href;

let factoryPromise;

async function loadFactory() {
  if (!factoryPromise) {
    factoryPromise = (async () => {
      try {
        return (await import(ENGINE_BASE + "pdfium.js")).default;
      } catch (error) {
        throw new Error("Could not load the bundled PDFium engine: " + String(error));
      }
    })();
  }
  return factoryPromise;
}

export const ENGINE_BUILD = "bentopdf-pdfium-local@eec153dd0b77d508f4de164c9839cfa855ae0bac";

export async function createEngineModule(options) {
  const createModule = await loadFactory();
  const callerLocateFile = options?.locateFile;
  const module = await createModule({
    ...(options || {}),
    locateFile: (file, prefix) => {
      if (file.endsWith(".wasm")) return ENGINE_BASE + "pdfium.wasm";
      return callerLocateFile
        ? callerLocateFile(file, prefix)
        : prefix + file;
    },
  });
  const requiredExports = [
    "_ec_save_document_for_session",
    "_ec_document_forget_rollback_failure",
  ];
  const missingExports = requiredExports.filter(
    (name) => typeof module[name] !== "function",
  );
  if (missingExports.length) {
    throw new Error(
      "Pinned PDFium engine is missing rollback-safety APIs: " +
        missingExports.join(", "),
    );
  }
  if (typeof module._ec_test_set_failpoint === "function") {
    throw new Error("Pinned PDFium production engine exposes a test-only failpoint");
  }
  return module;
}
