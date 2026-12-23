import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { AudiotoolImporter } from "./audiotool-importer";

const session = vi.hoisted(() => ({
  status: "project-open",
  openProjectName: "first",
  projects: [
    { name: "first", displayName: "First" },
    { name: "second", displayName: "Second" },
  ],
  openProject: vi.fn(async () => {}),
  document: vi.fn(),
  samples: vi.fn(),
}));
vi.mock("@/hooks/use-audiotool", () => ({ useAudiotool: () => session }));
vi.mock("@/lib/firebase", () => ({ getIdToken: vi.fn() }));
vi.mock("@/lib/api", () => ({ linkAudiotoolInsert: vi.fn() }));

vi.mock("@/lib/audiotool/import-project", () => ({
  listImportableSampleNames: () => ["a", "b", "c", "d"],
  AUDIOTOOL_PROVENANCE: "Imported from Audiotool",
}));

afterEach(() => {
  cleanup();
  session.openProjectName = "first";
  vi.clearAllMocks();
});

it("starts a bounded batch and cancels unfinished sample downloads on exit", async () => {
  const download = vi.fn((_name: string, _format: object, signal?: AbortSignal) =>
    new Promise<Error>((resolve) => {
      signal?.addEventListener("abort", () => resolve(new Error("aborted")));
    }));
  session.document.mockReturnValue({});
  session.samples.mockReturnValue({ download });
  const view = render(<AudiotoolImporter onImported={vi.fn()} />);
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "first" } });
  fireEvent.click(screen.getByRole("button"));
  expect(download).toHaveBeenCalledTimes(3);
  view.unmount();
  await Promise.resolve();
  expect(download.mock.calls.every(([, , signal]) => signal?.aborted)).toBe(true);
  expect(download).toHaveBeenCalledTimes(3);
});

it("keeps import disabled until the synced document matches the selected project", () => {
  const node = () => <AudiotoolImporter onImported={vi.fn()} />;
  const view = render(node());
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "second" } });
  const button = screen.getByRole("button") as HTMLButtonElement;
  expect(button.disabled).toBe(true);
  fireEvent.click(button);
  expect(session.document).not.toHaveBeenCalled();
  session.openProjectName = "second";
  view.rerender(node());
  expect(button.disabled).toBe(false);
});
