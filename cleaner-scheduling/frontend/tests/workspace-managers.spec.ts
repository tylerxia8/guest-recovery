import { expect, test } from "@playwright/test";

test("owner creates a private invite that a manager can use with their own email", async ({browser, page, baseURL}) => {
  test.skip(process.env.WORKSPACE_SIGNUP_ENABLED !== "true", "Requires workspace signup mode");
  await page.context().addCookies([{name: "manager-session", value: "fixture-owner", url: baseURL!}]);
  await page.route("**/auth/security", route => route.fulfill({json: {
    workspace_owner: true, mfa_enabled: false, recovery_codes_remaining: 0,
  }}));
  await page.route("**/api/workspace/managers", route => route.fulfill({json: {managers: []}}));
  const email = "colleague@example.test";
  const invitation = "team_" + "a".repeat(43);
  await page.route("**/api/workspace/manager-invitations", async route => {
    expect(route.request().postDataJSON()).toEqual({email, send_email: true});
    await route.fulfill({status: 201, json: {
      invitation_token: invitation, email_status: "accepted",
      invitation_html: `<a href="${baseURL}/join#invite=${invitation}">Accept invitation</a>`,
    }});
  });
  await page.goto("/security");
  await page.getByLabel("Manager email").fill(email);
  await page.getByRole("button", {name: "Send invite"}).click();
  await expect(page.getByText(`Invite emailed to ${email}.`, {exact: false})).toBeVisible();
  const link = page.getByLabel("Private invite link");
  await expect(link).toHaveValue(`${baseURL}/join#invite=${invitation}`);
  const draft = await page.getByRole("link", {name: "Open email draft"}).getAttribute("href");
  const emailDraft = new URL(draft!);
  expect(emailDraft.pathname).toBe(email);
  expect(emailDraft.searchParams.get("subject")).toBe("Your Lucena Systems workspace invitation");
  expect(emailDraft.searchParams.get("body")).toContain(await link.inputValue());

  await page.evaluate(() => {
    Object.defineProperty(navigator.clipboard, "write", {value: async ([item]: ClipboardItem[]) => {
      const html = await (await item.getType("text/html")).text();
      const text = await (await item.getType("text/plain")).text();
      document.body.dataset.invitationClipboard = JSON.stringify({html, text});
    }});
  });
  await page.getByRole("button", {name: "Copy formatted email"}).click();
  await expect(page.getByText("Formatted invitation copied. Paste it into your email.")).toBeVisible();
  const copiedEmail = JSON.parse((await page.locator("body").getAttribute("data-invitation-clipboard"))!);
  expect(copiedEmail.html).toContain("Accept invitation");
  expect(copiedEmail.html).toContain(await link.inputValue());
  expect(copiedEmail.text).toContain("Cleaner, Guest Messages, and Maintenance");


  const manager = await browser.newPage({viewport: {width: 390, height: 844}});
  try {
    await manager.route("**/auth/signup", async route => {
      expect(route.request().postDataJSON()).toMatchObject({email, invitation_token: invitation});
      await route.fulfill({status: 403, json: {error: {message: "Fixture signup submitted"}}});
    });
    await manager.goto(await link.inputValue());
    await manager.getByRole("link", {name: "Create an account"}).click();
    await manager.getByRole("button", {name: "Create account"}).click();
    await manager.getByLabel("Your name").fill("Fictional manager");
    await manager.getByLabel("Email", {exact: true}).fill(email);
    await manager.getByLabel("Password", {exact: false}).fill("fictional-manager-password");
    await manager.getByRole("button", {name: "Create account"}).click();
    await expect(manager.getByText("Fixture signup submitted", {exact: true})).toBeVisible();
    expect(new URL(manager.url()).hash).toBe("");
  } finally {
    await manager.close();
  }
});

test("an existing manager accepts an invitation and chooses the new company", async ({page, baseURL}) => {
  test.skip(process.env.WORKSPACE_SIGNUP_ENABLED !== "true", "Requires workspace signup mode");
  const invitation = "team_" + "b".repeat(43);
  await page.context().addCookies([{name: "manager-session", value: "fixture-account", url: baseURL!}]);
  await page.route("**/auth/join", async route => {
    expect(route.request().postDataJSON()).toEqual({invitation_token: invitation});
    await route.fulfill({json: {workspace_id: "invited"}});
  });
  await page.route("**/auth/workspaces", route => route.fulfill({json: {
    current: "original", items: [{id: "original", name: "Original Company"}, {id: "invited", name: "Second Company"}],
  }}));
  await page.route("**/auth/switch-workspace", async route => {
    expect(route.request().postDataJSON()).toEqual({workspace_id: "invited"});
    await route.fulfill({json: {ok: true}});
  });
  await page.goto(`/join#invite=${invitation}`);
  await page.getByRole("button", {name: "Accept invitation"}).click();
  await expect(page.getByText("You joined the workspace.")).toBeVisible();
  expect(new URL(page.url()).hash).toBe("");
  await page.getByRole("link", {name: "Choose workspace"}).click();
  await expect(page.getByText("Original Company · Current")).toBeVisible();
  await page.getByRole("button", {name: "Second Company"}).click();
  await expect(page).toHaveURL(/\/home$/);
  await expect(page.getByRole("heading", {name: "Workspace home"})).toBeVisible();
  await expect(page.getByRole("link", {name: "Open Cleaner"})).toHaveAttribute("href", "/dashboard");
  await expect(page.getByRole("navigation", {name: "Cleaner navigation"})).toHaveCount(0);
  await expect(page.getByRole("link", {name: "Cleaner roster"})).toHaveAttribute("href", "/cleaners");
  await expect(page.getByRole("link", {name: "Hospitable"})).toHaveAttribute("href", "/reservations");
  await page.route("**/api/workspace/onboarding-emails", route => route.fulfill({json: {counts: {total: 0}}}));
  await page.route("**/api/dashboard", route => route.fulfill({status: 503, json: {}}));
  await page.getByRole("link", {name: "Open Cleaner"}).click();
  await expect(page).toHaveURL(/\/dashboard$/);
  const cleanerNavigation = page.getByRole("navigation", {name: "Cleaner navigation"});
  await expect(cleanerNavigation.getByRole("link")).toHaveText(["Dashboard", "Cleaners", "Hospitable"]);
  await expect(cleanerNavigation.getByRole("link", {name: "Dashboard"})).toHaveAttribute("aria-current", "page");
  await expect(page.getByRole("navigation", {name: "Workspace tools"})).toHaveCount(0);
  await page.getByRole("link", {name: "Lucena Systems"}).click();
  await expect(page).toHaveURL(/\/home$/);
});
