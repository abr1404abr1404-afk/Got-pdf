const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");

const base = process.env.APP_URL || "http://127.0.0.1:4173";
const fixture = path.join(process.cwd(), "tests/e2e/fixtures/real-dubai-law-form.pdf");

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const context = await browser.newContext({
      viewport: { width: 1440, height: 900 },
      acceptDownloads: true,
      // Force the documented browser save-sheet path instead of the ChatGPT
      // host-only downloads bridge, which is unavailable in CI.
      userAgent: "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
    });
    const page = await context.newPage();
    page.setDefaultTimeout(60000);
    page.on("dialog", dialog => dialog.dismiss());
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));

    await page.addInitScript(() => {
      window.confirm = () => false; // Decline optional local history consent deterministically.
      window.claude = { use: async () => null };
    });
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
    await page.locator("#pdfFillImportBtn").click();
    await page.locator("#pdfFillImportFile").setInputFiles({
      name: "form-data.json",
      mimeType: "application/json",
      buffer: Buffer.from(JSON.stringify(data), "utf8")
    });
    const statusNode = page.locator("#pdfFillStatus");
    await page.waitForFunction(() => {
      const value = document.querySelector("#pdfFillStatus")?.textContent || "";
      return value.includes("تم إدخال بيانات") || value.includes("تعذّر استيراد البيانات");
    }, { timeout: 15000 });
    const status = await statusNode.textContent();
    if (!status.includes("2 حقل")) throw new Error("JSON autofill did not match both fields: " + status);

    await page.locator("#pdfFillApply").click();
    await page.locator("#pdfFillModal.on").waitFor({ state: "hidden" });
    await page.locator("#hybrid-tab-file").click();

    // Normal browser mode exposes the generated PDF through the save sheet.
    // The host-only downloads bridge is not present in the CI browser.
    const saveButton = page.locator("#save");
    await saveButton.waitFor({ state: "visible" });
    if (await saveButton.isDisabled()) throw new Error("Save is disabled after applying PDF form values.");
    await saveButton.click();
    try {
      await page.waitForFunction(() => {
        const modal = document.querySelector("#rdm");
        const message = document.querySelector("#toast")?.textContent || "";
        return modal?.classList.contains("on") || /تعذّر|خطأ|فشل/.test(message);
      }, null, { timeout: 20000 });
    } catch (error) {
      const diagnostic = await page.evaluate(() => ({
        saveDisabled: !!document.querySelector("#save")?.disabled,
        readyModalClass: document.querySelector("#rdm")?.className || "",
        toast: document.querySelector("#toast")?.textContent || "",
        toastDisplay: getComputedStyle(document.querySelector("#toast")).display
      }));
      throw new Error("Form-filled PDF save did not finish: " + JSON.stringify(diagnostic));
    }
    const saveState = await page.evaluate(() => ({
      modalVisible: !!document.querySelector("#rdm")?.classList.contains("on"),
      toast: document.querySelector("#toast")?.textContent || ""
    }));
    if (!saveState.modalVisible) throw new Error("PDF save preparation failed: " + saveState.toast);
    const savedName = await page.locator("#rdd").getAttribute("download");
    const savedArray = await page.evaluate(async () => {
      const link = document.querySelector("#rdd");
      if (!link?.href?.startsWith("blob:")) throw new Error("The save sheet did not expose a PDF Blob URL.");
      const response = await fetch(link.href);
      if (!response.ok) throw new Error("Could not read the prepared PDF Blob.");
      return Array.from(new Uint8Array(await response.arrayBuffer()));
    });
    const bytes = Buffer.from(savedArray);
    if (bytes.subarray(0, 5).toString("ascii") !== "%PDF-") throw new Error("Saved output is not a PDF.");

    const verified = await page.evaluate(async base64 => {
      const raw = atob(base64);
      const data = Uint8Array.from(raw, char => char.charCodeAt(0));
      const pdf = await pdfjsLib.getDocument({ data: data.slice() }).promise;
      const page = await pdf.getPage(1);
      const content = await page.getTextContent();
      const text = content.items.map(item => item.str || "").join(" ");
      let remainingFields = null, remainingFieldNames = [];
      try {
        const editable = await PDFLib.PDFDocument.load(data.slice());
        const fields = editable.getForm().getFields();
        remainingFields = fields.length;
        remainingFieldNames = fields.map(field => field.getName());
      } catch (error) { remainingFieldNames = ["inspection-error: " + error.message]; }
      return { pageCount: pdf.numPages, text, remainingFields, remainingFieldNames };
    }, bytes.toString("base64"));

    if (!verified.text.includes("AUTO-FILL-VERIFIED")) {
      throw new Error("The saved PDF does not contain the imported text field value.");
    }
    if (verified.remainingFields !== 0) {
      throw new Error("Form fields were not flattened into the saved PDF: " + JSON.stringify(verified));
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
      download_name: savedName,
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
