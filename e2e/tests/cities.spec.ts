import { test, expect } from "@playwright/test";

import { login } from "./support/auth";
import {
  acceptNextConfirm,
  clearOmWeatherRecords,
  ensureTestCitiesSeeded,
  expectFlash,
  openCityDetails,
  openCreateCityForm,
  readOmWeatherRecordsCount,
  seedOmWeatherDemoHistory,
} from "./support/helpers";

test.describe.configure({ mode: "serial" });

test.describe("Cities", () => {
  test.beforeAll(async ({ browser }) => {
    const page = await browser.newPage();
    await login(page);
    await ensureTestCitiesSeeded(page);
    await page.close();
  });

  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test("creates a city by name and country", async ({ page }) => {
    const cityName = `E2E City ${Date.now()}`;

    await openCreateCityForm(page);
    await page.getByLabel("Name").fill(cityName);
    await page.getByLabel("Country").fill("Germany");
    await page.getByRole("button", { name: "Save", exact: true }).click();

    // Flask-Admin may redirect to a detail page after creating a model. Load
    // the unfiltered list and check the newest row (cities are sorted by id
    // descending) instead of relying on its version-specific search URL.
    await page.goto("/admin/admin_cities/");
    const row = page.getByRole("row").filter({ hasText: cityName });
    await expect(row).toBeVisible();
    await expect(row).toContainText("Germany");
  });

  test("shows validation error when location is missing", async ({ page }) => {
    await openCreateCityForm(page);
    await page.getByRole("button", { name: "Save", exact: true }).click();

    await expect(page).toHaveURL(/\/admin\/admin_cities\/new/);
    await expectFlash(
      page,
      "Specify either name and country, or latitude and longitude.",
    );
  });

  test("opens city details with weather history and charts", async ({ page }) => {
    await openCityDetails(page, "Berlin");

    await expect(page.getByRole("tab", { name: "OpenWeatherMap", exact: true })).toBeVisible();
    await expect(page.getByRole("tab", { name: "Open-Meteo", exact: true })).toBeVisible();

    await page.getByRole("tab", { name: "Open-Meteo", exact: true }).click();

    if (!(await page.locator("#omPanel").getByRole("heading", { name: "History" }).isVisible())) {
      await page.getByRole("button", { name: "Fetch now" }).click();
      await expectFlash(page, "Weather data fetched.", 30_000);
      await page.getByRole("tab", { name: "Open-Meteo", exact: true }).click();
    }

    await expect(page.getByRole("button", { name: "Fetch now" })).toBeVisible();
    await expect(page.locator("#omPanel").getByRole("heading", { name: "History" })).toBeVisible();

    await page.getByRole("tab", { name: "Charts", exact: true }).click();
    await expect(page).toHaveURL(/view=charts/);
    await expect(page.locator("#om-temperatureChart")).toBeVisible();
    await expect(page.locator("#om-pressureChart")).toBeVisible();
    await expect(page.getByRole("link", { name: "Back to cities" })).toBeVisible();
  });

  test("searches cities by name", async ({ page }) => {
    await page.locator('input[name="search"]').fill("Berlin");
    await page.getByRole("button", { name: "Search" }).click();

    await expect(page.getByRole("cell", { name: "Berlin", exact: true })).toBeVisible();
    await expect(page.getByRole("cell", { name: "Paris", exact: true })).not.toBeVisible();
  });

  test("edits city check interval", async ({ page }) => {
    const cityName = `E2E Edit ${Date.now()}`;

    await openCreateCityForm(page);
    await page.getByLabel("Name").fill(cityName);
    await page.getByLabel("Country").fill("France");
    await page.getByRole("button", { name: "Save", exact: true }).click();

    const row = page.getByRole("row", { name: new RegExp(cityName) });
    await row.getByTitle("Edit Record").click();

    await page.getByLabel("Check interval (minutes)").fill("45");
    await page.getByRole("button", { name: "Save", exact: true }).click();

    await expect(row.getByRole("cell", { name: "45", exact: true })).toBeVisible();
  });

  test("fetch now on city detail stores a weather record", async ({ page }) => {
    // VCR replays a fixed observation time, so clear prior records to test a fresh fetch.
    await page.goto("/admin/tools/");
    if ((await readOmWeatherRecordsCount(page)) !== "0") {
      acceptNextConfirm(page);
      await page.getByRole("button", { name: "Clear Open-Meteo" }).click();
      await expectFlash(
        page,
        /Deleted \d+ Open-Meteo weather record\(s\)\.|No Open-Meteo weather records to delete\./,
      );
    }

    await openCityDetails(page, "Berlin");
    await page.getByRole("tab", { name: "Open-Meteo", exact: true }).click();

    const historyRows = page.locator("#omPanel .weather-history-table tbody tr");
    const recordsBefore = await historyRows.count();

    await page.getByRole("button", { name: "Fetch now" }).click();
    await expectFlash(page, "Weather data fetched.", 30_000);

    await page.getByRole("tab", { name: "Open-Meteo", exact: true }).click();
    await expect(historyRows).toHaveCount(recordsBefore + 1);
  });

  test("paginates Open-Meteo weather history on city detail", async ({ page }) => {
    await clearOmWeatherRecords(page);
    await seedOmWeatherDemoHistory(page, 51);

    await openCityDetails(page, "Berlin");
    await page.getByRole("tab", { name: "Open-Meteo", exact: true }).click();

    const omPanel = page.locator("#omPanel");
    const historyRows = omPanel.locator(".weather-history-table tbody tr");
    const pagination = omPanel.getByRole("navigation", {
      name: "Weather history pagination",
    });

    await expect(historyRows).toHaveCount(3);
    await expect(pagination).toHaveCount(2);
    await expect(omPanel.getByText("3 records · 2026-01-03").first()).toBeVisible();
    await expect(page.locator("#om-temperatureChart")).toHaveCount(0);

    await pagination.getByRole("link", { name: "Show older day" }).first().click();

    await expect(page).toHaveURL(/tab=om/);
    await expect(page).toHaveURL(/view=table/);
    await expect(page).toHaveURL(/om_day=2026-01-02/);
    await expect(historyRows).toHaveCount(24);
    await expect(omPanel.getByText("24 records · 2026-01-02").first()).toBeVisible();
    await expect(historyRows.getByRole("cell", { name: "47.00", exact: true })).toBeVisible();

    await pagination.getByRole("link", { name: "Show newer day" }).first().click();

    await expect(page).toHaveURL(/om_day=2026-01-03/);
    await expect(historyRows).toHaveCount(3);
    await expect(omPanel.getByText("3 records · 2026-01-03").first()).toBeVisible();
  });

  test("loads Open-Meteo charts dynamically and scrolls through history", async ({ page }) => {
    await clearOmWeatherRecords(page);
    await seedOmWeatherDemoHistory(page, 51);

    await openCityDetails(page, "Berlin");
    await page.getByRole("tab", { name: "Open-Meteo", exact: true }).click();
    await page.locator("#omPanel").getByRole("tab", { name: "Charts", exact: true }).click();

    await expect(page).toHaveURL(/view=charts/);
    await expect(page.locator("#om-temperatureChart")).toBeVisible();
    await expect(page.locator("#omPanel").getByText("3 records · 2026-01-03").first()).toBeVisible();

    await page.getByRole("link", { name: "Show older day" }).first().click();
    await expect(page.locator("#omPanel").getByText("24 records · 2026-01-02").first()).toBeVisible();

    await page.getByRole("link", { name: "Show newer day" }).first().click();
    await expect(page.locator("#omPanel").getByText("3 records · 2026-01-03").first()).toBeVisible();
  });

  test("hides weather history pagination when records fit on one page", async ({ page }) => {
    await clearOmWeatherRecords(page);
    await seedOmWeatherDemoHistory(page, 1);

    await openCityDetails(page, "Berlin");
    await page.getByRole("tab", { name: "Open-Meteo", exact: true }).click();

    const omPanel = page.locator("#omPanel");
    await expect(omPanel.locator(".weather-history-table tbody tr")).toHaveCount(1);
    await expect(
      omPanel.getByRole("navigation", { name: "Weather history pagination" }),
    ).toHaveCount(0);
  });
});
