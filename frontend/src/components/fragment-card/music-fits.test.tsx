import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { MusicFits } from "./music-fits";

const api = vi.hoisted(() => ({ apiFetch: vi.fn(), apiPost: vi.fn() }));
vi.mock("@/lib/api", () => api);
vi.mock("./pair-player", () => ({
  PairPlayer: ({ onHeard, edit }: { onHeard?: () => void; edit?: { drift_ms?: number[] } }) => (
    <button data-drift={edit?.drift_ms?.join()} onClick={onHeard}>
      Audition
    </button>
  ),
}));
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});
const row = { id: "b", title: "beat", can_pair: true, sketch_basis: "pulse" };
const open = () => {
  render(
    <MusicFits
      fragment={{
        _id: "a",
        type: "audio",
        tags: [],
        emotions: [],
        themes: [],
        user_id: "u",
        created_at: "2026-01-01",
        sketch_enabled: true,
      }}
    />,
  );
  fireEvent.click(screen.getByText("Find what fits"));
};
it("withholds a weak match and lets the musician request other options", async () => {
  api.apiFetch
    .mockResolvedValueOnce({ search: "across", fits: [], reason: "uncertain" })
    .mockResolvedValueOnce({ fits: [{ ...row, sketch_basis: undefined }] });
  open();
  expect(await screen.findByText(/No clear fit/)).toBeInTheDocument();
  expect(screen.queryByText("Create project")).toBeNull();
  fireEvent.click(screen.getByText("Explore other parts"));
  expect(await screen.findByText("Audition")).toBeInTheDocument();
  expect(api.apiFetch).toHaveBeenLastCalledWith("/fragments/a/fits");
});
it("rechecks the selected search when confirming", async () => {
  api.apiFetch.mockResolvedValueOnce({ search: "across", fits: [row] });
  api.apiPost.mockResolvedValueOnce({ project_id: "p" });
  open();
  expect(await screen.findByText(/recurring accents/)).toBeInTheDocument();
  fireEvent.click(screen.getByText("Create project"));
  await waitFor(() =>
    expect(api.apiPost).toHaveBeenCalledWith("/fragments/a/fits/project", {
      partner_id: "b",
      search: "across",
    }),
  );
});

it("listening is neutral until a vote, a rejection is reversible, and nothing is posted", async () => {
  api.apiFetch.mockResolvedValue({
    search: "across",
    fits: [{ ...row, taste: Array(14).fill(0.2) }],
  });
  open();
  fireEvent.click(await screen.findByLabelText("Remember my choices on this device"));
  expect(screen.queryByText("Not a fit")).toBeNull();
  fireEvent.click(screen.getByText("Audition"));
  expect(screen.getByText(/0 choices/)).toBeInTheDocument();
  fireEvent.click(screen.getByText("Not a fit"));
  expect(screen.queryByText("Create project")).toBeNull();
  fireEvent.click(screen.getByText("Undo rejection"));
  expect(screen.getByText("Create project")).toBeInTheDocument();
  fireEvent.click(screen.getByText("Works for me"));
  expect(screen.getByText(/1 choice/)).toBeInTheDocument();
  fireEvent.click(screen.getByText("Undo choice"));
  expect(screen.getByText(/0 choices/)).toBeInTheDocument();
  expect(api.apiPost).not.toHaveBeenCalled();
});

it("loads wider comparisons only on request and keeps them distinct from suggestions", async () => {
  api.apiFetch
    .mockResolvedValueOnce({ search: "across", fits: [], reason: "uncertain", can_compare: true })
    .mockResolvedValueOnce({
      search: "compare",
      fits: Array.from({ length: 5 }, (_, i) => ({ ...row, id: String(i), title: "Take " + i })),
    });
  open();
  expect(await screen.findByText(/No clear fit/)).toBeInTheDocument();
  expect(api.apiFetch).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByText("Compare more recordings"));
  expect(await screen.findByText(/Listening only/)).toBeInTheDocument();
  expect(api.apiFetch).toHaveBeenLastCalledWith("/fragments/a/fits?search=compare");
  expect(screen.getAllByText("Audition")).toHaveLength(3);
  expect(screen.queryByText("Create project")).toBeNull();
  fireEvent.click(screen.getByText("Show more"));
  expect(screen.getAllByText("Audition")).toHaveLength(5);
});

it("requires hearing an arrangement before creating it and checks that exact edit", async () => {
  const edit = { semitones: -2, offset_ms: 232 };
  api.apiFetch
    .mockResolvedValueOnce({ search: "across", fits: [], can_harmonize: true })
    .mockResolvedValueOnce({
      search: "harmony",
      fits: [{ id: "keys", title: "Piano", edit, can_pair: true }],
    });
  api.apiPost.mockResolvedValueOnce({ project_id: "p" });
  open();
  fireEvent.click(await screen.findByText("Try harmony and timing"));
  expect(await screen.findByText("Piano")).toBeInTheDocument();
  expect(api.apiFetch).toHaveBeenLastCalledWith("/fragments/a/fits?search=harmony");
  expect(screen.queryByText("Create project")).toBeNull();
  fireEvent.click(screen.getAllByText("Audition")[0]);
  fireEvent.click(screen.getByText("Create project"));
  await waitFor(() =>
    expect(api.apiPost).toHaveBeenCalledWith("/fragments/a/fits/project", {
      partner_id: "keys",
      search: "harmony",
      edit,
    }),
  );
});

it("keeps flexible timing intact when a suggestion contains a drift curve", async () => {
  const edit = { semitones: -2, offset_ms: 232, drift_ms: [80, 130, 50, 0, -100] };
  api.apiFetch
    .mockResolvedValueOnce({ search: "across", fits: [], can_harmonize: true })
    .mockResolvedValueOnce({
      search: "harmony",
      fits: [{ id: "keys", title: "Piano", edit, can_pair: true, taste: Array(30).fill(0.1) }],
    });
  api.apiPost.mockResolvedValueOnce({ project_id: "p" });
  open();
  fireEvent.click(await screen.findByText("Try harmony and timing"));
  fireEvent.click(await screen.findByLabelText("Remember my choices on this device"));
  fireEvent.click(screen.getAllByText("Audition")[0]);
  expect(screen.getByText("Audition")).toHaveAttribute("data-drift", "0,0,0,0,0");
  expect(screen.queryByLabelText("Follow phrase timing")).toBeNull();
  fireEvent.click(screen.getByText("Create project"));
  await waitFor(() =>
    expect(api.apiPost).toHaveBeenCalledWith("/fragments/a/fits/project", {
      partner_id: "keys",
      search: "harmony",
      edit,
      follow_drift: false,
    }),
  );
});

it("requires a fresh listen to keep the original and never submits another arrangement", async () => {
  const edit = { semitones: 2, offset_ms: 232, drift_ms: [0, 0, 0, 0, 0] };
  const original = { edit: { ...edit, semitones: 0, offset_ms: 0 }, taste: Array(30).fill(0) };
  const explore = { edit: { ...edit, semitones: 3 }, taste: Array(30).fill(0.1) };
  api.apiFetch
    .mockResolvedValueOnce({ search: "across", fits: [], can_harmonize: true })
    .mockResolvedValueOnce({
      search: "harmony",
      fits: [
        {
          id: "keys",
          title: "Piano",
          edit,
          original,
          explore,
          can_pair: true,
          taste: Array(30).fill(0.15),
        },
      ],
    });
  api.apiPost.mockResolvedValueOnce({ project_id: "p" });
  open();
  fireEvent.click(await screen.findByText("Try harmony and timing"));
  fireEvent.click(await screen.findByLabelText("Remember my choices on this device"));
  fireEvent.change(screen.getByLabelText("Arrangement"), { target: { value: "suggested" } });
  fireEvent.click(screen.getAllByText("Audition")[0]);
  fireEvent.click(screen.getByText("Not a fit"));
  fireEvent.change(screen.getByLabelText("Arrangement"), { target: { value: "original" } });
  expect(screen.queryByText("Create project")).toBeNull();
  expect(screen.queryByText("Not a fit")).toBeNull();
  fireEvent.click(screen.getAllByText("Audition")[0]);
  fireEvent.click(screen.getByText("Works for me"));
  expect(screen.getByText(/2 choices/)).toBeInTheDocument();
  fireEvent.click(screen.getByText("Create project"));
  await waitFor(() =>
    expect(api.apiPost).toHaveBeenCalledWith("/fragments/a/fits/project", {
      partner_id: "keys",
      search: "harmony",
      edit: original.edit,
    }),
  );
});

it("preserves the heard arrangement when a different search fails", async () => {
  const edit = { semitones: 2, offset_ms: 232 };
  const original = { edit: { semitones: 0, offset_ms: 0 } };
  api.apiFetch
    .mockResolvedValueOnce({ search: "across", fits: [], can_harmonize: true })
    .mockResolvedValueOnce({
      search: "harmony",
      fits: [{ ...row, edit, original, explore: { edit }, timing: original }],
      can_compare: true,
    })
    .mockRejectedValueOnce(new Error());
  open();
  fireEvent.click(await screen.findByText("Try harmony and timing"));
  fireEvent.click(await screen.findByText("Audition"));
  fireEvent.click(screen.getByText("Compare more recordings"));
  await screen.findByRole("alert");
  expect(screen.getByLabelText("Arrangement")).toHaveValue("original");
  expect(screen.getByText("Create project")).toBeVisible();
});

it("keeps expressive timing by offering only the original and a fixed alternative", async () => {
  const edit = { semitones: 1, offset_ms: 90, drift_ms: [0, 50, 100, 120, 150] };
  const original = { edit: { semitones: 0, offset_ms: 0, drift_ms: [0, 0, 0, 0, 0] } };
  api.apiFetch
    .mockResolvedValueOnce({ search: "across", fits: [], can_harmonize: true })
    .mockResolvedValueOnce({
      search: "harmony",
      fits: [{ ...row, edit, original, explore: { edit }, pitch: original, timing: original }],
    });
  open();
  fireEvent.click(await screen.findByText("Try harmony and timing"));
  const choice = await screen.findByLabelText("Arrangement");
  expect(choice).toHaveValue("original");
  expect(choice.querySelectorAll("option")).toHaveLength(2);
  expect(screen.queryByLabelText("Follow phrase timing")).toBeNull();
  expect(screen.queryByText(/predict my choices/)).toBeNull();
});
