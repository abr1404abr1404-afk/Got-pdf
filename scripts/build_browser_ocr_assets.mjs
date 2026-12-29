#!/usr/bin/env node
/**
 * Build same-origin browser OCR assets from integrity-pinned npm archives.
 *
 * This script deliberately downloads only pinned npm tarballs, verifies each
 * archive's SHA-512 SRI before extraction, and writes a SHA-256 manifest for
 * every emitted file. It does not alter the browser runtime until index.html
 * explicitly opts into these same-origin paths.
 */
import crypto from "node:crypto";
import fs from "node:fs/promises";
import path from "node:path";
import os from "node:os";
import { execFileSync } from "node:child_process";

const ROOT = process.cwd();
const OUTPUT = path.join(ROOT, "static", "vendor", "ocr");
const MANIFEST = path.join(ROOT, "static", "runtime-manifest.json");

const packages = [
  {
    name: "tesseract.js",
    version: "5.1.1",
    url: "https://registry.npmjs.org/tesseract.js/-/tesseract.js-5.1.1.tgz",
    integrity: "sha512-lzVl/Ar3P3zhpUT31NjqeCo1f+D5+YfpZ5J62eo2S14QNVOmHBTtbchHm/YAbOOOzCegFnKf4B3Qih9LuldcYQ==",
    license: "Apache-2.0",
    files: [
      ["dist/tesseract.min.js", "tesseract.min.js"],
      ["dist/worker.min.js", "worker.min.js"]
    ],
    notices: [["LICENSE.md", "licenses/tesseract.js-LICENSE.md"]]
  },
  {
    name: "tesseract.js-core",
    version: "5.1.1",
    url: "https://registry.npmjs.org/tesseract.js-core/-/tesseract.js-core-5.1.1.tgz",
    integrity: "sha512-KX3bYSU5iGcO1XJa+QGPbi+Zjo2qq6eBhNjSGR5E5q0JtzkoipJKOUQD7ph8kFyteCEfEQ0maWLu8MCXtvX5uQ==",
    license: "Apache-2.0",
    files: [
      ["tesseract-core-lstm.wasm.js", "core/tesseract-core-lstm.wasm.js"],
      ["tesseract-core-lstm.wasm", "core/tesseract-core-lstm.wasm"],
      ["tesseract-core-simd-lstm.wasm.js", "core/tesseract-core-simd-lstm.wasm.js"],
      ["tesseract-core-simd-lstm.wasm", "core/tesseract-core-simd-lstm.wasm"]
    ],
    notices: [["LICENSE", "licenses/tesseract.js-core-LICENSE"]]
  },
  {
    name: "@tesseract.js-data/ara",
    version: "1.0.0",
    url: "https://registry.npmjs.org/@tesseract.js-data/ara/-/ara-1.0.0.tgz",
    integrity: "sha512-bB60Av6dsv9LRUrlaM6SgnAwjUpdbanw9Jf3mbhDCZAhX7Cp8u7YjI8EWfCvMhH3R2QJT/2EA8cijqPANOhwaA==",
    license: "MIT",
    files: [["4.0.0_best_int/ara.traineddata.gz", "lang/ara.traineddata.gz"]],
    notices: [
      ["MIT-PERMISSION.txt", "licenses/ara-MIT-PERMISSION.txt"]
    ]
  },
  {
    name: "@tesseract.js-data/eng",
    version: "1.0.0",
    url: "https://registry.npmjs.org/@tesseract.js-data/eng/-/eng-1.0.0.tgz",
    integrity: "sha512-mbTumm6KQPUHyzTPQaF3ObXYnx0SqqfV2nabqFVQBwD6Kl7PhGSLSzOlfFTWy0P3BjghaSKA2W9GB19Jk+ZcTg==",
    license: "MIT",
    files: [["4.0.0_best_int/eng.traineddata.gz", "lang/eng.traineddata.gz"]],
    notices: [
      ["MIT-PERMISSION.txt", "licenses/eng-MIT-PERMISSION.txt"]
    ]
  }
];

function digest(algorithm, bytes, encoding = "hex") {
  return crypto.createHash(algorithm).update(bytes).digest(encoding);
}

async function downloadVerified(pkg, tempDir) {
  const url = new URL(pkg.url);
  if (url.protocol !== "https:" || url.hostname !== "registry.npmjs.org") {
    throw new Error(`Refusing non-registry package URL for ${pkg.name}`);
  }
  const response = await fetch(url, { redirect: "error" });
  if (!response.ok) throw new Error(`Download failed for ${pkg.name}: HTTP ${response.status}`);
  const archive = Buffer.from(await response.arrayBuffer());
  const expected = pkg.integrity.slice("sha512-".length);
  const actual = digest("sha512", archive, "base64");
  if (actual !== expected) throw new Error(`SRI mismatch for ${pkg.name}@${pkg.version}`);

  const archivePath = path.join(tempDir, `${pkg.name.replaceAll("/", "_")}.tgz`);
  const extractDir = path.join(tempDir, pkg.name.replaceAll("/", "_"));
  await fs.writeFile(archivePath, archive, { flag: "wx" });
  await fs.mkdir(extractDir, { recursive: true });
  execFileSync("tar", ["-xzf", archivePath, "-C", extractDir, "--strip-components=1"], { stdio: "pipe" });
  return extractDir;
}

async function copyRequired(sourceRoot, sourceRelative, destinationRelative, emitted) {
  const source = path.join(sourceRoot, sourceRelative);
  const stat = await fs.stat(source).catch(() => null);
  if (!stat?.isFile() || stat.size === 0) {
    throw new Error(`Required upstream file missing or empty: ${sourceRelative}`);
  }
  const destination = path.join(OUTPUT, destinationRelative);
  await fs.mkdir(path.dirname(destination), { recursive: true });
  const bytes = await fs.readFile(source);
  await fs.writeFile(destination, bytes);
  emitted.push({
    path: `vendor/ocr/${destinationRelative.replaceAll(path.sep, "/")}`,
    bytes: bytes.length,
    sha256: digest("sha256", bytes),
  });
}

async function writeSourceNotice(pkg, emitted) {
  const language = pkg.name.endsWith("/ara") ? "Arabic" : "English";
  const filename = pkg.name.endsWith("/ara") ? "ara-SOURCE-NOTICE.txt" : "eng-SOURCE-NOTICE.txt";
  const content = [
    `Package: ${pkg.name}@${pkg.version}`,
    `Language data: ${language} Tesseract traineddata`,
    "Upstream repository: https://github.com/naptha/tessdata",
    `Declared package license: ${pkg.license}`,
    "Package archive integrity is recorded in static/runtime-manifest.json.",
    "This notice records package metadata; it is not a substitute for the accompanying MIT permission text."
  ].join("\\n") + "\\n";
  const destination = path.join(OUTPUT, "licenses", filename);
  await fs.mkdir(path.dirname(destination), { recursive: true });
  const bytes = Buffer.from(content, "utf8");
  await fs.writeFile(destination, bytes);
  emitted.push({
    path: `vendor/ocr/licenses/${filename}`,
    bytes: bytes.length,
    sha256: digest("sha256", bytes),
  });
}

async function main() {
  const tempDir = await fs.mkdtemp(path.join(os.tmpdir(), "got-pdf-ocr-assets-"));
  try {
    await fs.rm(OUTPUT, { recursive: true, force: true });
    await fs.mkdir(OUTPUT, { recursive: true });
    const emitted = [];

    for (const pkg of packages) {
      const extracted = await downloadVerified(pkg, tempDir);
      for (const [from, to] of pkg.files) {
        await copyRequired(extracted, from, to, emitted);
      }
      for (const [from, to] of pkg.notices) {
        await copyRequired(extracted, from, to, emitted);
      }
      if (pkg.name.startsWith("@tesseract.js-data/")) {
        await writeSourceNotice(pkg, emitted);
      }
    }

    const manifest = {
      schemaVersion: 1,
      runtime: "browser-ocr",
      packages: packages.map(({ name, version, integrity, license }) => ({
        name, version, source: "npm registry package", integrity, license
      })),
      assets: emitted.sort((a, b) => a.path.localeCompare(b.path))
    };
    await fs.mkdir(path.dirname(MANIFEST), { recursive: true });
    await fs.writeFile(MANIFEST, `${JSON.stringify(manifest, null, 2)}\n`);
    console.log(`Built ${emitted.length} verified OCR assets; manifest: ${path.relative(ROOT, MANIFEST)}`);
    for (const item of manifest.assets) {
      console.log(`${item.bytes}\t${item.sha256}\t${item.path}`);
    }
  } finally {
    await fs.rm(tempDir, { recursive: true, force: true });
  }
}

main().catch((error) => {
  console.error(error instanceof Error ? error.stack : error);
  process.exitCode = 1;
});
