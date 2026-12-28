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
    let writeRequests = 0;
    await page.route("**/api/pdf/tables/write-cell", async route => {
      const body = (route.request().postDataBuffer() || Buffer.alloc(0)).toString("utf8");
      for (const field of ["page_number", "table_index", "row_index", "column_index", "replacement_text", "font_id", "confirm_layout"])
        if (!body.includes(field)) throw new Error("Cell-write request is missing " + field);
      if (!body.includes("الاسم المعدّل"))
        throw new Error("Cell-write request did not include the edited value");
      writeRequests++;
      await route.fulfill({
        status: 200,
        contentType: "application/pdf",
        headers: {
          "X-Source-Modified": "false",
          "X-Manual-Review-Required": "true",
          "Access-Control-Expose-Headers": "X-Source-Modified, X-Manual-Review-Required"
        },
        body: Buffer.from("%PDF-1.7 synthetic-copy")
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
    // Explicitly focus the textarea before editing so the UI's selection state
    // is exercised just as a user selecting a cell would be.
    await firstCell.click();
    await firstCell.fill("الاسم المعدّل");
    const selectedStatus = dialog.locator("p").filter({ hasText: "الخلية المحددة" });
    if (await selectedStatus.count() !== 1)
      throw new Error("Focusing the table cell did not update the selected-cell status. Dialog text: " + await dialog.innerText());
    const pdfDownloadPromise = page.waitForEvent("download").then(download => ({ download })).catch(error => ({ error }));
    await page.getByRole("button", { name: "كتابة الخلية المحددة في PDF" }).click();
    if (writeRequests !== 1) {
      const statusText = await dialog.locator('[role="status"]').innerText().catch(() => "no status");
      const workspaceText = await dialog.locator("p").filter({ hasText: "الخلية المحددة" }).first().innerText().catch(() => "no selected-cell status");
      const toastText = await page.locator("#toast").innerText().catch(() => "no toast");
      const dialogText = await dialog.innerText().catch(() => "no dialog text");
      throw new Error("Expected one cell-write request; got " + writeRequests + ". Outer status: " + statusText + ". Workspace status: " + workspaceText + ". Toast: " + toastText + ". Dialog: " + dialogText);
    }
    const downloadResult = await pdfDownloadPromise;
    if (downloadResult.error) {
      const statusText = await dialog.locator('[role="status"]').innerText().catch(() => "no status");
      throw new Error("Cell-write request reached the mock, but no PDF download event occurred. UI status: " + statusText + ". Browser event: " + downloadResult.error.message);
    }
    const pdfDownload = downloadResult.download;
    if (pdfDownload.suggestedFilename() !== "edited-table-copy.pdf")
      throw new Error("Unexpected PDF filename: " + pdfDownload.suggestedFilename());
    if (writeRequests !== 1) throw new Error("The confirmed cell-write API was not called exactly once");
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
    if (!failureText.includes("مراجعة يدوية") || !failureText.includes("CSV"))
      throw new Error("The workspace must disclose manual review and CSV-only structural edits");
    // The dialog renders matching close controls in its header and footer; use the header control.
    await dialog.getByRole("button", { name: "إغلاق" }).first().click();
    if (await dialog.count()) throw new Error("Table workspace did not close");
    if (errors.length) throw new Error("Browser errors: " + errors.join(" | "));
    process.stdout.write("Table inspection/editor UI flow passed.\n");
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
