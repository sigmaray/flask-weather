import { test, expect } from "@playwright/test";

import { login } from "./support/auth";
import {
  acceptNextConfirm,
  ensureTestCitiesSeeded,
  expectFlash,
  openCityDetails,
  openCreateCityForm,
  readOmWeatherRecordsCount,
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

    await expect(page).toHaveURL(/\/admin\/admin_cities/);
    const row = page.getByRole("row", { name: new RegExp(cityName) });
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
    await expect(page.locator("#om-temperatureChart")).toBeVisible();
  });
});
