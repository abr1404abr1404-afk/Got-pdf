const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");

const base = process.env.APP_URL || "http://127.0.0.1:4173";
const fixture = path.join(process.cwd(), "tests/e2e/fixtures/real-dubai-law-form.pdf");

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
    const page = await context.newPage();
    page.setDefaultTimeout(60000);
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));

    await page.goto(base, { waitUntil: "domcontentloaded" });
    await page.locator("#hybrid-tab-smart").click();
    await page.locator("#file").setInputFiles(fixture);
    await page.locator(".wrap").first().waitFor({ state: "visible", timeout: 90000 });

    await page.locator("#pdfAutoFill").click();
    await page.locator("#pdfFillModal.on").waitFor({ state: "visible" });
    const rows = page.locator("#pdfFillFields .pdf-fill-row");
    if (await rows.count() !== 2) throw new Error("Expected two AcroForm fields; found " + await rows.count());
    const fieldMeta = await rows.evaluateAll(elements => elements.map(row => {
      const input = row.querySelector("input,select");
      return {
        label: row.querySelector("label")?.textContent?.trim() || "",
        name: input?.name || "",
        type: input?.type || input?.tagName?.toLowerCase() || "",
        kind: row.dataset.fieldKind || "",
        disabled: !!input?.disabled
      };
    }));
    if (fieldMeta.some(field => !field.name || field.disabled || field.kind === "unsupported")) {
      throw new Error("Detected form fields without stable names or supported controls: " + JSON.stringify(fieldMeta));
    }
    const checkbox = fieldMeta.find(field => field.label === "agree_terms");
    if (!checkbox || checkbox.kind !== "check" || checkbox.type !== "checkbox") {
      throw new Error("The AcroForm checkbox was not recognized as a checkbox: " + JSON.stringify(fieldMeta));
    }
    const data = Object.fromEntries(fieldMeta.map(field => [
      field.name,
      field.type === "checkbox" ? true : "AUTO-FILL-VERIFIED"
    ]));
    await page.locator("#pdfFillImportFile").setInputFiles({
      name: "form-data.json",
      mimeType: "application/json",
      buffer: Buffer.from(JSON.stringify(data), "utf8")
    });
    const status = await page.locator("#pdfFillStatus").textContent();
    if (!status.includes("2 حقل")) throw new Error("JSON autofill did not match both fields: " + status);

    await page.locator("#pdfFillApply").click();
    await page.locator("#pdfFillModal.on").waitFor({ state: "hidden" });
    await page.locator("#hybrid-tab-file").click();

    const downloadPromise = page.waitForEvent("download");
    await page.locator("#save").click();
    const download = await downloadPromise;
    const savedPath = await download.path();
    if (!savedPath) throw new Error("The saved PDF download has no local file.");
    const bytes = fs.readFileSync(savedPath);
    if (bytes.subarray(0, 5).toString("ascii") !== "%PDF-") throw new Error("Saved output is not a PDF.");

    const verified = await page.evaluate(async base64 => {
      const raw = atob(base64);
      const data = Uint8Array.from(raw, char => char.charCodeAt(0));
      const pdf = await pdfjsLib.getDocument({ data }).promise;
      const page = await pdf.getPage(1);
      const content = await page.getTextContent();
      const text = content.items.map(item => item.str || "").join(" ");
      let remainingFields = null;
      try {
        const editable = await PDFLib.PDFDocument.load(data);
        remainingFields = editable.getForm().getFields().length;
      } catch (_) {}
      return { pageCount: pdf.numPages, text, remainingFields };
    }, bytes.toString("base64"));

    if (!verified.text.includes("AUTO-FILL-VERIFIED")) {
      throw new Error("The saved PDF does not contain the imported text field value.");
    }
    if (verified.remainingFields !== 0) {
      throw new Error("Form fields were not flattened into the saved PDF.");
    }
    if (errors.length) throw new Error("Browser errors: " + errors.join(" | "));

    const report = {
      status: "passed",
      fixture: "Authentic public Dubai legal PDF with two disposable AcroForm fields",
      detected_fields: fieldMeta,
      json_fields_matched: 2,
      text_field_persisted: true,
      checkbox_imported: true,
      fields_flattened: verified.remainingFields === 0,
      saved_pdf_valid: true,
      page_count: verified.pageCount,
      download_name: download.suggestedFilename(),
      browser_errors: errors
    };
    fs.writeFileSync("form-fill-e2e-results.json", JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report, null, 2));
  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
