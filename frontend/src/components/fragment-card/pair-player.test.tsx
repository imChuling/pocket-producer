import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { PairPlayer } from "./pair-player";

const post = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api", () => ({ apiPost: post }));
vi.mock("@/lib/firebase", () => ({ getIdToken: vi.fn() }));
afterEach(() => {
  cleanup();
  post.mockReset();
});
const base = {
  left: "a",
  right: "b",
  balance: 50,
  semitones: -2,
  offset_ms: 420,
  loop: false,
  revision: 2,
  drift_ms: [0, 40, 0, 0, 0],
  follow_drift: true,
};
const open = () =>
  render(<PairPlayer left="a" right="b" saved={base} labels={["Voice", "Piano"]} projectId="p" />);
const click = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

it("restores every mix control to the last successful save without another request", async () => {
  open();
  click("Reset pitch");
  expect(screen.getByText("Unsaved changes")).toBeVisible();
  post.mockResolvedValueOnce({ ...base, semitones: 0, revision: 3 });
  click("Save mix");
  expect(await screen.findByText("Mix saved")).toBeVisible();
  click("Solo left");
  click("Reset timing");
  fireEvent.click(screen.getByLabelText("Loop"));
  fireEvent.change(screen.getByLabelText("Right part pitch"), { target: { value: "4" } });
  click("Revert changes");
  expect(screen.getByLabelText("Right part pitch")).toHaveValue("0");
  expect(screen.getByLabelText("Part balance")).toHaveValue("50");
  expect(screen.getByLabelText("Timing offset")).toHaveValue("420");
  expect(screen.getByLabelText("Follow phrase timing")).toBeChecked();
  expect(screen.getByLabelText("Loop")).not.toBeChecked();
  expect(screen.queryByText("Unsaved changes")).toBeNull();
  expect(post).toHaveBeenCalledTimes(1);
});

it("keeps a failed draft retryable without overwriting the saved baseline", async () => {
  open();
  click("Reset timing");
  post.mockRejectedValueOnce(new Error());
  click("Save mix");
  expect(await screen.findByRole("alert")).toHaveTextContent("Mix not saved");
  expect(screen.getByLabelText("Timing offset")).toHaveValue("0");
  click("Revert changes");
  expect(screen.getByLabelText("Timing offset")).toHaveValue("420");
  expect(screen.queryByRole("alert")).toBeNull();
});

it("saves and reverts the order while keeping layer settings available", async () => {
  open();
  click("In turns");
  expect(screen.getByRole("button", { name: "Play in turns" })).toBeVisible();
  expect(screen.queryByLabelText("Right part pitch")).toBeNull();
  post.mockResolvedValueOnce({ ...base, arrangement: "answer", revision: 3 });
  click("Save mix");
  expect(await screen.findByText("Mix saved")).toBeVisible();
  expect(post).toHaveBeenCalledWith("/projects/p/mix", expect.objectContaining({
    arrangement: "answer", revision: 2,
  }));
  click("Together");
  expect(screen.getByLabelText("Timing offset")).toHaveValue("420");
  click("Revert changes");
  expect(screen.getByRole("button", { name: "In turns" })).toHaveAttribute("aria-pressed","true");
});
