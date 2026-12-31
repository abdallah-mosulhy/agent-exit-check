const { chromium, webkit, firefox } = require("playwright");
const { resolve } = require("node:path");
const { pathToFileURL } = require("node:url");
const assert = require("node:assert/strict");
async function test(engine) {
  const browser = await engine.launch(
    engine === chromium && process.env.CHROME_CHANNEL
      ? { channel: process.env.CHROME_CHANNEL }
      : {},
  );
  try {
    const page = await browser.newPage({
      viewport: { width: 1300, height: 1060 },
    });
    page.setDefaultTimeout(3500);
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => {
      if (/^https?:/.test(r.url())) errors.push(r.url());
    });
    const text = (id) => page.locator("#" + id).textContent();
    await page.goto(pathToFileURL(resolve("index.html")).href);
    if (engine === chromium && process.env.SAVE_PREVIEW)
      await page.screenshot({ path: "preview.png", fullPage: true });
    assert.deepEqual(errors, []);
    assert.equal(await text("count"), "16");
    assert.equal(await text("basic"), "Advance");
    assert.equal(await text("route"), "Review");
    await page.click("#report");
    const data = JSON.parse(await text("fixtures"));
    for (let idx = 0; idx < data.length; idx++) {
      const item = data[idx];
      await page.locator("#list button").nth(idx).click();
      assert.equal(await text("title"), item.title);
      assert.equal(JSON.parse(await text("sample")).route, item.expected);
      for (const d of item.decisions) {
        await page.selectOption("#test", String(d.verify_exit));
        assert.deepEqual(JSON.parse(await text("sample")), d);
        assert.equal(
          await text("route"),
          { pass: "Advance", block: "Block", review: "Review" }[d.route],
        );
      }
      await page.click("#reset");
      assert.equal(await text("mode"), "Original case");
    }
    await page.click("#next");
    assert.equal(await text("title"), data[0].title);
    await page.click("#capture");
    for (const provider of ["Codex", "Claude"]) {
      await page.getByRole("button", { name: provider, exact: true }).click();
      assert.equal(
        await text("count"),
        String(
          data.filter((x) => x.provider === provider.toLowerCase()).length,
        ),
      );
      assert.ok((await text("provider")).startsWith(provider));
    }
    await page.getByRole("button", { name: "All", exact: true }).click();
    for (const width of [1024, 780, 720, 390, 320]) {
      await page.setViewportSize({ width, height: 740 });
      for (const i of [1, 2, 7, 9, 15]) {
        if (width <= 760) await page.selectOption("#picker", String(i));
        else await page.locator("#list button").nth(i).click();
        assert.equal(await text("sample"), data[i].capture);
        assert.equal(
          await page.evaluate(
            () =>
              document.documentElement.scrollWidth -
              document.documentElement.clientWidth,
          ),
          0,
        );
      }
    }
    assert.deepEqual(errors, []);
    console.log(
      engine.name(),
      browser.version(),
      "48 decisions, reset, filters, mobile selector, 5 resizes, no page errors or network",
    );
  } finally {
    await browser.close();
  }
}
(async () => {
  for (const e of [chromium, firefox, webkit]) await test(e);
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
