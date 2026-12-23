import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import ProjectsPage from "./page";
const calls = vi.hoisted(() => ({ post: vi.fn(), refresh: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({}) }));
vi.mock("@/hooks/use-auth", () => ({ useAuth: () => ({ user: { uid: "me" } }) }));
vi.mock("@/hooks/use-projects", () => ({
  useProjects: () => ({ projects: [], refresh: calls.refresh }),
}));
vi.mock("@/lib/api", () => ({ apiPost: calls.post }));
afterEach(cleanup);

it("offers an incremental check without a destructive reset", async () => {
  calls.post.mockResolvedValue({ message: "Checked 3 ungrouped fragments.", processed: 3 });
  render(<ProjectsPage />);
  expect(screen.queryByRole("button", { name: "Reset" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Check ungrouped fragments" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Checked 3");
  expect(calls.post).toHaveBeenCalledWith("/reprocess-projects", {});
  expect(calls.refresh).toHaveBeenCalled();
});
