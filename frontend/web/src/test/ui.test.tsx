import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { DataTable } from "../components/ui";

describe("data presentation", () => {
  it("does not print nested source objects as raw JSON", () => {
    render(
      <DataTable
        rowKey="id"
        rows={[{ id: "ev-1", metadata: { sensor_type: "radar" } }]}
        columns={[{ key: "metadata", label: "Metadata" }]}
      />,
    );
    expect(screen.getByText("Details")).toBeInTheDocument();
    expect(screen.queryByText(/sensor_type/)).not.toBeInTheDocument();
  });

  it("shows a clear empty state when the API returns no records", () => {
    render(<DataTable rowKey="id" rows={[]} columns={[{ key: "id", label: "ID" }]} />);
    expect(screen.getByRole("status")).toHaveTextContent("No information is available");
  });
});
