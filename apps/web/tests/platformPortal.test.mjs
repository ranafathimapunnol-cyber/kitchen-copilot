// Unit tests for the separate sign-in entry pages (7 Dec 2026): which page
// each platform account uses, where it lands, and that a password link or an
// expired session can only send someone to a known sign-in page.
// Run with: npm test

import { test } from "node:test";
import assert from "node:assert/strict";

import { CONSOLE_HOME, PORTAL_LOGIN, SIGN_IN_PAGES, allowedPath, loginPathFor, portalOf, safeSignInPath } from "../src/lib/platformPortal.ts";
import { inviteLink } from "../src/lib/platform.ts";
import { canAccessPath } from "../src/lib/auth/permissions.ts";

test("three separate entry pages: campus, platform and organisation", () => {
  assert.deepEqual([...SIGN_IN_PAGES], ["/login", "/platform/login", "/organisation/login"]);
  assert.equal(PORTAL_LOGIN.platform, "/platform/login");
  assert.equal(PORTAL_LOGIN.organisation, "/organisation/login");
});

test("an account with an organisation is an Organisation Admin; without one, a Platform Super Admin", () => {
  assert.equal(portalOf({ organization_id: 4 }), "organisation");
  assert.equal(portalOf({ organization_id: null }), "platform");
});

test("each platform account lands on its own home inside the console", () => {
  assert.deepEqual(CONSOLE_HOME, { platform: "/platform/organizations", organisation: "/platform/overview" });
});

test("a Platform Super Admin has Organisations, System Health and Settings; an Organisation Admin has Overview, Campuses and Settings", () => {
  for (const path of ["/platform/organizations", "/platform/organizations/3", "/platform/health", "/platform/settings", "/platform/campuses/2"]) {
    assert.ok(allowedPath("platform", path), path);
  }
  assert.ok(!allowedPath("platform", "/platform/overview"));
  for (const path of ["/platform/overview", "/platform/campuses", "/platform/campuses/2", "/platform/settings"]) {
    assert.ok(allowedPath("organisation", path), path);
  }
  for (const path of ["/platform/organizations", "/platform/organizations/3", "/platform/health", "/platform/organizationsX", "/dashboard"]) {
    assert.ok(!allowedPath("organisation", path), path);
  }
});

test("an invitation link is the API's absolute link, else this origin plus the setup path, never anything else", () => {
  assert.equal(inviteLink({ link: "https://kc.example/set-password#token=a", path: "/set-password#token=a" }, "http://x"), "https://kc.example/set-password#token=a");
  assert.equal(inviteLink({ link: null, path: "/set-password#token=abc" }, "http://localhost:3000"), "http://localhost:3000/set-password#token=abc");
  assert.equal(inviteLink({ link: null, path: "//evil.example/x" }, "http://localhost:3000"), null);
  assert.equal(inviteLink({ link: null }, "http://localhost:3000"), null);
});

test("an expired session returns to the page this browser signed in on, the platform page by default", () => {
  assert.equal(loginPathFor("organisation"), "/organisation/login");
  assert.equal(loginPathFor("platform"), "/platform/login");
  assert.equal(loginPathFor(null), "/platform/login");
  assert.equal(loginPathFor("https://evil.example"), "/platform/login");
});

test("a password link only ever continues to a known sign-in page", () => {
  assert.equal(safeSignInPath("/organisation/login"), "/organisation/login");
  assert.equal(safeSignInPath("/platform/login"), "/platform/login");
  assert.equal(safeSignInPath("/login"), "/login");
  for (const bad of ["https://evil.example/login", "//evil.example", "/dashboard", "/platform/organizations", "", null, undefined, 42]) {
    assert.equal(safeSignInPath(bad), "/login");
  }
});

test("campus roles cannot open the organisation or platform console from the campus app", () => {
  for (const role of ["ADMIN", "KITCHEN_MANAGER", "STAFF"]) {
    assert.equal(canAccessPath(role, "/dashboard/platform", []), false);
  }
});
