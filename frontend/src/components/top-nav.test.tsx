import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { TopNav } from "./top-nav";

vi.mock("next/navigation", () => ({ usePathname: () => "/projects/take" }));
vi.mock("@/hooks/use-auth", () => ({ useAuth: () => ({ user: { uid: "u" } }) }));
vi.mock("@/hooks/use-notifications", () => ({
  useNotifications: () => ({ notifications: [], unreadCount: 0 }),
}));
vi.mock("@/lib/firebase", () => ({ signOut: vi.fn(), signInWithGoogle: vi.fn() }));
afterEach(cleanup);

it("names the mobile destinations and flags the active section", () => {
  render(<TopNav />);
  const menu = within(screen.getByRole("navigation", { name: "Main" }));
  expect(menu.getByRole("link", { name: "Projects" })).toHaveAttribute("aria-current", "page");
  expect(menu.queryByRole("link", { name: "DNA" })).toBeNull();
  expect(menu.getByRole("link", { name: "Audiotool" })).toHaveAttribute("href", "/audiotool");
  expect(menu.getByRole("link", { name: "Capture" })).toHaveAttribute("aria-label", "Capture");
});

it("dismisses notifications on Escape and returns focus", () => {
  render(<TopNav />);
  const bell = screen.getByRole("button", { name: "Notifications" });
  fireEvent.click(bell);
  expect(bell).toHaveAttribute("aria-expanded", "true");
  fireEvent.keyDown(document, { key: "Escape" });
  expect(bell).toHaveAttribute("aria-expanded", "false");
  expect(bell).toHaveFocus();
});
