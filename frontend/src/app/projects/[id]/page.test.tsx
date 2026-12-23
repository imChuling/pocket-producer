import { Suspense } from "react";
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import ProjectDetailPage from "./page";

const project = {
  connection_types: [] as string[],
  _id: "p1",
  title: "Night",
  rescue_score: null,
  sections: [],
  audiotool_project_id: "projects/night",
  fragments: [{ _id: "s1", type: "audio", audio_url: "/audio" }],
};
vi.mock("@/lib/firebase", () => ({ getIdToken: vi.fn(async () => "token") }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace: vi.fn() }) }));
vi.mock("@/hooks/use-auth", () => ({ useAuth: () => ({ user: { uid: "u" } }) }));
vi.mock("@/hooks/use-projects", () => ({ useProjectDetail: () => ({ project }) }));
vi.mock("@/lib/api", () => ({ apiPost: vi.fn() }));
vi.mock("@/components/fragment-card", () => ({ FragmentCard: () => null }));
vi.mock("@/components/guided-tour", () => ({ GuidedTour: () => null }));
afterEach(cleanup);

it("separates trying the source material from resuming a linked session", async () => {
  await act(async () => {
    render(
      <Suspense>
        <ProjectDetailPage params={Promise.resolve({ id: "p1" })} />
      </Suspense>,
    );
  });
  expect(await screen.findByRole("link", { name: /try project audio/i })).toHaveAttribute(
    "href",
    "/audiotool?project_id=p1",
  );
  expect(screen.getByRole("link", { name: /resume/i })).toHaveAttribute(
    "href",
    "/audiotool?session=projects%2Fnight",
  );
});

it("replays a confirmed pair even if it has fallen out of the current shortlist", async () => {
  const first = { ...project.fragments[0], model_first: true, title: "Line" };
  const second = { ...first, _id: "s2", title: "Keys" };
  const original = project.fragments;
  project.fragments = [first, second];
  project.connection_types = ["cross_role_fit"];
  try {
    await act(async () => {
      render(
        <Suspense>
          <ProjectDetailPage params={Promise.resolve({ id: "p1" })} />
        </Suspense>,
      );
    });
    expect(await screen.findByRole("button", { name: "Play together" })).toBeVisible();
    expect(screen.getByRole("slider", { name: "Part balance" })).toHaveValue("50");
  } finally {
    project.fragments = original;
    project.connection_types = [];
  }
});

it("plays a pair inside a larger automatic project and keeps lyrics in the project", async () => {
  const original = project.fragments;
  const { fireEvent } = await import("@testing-library/react");
  project.fragments = [
    { ...original[0], type: "text", _id: "words" },
    ...["a", "b", "c"].map((_id) => ({ ...original[0], _id, title: _id, status: "ready" })),
  ];
  try {
    await act(async () => {
      render(
        <Suspense>
          <ProjectDetailPage params={Promise.resolve({ id: "p1" })} />
        </Suspense>,
      );
    });
    expect(await screen.findByText("4 Fragments")).toBeVisible();
    const right = screen.getByRole("combobox", { name: "Second recording" });
    expect(right).toHaveValue("b");
    expect(screen.queryByRole("option", { name: "words" })).toBeNull();
    fireEvent.change(right, { target: { value: "c" } });
    expect(right).toHaveValue("c");
    fireEvent.click(screen.getByText("Solo left"));
    expect(right).toBeDisabled();
    fireEvent.click(screen.getByText("Revert changes"));
    expect(right).toBeEnabled();
  } finally {
    project.fragments = original;
  }
});
