import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";

import type { Fragment } from "@/types";

const apiPost = vi.fn();
const apiFetch = vi.fn();
vi.mock("@/lib/api", () => ({
  apiFetch: (...args: unknown[]) => apiFetch(...args),
  apiPost: (...args: unknown[]) => apiPost(...args),
}));

import { CommentsEditor } from "./comments-editor";
import { TextContent } from "./text-content";

afterEach(() => {
  cleanup();
  apiPost.mockReset();
  apiFetch.mockReset();
  vi.unstubAllGlobals();
});

const comments = [
  { id: "c1", text: "try this slower", created_at: "2026-06-10T00:00:00Z" },
  { id: "c2", text: "goes with the piano", created_at: "2026-06-11T00:00:00Z" },
];
const lyric = {
  _id: "f1", type: "text", text: "third line", raw_text: "first line", user_edited_fields: ["text"],
} as Fragment;
const edits = [{ id: "e1", text: "second line", edited_at: "2026-06-10T00:00:00Z" }];

for (const accepted of [false, true]) {
  const result = accepted ? "deletes only the confirmed" : "sends no request after cancelling a";

  it(`${result} comment`, async () => {
    const confirm = vi.fn(() => accepted);
    vi.stubGlobal("confirm", confirm);
    apiPost.mockResolvedValue({});
    const onUpdated = vi.fn();
    render(<CommentsEditor fragmentId="f1" comments={comments} onUpdated={onUpdated} />);

    await userEvent.click(screen.getAllByRole("button", { name: "Delete comment" })[1]);

    expect(confirm).toHaveBeenCalledExactlyOnceWith(
      expect.stringMatching(/goes with the piano[^]*cannot be undone/),
    );
    expect(apiPost.mock.calls).toEqual(accepted ? [["/fragments/f1/comments/c2/delete", {}]] : []);
    expect(onUpdated).toHaveBeenCalledTimes(accepted ? 1 : 0);
  });

  it(`${result} earlier lyric`, async () => {
    const confirm = vi.fn(() => accepted);
    vi.stubGlobal("confirm", confirm);
    apiFetch.mockResolvedValue({ edit_history: edits });
    apiPost.mockResolvedValue({});
    render(<TextContent fragment={lyric} />);
    await userEvent.click(screen.getByRole("button", { name: "Edit history" }));

    await userEvent.click(await screen.findByRole("button", { name: "Delete history entry" }));

    expect(confirm).toHaveBeenCalledExactlyOnceWith(
      expect.stringMatching(/second line[^]*cannot be undone/),
    );
    expect(apiPost.mock.calls).toEqual(accepted ? [["/fragments/f1/edit-history/e1/delete", {}]] : []);
    expect(screen.queryAllByText(/second line/)).toHaveLength(accepted ? 0 : 1);
  });
}
