import { expect, type Page } from "@playwright/test";

export async function expectFlash(
  page: Page,
  message: string | RegExp,
  timeout = 10_000,
): Promise<void> {
  const alert = page.locator(".alert").filter({ hasText: message });
  try {
    await expect(alert.first()).toBeVisible({ timeout });
  } catch (err) {
    if (page.isClosed()) {
      console.error(`Failed to find flash message matching ${message}. Page is already closed.`);
      throw err;
    }

    try {
      const allAlerts = await page.locator(".alert").allTextContents();
      console.error(`Failed to find flash message matching ${message}. Found alerts:`, allAlerts);
    } catch {
      console.error(`Failed to find flash message matching ${message}. Could not read alerts.`);
    }
    throw err;
  }
}

export async function goToTools(page: Page): Promise<void> {
  await page.getByRole("link", { name: "Tools", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Tools" })).toBeVisible();
}

export async function acceptNextConfirm(page: Page): Promise<void> {
  page.once("dialog", (dialog) => dialog.accept());
}

export async function openCreateCityForm(page: Page): Promise<void> {
  await page.getByRole("link", { name: "Create", exact: true }).click();
  await expect(page).toHaveURL(/\/admin\/admin_cities\/new/);
}

export async function readCitiesCount(page: Page): Promise<string> {
  const value = await page
    .locator('p:has-text("Cities in database:") strong')
    .first()
    .textContent();
  return value?.trim() ?? "0";
}

async function readWeatherFetchStat(page: Page, label: string): Promise<string> {
  const text = await page
    .locator('.card:has(.card-header:text("Weather fetch")) p.text-muted')
    .first()
    .textContent();
  const match = text?.match(new RegExp(`${label}:\\s*(\\d+)`));
  return match?.[1] ?? "0";
}

export async function readOmWeatherRecordsCount(page: Page): Promise<string> {
  return readWeatherFetchStat(page, "Open-Meteo records");
}

export async function clearOmWeatherRecords(page: Page): Promise<void> {
  await page.goto("/admin/tools/");
  if ((await readOmWeatherRecordsCount(page)) === "0") {
    return;
  }

  acceptNextConfirm(page);
  await page.getByRole("button", { name: "Clear Open-Meteo" }).click();
  await expectFlash(
    page,
    /Deleted \d+ Open-Meteo weather record\(s\)\.|No Open-Meteo weather records to delete\./,
  );
}

export async function clearOwmWeatherRecords(page: Page): Promise<void> {
  await page.goto("/admin/tools/");
  if ((await readOwmWeatherRecordsCount(page)) === "0") {
    return;
  }

  acceptNextConfirm(page);
  await page.getByRole("button", { name: "Clear OpenWeatherMap" }).click();
  await expectFlash(
    page,
    /Deleted \d+ OpenWeatherMap weather record\(s\)\.|No OpenWeatherMap weather records to delete\./,
  );
}

export function cityIdFromUrl(url: string): string {
  const match = url.match(/[?&]id=(\d+)/);
  return match?.[1] ?? "";
}

export async function seedOmWeatherDemoHistory(
  page: Page,
  count = 510,
): Promise<void> {
  await page.goto("/admin/tools/");
  await Promise.all([
    page.waitForNavigation({ waitUntil: "domcontentloaded", timeout: 20_000 }),
    page.evaluate((recordCount) => {
      const form = document.createElement("form");
      form.method = "POST";
      form.action = "/admin/tools/seed-om-demo-history/";
      const input = document.createElement("input");
      input.type = "hidden";
      input.name = "count";
      input.value = String(recordCount);
      form.appendChild(input);
      document.body.appendChild(form);
      form.submit();
    }, count),
  ]);
  await expect(page).toHaveURL(/\/admin\/tools\/$/);
  await expectFlash(page, new RegExp(`Added ${count} Open-Meteo demo records for Berlin`));
}

export async function seedOwmWeatherDemoHistory(
  page: Page,
  count = 510,
): Promise<void> {
  await page.goto("/admin/tools/");
  await Promise.all([
    page.waitForNavigation({ waitUntil: "domcontentloaded", timeout: 20_000 }),
    page.evaluate((recordCount) => {
      const form = document.createElement("form");
      form.method = "POST";
      form.action = "/admin/tools/seed-owm-demo-history/";
      const input = document.createElement("input");
      input.type = "hidden";
      input.name = "count";
      input.value = String(recordCount);
      form.appendChild(input);
      document.body.appendChild(form);
      form.submit();
    }, count),
  ]);
  await expect(page).toHaveURL(/\/admin\/tools\/$/);
  await expectFlash(page, new RegExp(`Added ${count} OpenWeatherMap demo records for Berlin`));
}

export async function readOwmWeatherRecordsCount(page: Page): Promise<string> {
  return readWeatherFetchStat(page, "OpenWeatherMap records");
}

export async function readWeatherRecordsCount(page: Page): Promise<string> {
  return readOmWeatherRecordsCount(page);
}

export async function ensureTestCitiesSeeded(page: Page): Promise<void> {
  await page.goto("/admin/tools/");
  if ((await readCitiesCount(page)) === "0") {
    await page.getByRole("button", { name: "Seed test cities" }).click();
    await expectFlash(page, "Added 10 test cities.");
  }
}

export async function clearAllCities(page: Page): Promise<void> {
  await page.goto("/admin/tools/");

  if ((await readOmWeatherRecordsCount(page)) !== "0") {
    acceptNextConfirm(page);
    await page.getByRole("button", { name: "Clear Open-Meteo" }).click();
    await expectFlash(
      page,
      /Deleted \d+ Open-Meteo weather record\(s\)\.|No Open-Meteo weather records to delete\./,
    );
    await page.goto("/admin/tools/");
  }

  if ((await readOwmWeatherRecordsCount(page)) !== "0") {
    acceptNextConfirm(page);
    await page.getByRole("button", { name: "Clear OpenWeatherMap" }).click();
    await expectFlash(
      page,
      /Deleted \d+ OpenWeatherMap weather record\(s\)\.|No OpenWeatherMap weather records to delete\./,
    );
    await page.goto("/admin/tools/");
  }

  if ((await readCitiesCount(page)) === "0") {
    return;
  }

  acceptNextConfirm(page);
  await page.getByRole("button", { name: "Clear cities" }).click();
  await expect(page).toHaveURL(/\/admin\/tools/);
  await expectFlash(
    page,
    /Deleted \d+ city\/cities\.|No cities to delete\./,
    15_000,
  );
}

export async function openCityDetails(page: Page, cityName: string): Promise<void> {
  await page.goto("/admin/admin_cities/");
  await page.locator('input[name="search"]').fill(cityName);
  await page.getByRole("button", { name: "Search" }).click();
  const row = page.getByRole("row", { name: new RegExp(cityName) });
  await expect(row).toBeVisible();
  await row.locator('a[href*="/admin/admin_cities/details/"]').click();
  await expect(page).toHaveURL(/\/admin\/admin_cities\/details/);
}
