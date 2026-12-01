import "@testing-library/jest-dom/vitest";
import { cleanup, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { readOperatorPage } from "../../../api/api-community-operator";
import { contributorFixture, keyFixture, pageFixture } from "../test-fixtures";
import { renderOperator, stubOperatorFetch } from "../test-render";
import { InspectPage } from "./inspect-page";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it("shows the contributor's signing keys in Resource Lookup", async () => {
  stubOperatorFetch();
  renderOperator(<InspectPage params={{ selected: contributorFixture.contributorId, kind: "contributor" }} />);
  const keys = await screen.findByRole("region", { name: "Key history" });
  expect(within(keys).getByText(keyFixture.keyId)).toBeInTheDocument();
  expect(within(keys).getByText("retired")).toBeInTheDocument();
  expect(screen.queryByText("Service data unavailable")).not.toBeInTheDocument();
});

it("rejects malformed signing-key fingerprints", async () => {
  stubOperatorFetch(() => pageFixture([{ ...keyFixture, keyId: "sha256:123" }]));
  await expect(readOperatorPage("keys", null, new AbortController().signal, contributorFixture.contributorId))
    .rejects.toMatchObject({ status: 503 });
});
