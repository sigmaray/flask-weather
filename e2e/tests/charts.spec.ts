import { test, expect } from "@playwright/test";

import { login, logout } from "./support/auth";
import {
  ensureTestCitiesSeeded,
  expectFlash,
  openCityDetails,
} from "./support/helpers";

test.describe.serial("Charts", () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test("Charts page requires authentication", async ({ page }) => {
    await logout(page);

    await page.goto("/admin/charts/");
    await expect(page).toHaveURL(/\/auth\/login/);
  });

  test("Charts page shows weather API load stats after fetch", async ({ page }) => {
    await ensureTestCitiesSeeded(page);
    await openCityDetails(page, "Berlin");
    await page.getByRole("button", { name: "Fetch now" }).click();
    await expectFlash(page, "Weather data fetched.", 30_000);

    await page.getByRole("link", { name: "Charts", exact: true }).click();
    await expect(page).toHaveURL(/\/admin\/charts/);
    await expect(page.getByText("Weather API load statistics")).toBeVisible();

    const redisUnavailable = page.getByText("Redis is not configured");
    if (await redisUnavailable.isVisible()) {
      await expect(redisUnavailable).toBeVisible();
      return;
    }

    await expect(page.locator("#api-load-chart")).toBeVisible();
    await expect(page.getByRole("cell", { name: "Open-Meteo", exact: true })).toBeVisible();
    await expect(page.locator("td.text-success").filter({ hasText: /^[1-9]/ })).toBeVisible();
  });
});
