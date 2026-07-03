import { test, expect } from "@playwright/test";

import { login } from "./support/auth";
import {
  cityIdFromUrl,
  clearOmWeatherRecords,
  clearOwmWeatherRecords,
  ensureTestCitiesSeeded,
  openCityDetails,
  seedOmWeatherDemoHistory,
  seedOwmWeatherDemoHistory,
} from "./support/helpers";

test.describe.configure({ mode: "serial" });

test.describe("City detail weather history", () => {
  test.beforeAll(async ({ browser }) => {
    const page = await browser.newPage();
    await login(page);
    await ensureTestCitiesSeeded(page);
    await page.close();
  });

  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test("jumps to a specific day via pagination date link", async ({ page }) => {
    await clearOmWeatherRecords(page);
    await seedOmWeatherDemoHistory(page, 51);

    await openCityDetails(page, "Berlin");
    await page.getByRole("tab", { name: "Open-Meteo", exact: true }).click();

    const omPanel = page.locator("#omPanel");
    const pagination = omPanel.locator(".weather-day-pagination").first();
    await pagination.getByRole("link", { name: "Show 2026-01-01" }).click();

    await expect(page).toHaveURL(/om_day=2026-01-01/);
    await expect(omPanel.locator(".weather-history-table tbody tr")).toHaveCount(24);
    await expect(omPanel.getByText("24 records · 2026-01-01").first()).toBeVisible();
    await expect(
      pagination.locator(".weather-day-pagination-older"),
    ).toHaveAttribute("aria-disabled", "true");
  });

  test("snaps invalid om_day query param to nearest day with records", async ({
    page,
  }) => {
    await clearOmWeatherRecords(page);
    await seedOmWeatherDemoHistory(page, 51);

    await openCityDetails(page, "Berlin");
    const cityId = cityIdFromUrl(page.url());
    await page.goto(
      `/admin/admin_cities/details/?id=${cityId}&tab=om&view=table&om_day=2026-06-28`,
    );
    await page.getByRole("tab", { name: "Open-Meteo", exact: true }).click();

    const omPanel = page.locator("#omPanel");
    await expect(omPanel.locator(".weather-history-table tbody tr")).toHaveCount(3);
    await expect(omPanel.getByText("3 records · 2026-01-03").first()).toBeVisible();
    await expect(
      omPanel.locator(".weather-day-pagination .page-item.active").first(),
    ).toHaveText("2026-01-03");
  });

  test("preserves selected day when switching between table and charts views", async ({
    page,
  }) => {
    await clearOmWeatherRecords(page);
    await seedOmWeatherDemoHistory(page, 51);

    await openCityDetails(page, "Berlin");
    await page.getByRole("tab", { name: "Open-Meteo", exact: true }).click();

    const omPanel = page.locator("#omPanel");
    await omPanel
      .getByRole("navigation", { name: "Weather history pagination" })
      .getByRole("link", { name: "Show older day" })
      .first()
      .click();

    await expect(page).toHaveURL(/om_day=2026-01-02/);
    await page.locator("#omPanel").getByRole("tab", { name: "Charts", exact: true }).click();

    await expect(page).toHaveURL(/view=charts/);
    await expect(page).toHaveURL(/om_day=2026-01-02/);
    await expect(omPanel.getByText("24 records · 2026-01-02").first()).toBeVisible();
    await expect(page.locator("#om-temperatureChart")).toBeVisible();

    await page.locator("#omPanel").getByRole("tab", { name: "Table", exact: true }).click();
    await expect(page).toHaveURL(/view=table/);
    await expect(page).toHaveURL(/om_day=2026-01-02/);
    await expect(omPanel.locator(".weather-history-table tbody tr")).toHaveCount(24);
  });

  test("shows pagination ellipsis for long history", async ({ page }) => {
    await clearOmWeatherRecords(page);
    await seedOmWeatherDemoHistory(page, 510);

    await openCityDetails(page, "Berlin");
    await page.getByRole("tab", { name: "Open-Meteo", exact: true }).click();

    const omPanel = page.locator("#omPanel");
    const pagination = omPanel.locator(".weather-day-pagination").first();
    await expect(pagination.getByText("…")).toBeVisible();
    await expect(pagination.getByRole("link", { name: "Show 2026-01-01" })).toBeVisible();
    await expect(pagination.getByRole("link", { name: "Show 2026-01-20" })).toBeVisible();
    await expect(pagination.locator(".page-item.active").first()).toHaveText("2026-01-22");
  });

  test("navigates charts with panel arrow buttons", async ({ page }) => {
    await clearOmWeatherRecords(page);
    await seedOmWeatherDemoHistory(page, 51);

    await openCityDetails(page, "Berlin");
    await page.getByRole("tab", { name: "Open-Meteo", exact: true }).click();
    const chartLoad = page.waitForResponse(
      (response) => response.url().includes("chart-data") && response.ok(),
    );
    await page.locator("#omPanel").getByRole("tab", { name: "Charts", exact: true }).click();
    await chartLoad;

    const omPanel = page.locator("#omPanel");
    await expect(omPanel.getByText("3 records · 2026-01-03").first()).toBeVisible();

    const olderLoad = page.waitForResponse(
      (response) => response.url().includes("chart-data") && response.ok(),
    );
    await page.locator("#omPanel .chart-panel-older").first().click();
    await olderLoad;
    await expect(omPanel.getByText("24 records · 2026-01-02").first()).toBeVisible();

    const newerLoad = page.waitForResponse(
      (response) => response.url().includes("chart-data") && response.ok(),
    );
    await page.locator("#omPanel .chart-panel-newer").first().click();
    await newerLoad;
    await expect(omPanel.getByText("3 records · 2026-01-03").first()).toBeVisible();
  });

  test("keeps separate om_day and owm_day when switching source tabs", async ({
    page,
  }) => {
    await clearOmWeatherRecords(page);
    await clearOwmWeatherRecords(page);
    await seedOmWeatherDemoHistory(page, 51);
    await seedOwmWeatherDemoHistory(page, 51);

    await openCityDetails(page, "Berlin");
    await page.getByRole("tab", { name: "Open-Meteo", exact: true }).click();

    const omPanel = page.locator("#omPanel");
    await omPanel
      .getByRole("navigation", { name: "Weather history pagination" })
      .getByRole("link", { name: "Show older day" })
      .first()
      .click();
    await expect(page).toHaveURL(/om_day=2026-01-02/);

    await page.getByRole("tab", { name: "OpenWeatherMap", exact: true }).click();
    await expect(page).toHaveURL(/tab=owm/);
    await expect(page).toHaveURL(/om_day=2026-01-02/);
    await expect(page).toHaveURL(/owm_day=2026-01-03/);

    const owmPanel = page.locator("#owmPanel");
    await expect(owmPanel.getByText("3 records · 2026-01-03").first()).toBeVisible();

    await page.getByRole("tab", { name: "Open-Meteo", exact: true }).click();
    await expect(page).toHaveURL(/tab=om/);
    await expect(page).toHaveURL(/om_day=2026-01-02/);
    await expect(omPanel.getByText("24 records · 2026-01-02").first()).toBeVisible();
  });

  test("paginates OpenWeatherMap weather history on city detail", async ({ page }) => {
    await clearOwmWeatherRecords(page);
    await seedOwmWeatherDemoHistory(page, 51);

    await openCityDetails(page, "Berlin");
    await page.getByRole("tab", { name: "OpenWeatherMap", exact: true }).click();

    const owmPanel = page.locator("#owmPanel");
    const historyRows = owmPanel.locator(".weather-history-table tbody tr");
    const pagination = owmPanel.getByRole("navigation", {
      name: "Weather history pagination",
    });

    await expect(historyRows).toHaveCount(3);
    await expect(pagination).toHaveCount(2);
    await expect(owmPanel.getByText("3 records · 2026-01-03").first()).toBeVisible();

    await pagination.getByRole("link", { name: "Show older day" }).first().click();

    await expect(page).toHaveURL(/tab=owm/);
    await expect(page).toHaveURL(/owm_day=2026-01-02/);
    await expect(historyRows).toHaveCount(24);
    await expect(owmPanel.getByText("24 records · 2026-01-02").first()).toBeVisible();
  });
});

test.describe("City detail chart API", () => {
  test("chart-data API requires authentication", async ({ playwright }) => {
    const requestContext = await playwright.request.newContext({
      baseURL: process.env.BASE_URL ?? "http://localhost:5000",
    });
    const response = await requestContext.get(
      "/admin/admin_cities/chart-data/?id=1&source=om",
      { maxRedirects: 0 },
    );

    expect(response.status()).toBe(302);
    expect(response.headers().location).toMatch(/\/auth\/login/);
    await requestContext.dispose();
  });

  test("chart-data API returns day window payload", async ({ page }) => {
    await login(page);
    await ensureTestCitiesSeeded(page);
    await clearOmWeatherRecords(page);
    await seedOmWeatherDemoHistory(page, 51);

    await openCityDetails(page, "Berlin");
    const cityId = cityIdFromUrl(page.url());

    const response = await page.request.get(
      `/admin/admin_cities/chart-data/?id=${cityId}&source=om&day=2026-01-02`,
    );
    expect(response.ok()).toBeTruthy();

    const payload = await response.json();
    expect(payload.local_day).toBe("2026-01-02");
    expect(payload.count).toBe(24);
    expect(payload.temperatures[0]).toBe(24);
    expect(payload.temperatures.at(-1)).toBe(47);
    expect(payload.day_links.length).toBeGreaterThan(1);
  });
});
