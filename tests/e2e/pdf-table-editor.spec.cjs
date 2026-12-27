const { chromium } = require("playwright");
const path = require("node:path");

const base = process.env.APP_URL || "http://127.0.0.1:4173";
(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const context = await browser.newContext({ viewport: { width: 1280, height: 900 }, acceptDownloads: true });
    const page = await context.newPage();
    page.setDefaultTimeout(60000);
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.route("**/api/pdf/tables/inspect", async route => {
      const request = route.request();
      const body = request.postDataBuffer()?.toString("latin1") || "";
      if (!body.includes("page_number") || !body.includes("strategy"))
        throw new Error("Table inspection request is missing expected multipart fields");
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          page_number: 0, source_modified: false, pdf_written: false,
          editable: false, review_required: true,
          tables: [{
            table_index: 0, bbox: [40, 40, 300, 140], row_count: 2, column_count: 2,
            strategy: "lines", editable: false, review_required: true,
            rows: [
              [{ text: "الاسم", bbox: [40, 40, 170, 90] }, { text: "القيمة", bbox: [170, 40, 300, 90] }],
              [{ text: "عنصر", bbox: [40, 90, 170, 140] }, { text: "١٠", bbox: [170, 90, 300, 140] }]
            ]
          }]
        })
      });
    });
    page.on("dialog", dialog => dialog.accept());
    await page.goto(base, { waitUntil: "domcontentloaded" });
    await page.locator("#file").setInputFiles(path.join(process.cwd(), "tests/e2e/fixtures/real-dubai-law.pdf"));
    await page.locator(".wrap").first().waitFor({ state: "visible", timeout: 90000 });
    // The adaptive toolbar moves controls not assigned to a primary tab into "أدوات ذكية".
    await page.getByRole("tab", { name: "أدوات ذكية" }).click();
    await page.locator("#pdfTableInspect").click();
    const dialog = page.getByRole("dialog", { name: "فحص وتحرير بيانات الجدول" });
    await dialog.waitFor({ state: "visible" });
    const firstCell = dialog.getByLabel("الصف 1 العمود 1");
    await firstCell.fill("الاسم المعدّل");
    await page.getByRole("button", { name: "إضافة صف" }).click();
    await page.getByRole("button", { name: "إضافة عمود" }).click();
    if (await dialog.getByLabel("الصف 3 العمود 3").count() !== 1)
      throw new Error("Adding a row and column did not create the expected cell");
    await dialog.getByRole("button", { name: "حذف آخر عمود" }).click();
    await dialog.getByRole("button", { name: "حذف آخر صف" }).click();
    if (await dialog.getByLabel("الصف 1 العمود 1").inputValue() !== "الاسم المعدّل")
      throw new Error("Cell edit was lost after grid structure changes");
    const downloadPromise = page.waitForEvent("download");
    await dialog.getByRole("button", { name: "تنزيل CSV" }).click();
    const download = await downloadPromise;
    if (download.suggestedFilename() !== "alfalqi-table-draft.csv")
      throw new Error("Unexpected CSV filename: " + download.suggestedFilename());
    const failureText = await dialog.innerText();
    if (!failureText.includes("لا تغيّر ملف PDF ولا تُحفظ داخله"))
      throw new Error("The workspace must disclose that edits are a local CSV draft, not a PDF write");
    // The dialog renders matching close controls in its header and footer; use the header control.
    await dialog.getByRole("button", { name: "إغلاق" }).first().click();
    if (await dialog.count()) throw new Error("Table workspace did not close");
    if (errors.length) throw new Error("Browser errors: " + errors.join(" | "));
    process.stdout.write("Table inspection/editor UI flow passed.\n");
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
