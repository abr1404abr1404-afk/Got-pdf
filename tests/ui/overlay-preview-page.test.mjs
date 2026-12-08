import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { chromium } from "playwright";

const root = process.cwd();
let server;
let baseUrl;
let browser;

before(async () => {
  server = http.createServer((request, response) => {
    const pathname = new URL(request.url, "http://127.0.0.1").pathname;
    const target = path.resolve(root, "." + decodeURIComponent(pathname));
    if (!target.startsWith(root + path.sep)) {
      response.writeHead(403).end();
      return;
    }
    try {
      const body = fs.readFileSync(target);
      const ext = path.extname(target);
      const type = ext === ".html" ? "text/html; charset=utf-8" :
        ext === ".js" ? "text/javascript; charset=utf-8" : "application/octet-stream";
      response.writeHead(200, { "content-type": type });
      response.end(body);
    } catch {
      response.writeHead(404).end("Not found");
    }
  });
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  baseUrl = "http://127.0.0.1:" + server.address().port;
  browser = await chromium.launch({ headless: true });
});

after(async () => {
  await browser?.close();
  await new Promise(resolve => server?.close(resolve));
});

async function openPreviewPage({ invalidPlan = false } = {}) {
  const page = await browser.newPage();
  const requests = { inspect: 0, preview: 0 };
  await page.route("https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.min.js", route =>
    route.fulfill({
      status: 200,
      contentType: "application/javascript",
      body: `window.pdfjsLib = {
        GlobalWorkerOptions: {},
        getDocument: () => ({ promise: Promise.resolve({
          numPages: 1,
          getPage: async () => ({
            view: [0, 0, 612, 792],
            getViewport: ({ scale }) => ({
              width: 612 * scale, height: 792 * scale, scale,
              convertToViewportPoint: (x, y) => [x * scale, (792 - y) * scale]
            }),
            render: () => ({ promise: Promise.resolve() })
          })
        }) })
      };`
    })
  );
  await page.route("https://got-pdf.onrender.com/**", async route => {
    const pathname = new URL(route.request().url()).pathname;
    const headers = { "access-control-allow-origin": "*" };
    if (pathname === "/api/pdf/document/inspect") {
      requests.inspect += 1;
      await route.fulfill({
        status: 200, contentType: "application/json", headers,
        body: JSON.stringify({
          document_id: "11111111-1111-4111-8111-111111111111",
          revision: 0,
          pages: [{
            page_id: "22222222-2222-4222-8222-222222222222",
            index: 0, width: 612, height: 792, rotation: 0,
            crop_box: { x0: 0, y0: 0, x1: 612, y1: 792 }
          }],
          objects: []
        })
      });
      return;
    }
    if (pathname === "/api/pdf/document/overlay-preview") {
      requests.preview += 1;
      await route.fulfill({
        status: 200, contentType: "application/json", headers,
        body: JSON.stringify({
          document_id: "11111111-1111-4111-8111-111111111111",
          revision: 1, coordinate_space: "unrotated-cropbox-top-left-points",
          page_id: "22222222-2222-4222-8222-222222222222",
          page_rotation: 0, page_width: 612, page_height: 792,
          writes_pdf_bytes: false,
          imported_objects_included: invalidPlan,
          commands: [{
            object_id: "33333333-3333-4333-8333-333333333333",
            page_id: "22222222-2222-4222-8222-222222222222",
            kind: "text",
            bounds: { x0: 100, y0: 200, x1: 400, y1: 290 },
            rotation_degrees: 0,
            text: "مرحبا بالعالم",
            text_direction: [-1, 0],
            style: { fill: "#111827", font_size: 18, text_align: "end", line_height: 1.25 }
          }]
        })
      });
      return;
    }
    await route.fulfill({ status: 404, headers, body: "Not found" });
  });
  await page.goto(baseUrl + "/pdf-overlay-editor.html");
  await page.locator("#pdf-file").setInputFiles({
    name: "sample.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("%PDF-1.4\\n% mock fixture")
  });
  await page.waitForFunction(() =>
    document.querySelector("#status").textContent.includes("فعّل الموافقة")
  );
  return { page, requests };
}

test("preview requires consent and then renders only the returned user overlay", async () => {
  const { page, requests } = await openPreviewPage();
  try {
    await page.locator("#preview-button").click();
    await page.waitForFunction(() =>
      document.querySelector("#status").textContent.includes("الموافقة الصريحة")
    );
    assert.deepEqual(requests, { inspect: 0, preview: 0 });

    await page.locator("#upload-consent").check();
    await page.locator("#preview-button").click();
    await page.waitForFunction(() =>
      document.querySelector("#status").textContent.includes("اكتملت المعاينة")
    );
    assert.deepEqual(requests, { inspect: 1, preview: 1 });
    assert.equal(await page.locator("#preview").evaluate(canvas => canvas.width > 0), true);

    const secondPreview = page.waitForResponse(response =>
      response.url().endsWith("/api/pdf/document/overlay-preview")
    );
    await page.locator("#preview-button").click();
    await secondPreview;
    await page.waitForFunction(() =>
      document.querySelector("#status").textContent.includes("اكتملت المعاينة")
    );
    assert.deepEqual(requests, { inspect: 1, preview: 2 });
  } finally {
    await page.close();
  }
});

test("preview refuses a response that includes imported source objects", async () => {
  const { page, requests } = await openPreviewPage({ invalidPlan: true });
  try {
    await page.locator("#upload-consent").check();
    await page.locator("#preview-button").click();
    await page.waitForFunction(() =>
      document.querySelector("#status").textContent.includes("لا تطابق عقد القراءة فقط")
    );
    assert.deepEqual(requests, { inspect: 1, preview: 1 });
  } finally {
    await page.close();
  }
});
