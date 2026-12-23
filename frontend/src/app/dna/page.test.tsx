import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import LibraryStats from "./page";

vi.mock("next/navigation", () => ({ useRouter: () => ({}) }));
vi.mock("@/hooks/use-auth", () => {
  const user = { uid: "listener" };
  return { useAuth: () => ({ user, loading: false }) };
});
vi.mock("@/lib/api", () => ({
  apiFetch: async () => ({ emotions: { nostalgia: 6 }, total_fragments: 8, total_projects: 3 }),
}));
vi.mock("@/components/fragment-network", () => ({ FragmentNetwork: () => null }));
afterEach(cleanup);

it("shows library counts without assigning a personality from a tag", async () => {
  render(<LibraryStats />);
  expect(await screen.findByText("Fragments")).toBeVisible();
  expect(screen.getByText("8")).toBeVisible();
  expect(screen.getByText("3")).toBeVisible();
  expect(screen.queryByText("The Poet")).toBeNull();
  expect(screen.getByRole("heading", { name: "Library stats" })).toBeVisible();
});
