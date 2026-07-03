import { test, expect } from "@playwright/test";

import { login, logout } from "./support/auth";
import {
  ensureTestCitiesSeeded,
  expectFlash,
  openCityDetails,
} from "./support/helpers";

test.describe.serial("Info", () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test("Info page requires authentication", async ({ page }) => {
    await logout(page);

    await page.goto("/admin/info/");
    await expect(page).toHaveURL(/\/auth\/login/);
  });

  test("Info page shows database overview after weather fetch", async ({ page }) => {
    await ensureTestCitiesSeeded(page);
    await openCityDetails(page, "Berlin");
    await page.getByRole("button", { name: "Fetch now" }).click();
    await expectFlash(page, "Weather data fetched.", 30_000);

    await page.getByRole("link", { name: "Info", exact: true }).click();
    await expect(page).toHaveURL(/\/admin\/info/);
    await expect(page.getByText("Database overview")).toBeVisible();
    await expect(page.getByRole("columnheader", { name: "Count" })).toBeVisible();
    await expect(page.getByRole("cell", { name: "Cities", exact: true })).toBeVisible();
    await expect(page.getByRole("cell", { name: "Open-Meteo weather records", exact: true })).toBeVisible();
    await expect(page.getByRole("cell", { name: "OpenWeatherMap weather records", exact: true })).toBeVisible();

    const citiesRow = page.getByRole("row", { name: /Cities/ });
    await expect(citiesRow.getByRole("cell").nth(1)).not.toHaveText("0");

    const omRow = page.getByRole("row", { name: /Open-Meteo weather records/ });
    await expect(omRow.getByRole("cell").nth(1)).not.toHaveText("0");
    await expect(omRow.getByRole("cell").nth(2)).toContainText(/\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} UTC/);
    await expect(omRow.getByRole("cell").nth(3)).toContainText(/\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} UTC/);
  });
});
