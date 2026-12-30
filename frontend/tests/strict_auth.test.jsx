import "@testing-library/jest-dom";
import { StrictMode } from "react";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import App from "../src/App.jsx";

vi.mock("../src/lib/api.js", async () => {
  const actual = await vi.importActual("../src/lib/api.js");
  return {
    ...actual,
    getMe: vi.fn().mockRejectedValue(new Error("Missing or invalid authentication credentials.")),
  };
});

describe("App auth bootstrap under React StrictMode", () => {
  it("exits 'Checking session...' and shows sign-in when /auth/me returns 401", async () => {
    render(
      <StrictMode>
        <App />
      </StrictMode>
    );

    expect(await screen.findByRole("button", { name: /^sign in$/i })).toBeInTheDocument();
    expect(screen.queryByText(/Checking session/i)).not.toBeInTheDocument();
  });
});
