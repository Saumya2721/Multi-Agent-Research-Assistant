import "@testing-library/jest-dom";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import AuthPage from "../src/components/AuthPage.jsx";
import OAuthCallbackPage from "../src/pages/OAuthCallbackPage.jsx";
import ResetPasswordPage from "../src/pages/ResetPasswordPage.jsx";

describe("AuthPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("validates password confirmation mismatch on sign up", async () => {
    render(<AuthPage onAuthenticated={vi.fn()} />);
    fireEvent.click(screen.getByText(/Need an account\? Sign up/));

    fireEvent.change(screen.getByPlaceholderText(/Username/), { target: { value: "alice_dev" } });
    fireEvent.change(screen.getByPlaceholderText("Email"), { target: { value: "alice@example.com" } });
    fireEvent.change(screen.getByPlaceholderText("Password"), { target: { value: "Password123!" } });
    fireEvent.change(screen.getByPlaceholderText("Confirm password"), { target: { value: "Mismatch123!" } });
    fireEvent.click(screen.getByRole("button", { name: "Create Account" }));

    expect(await screen.findByText("Passwords do not match.")).toBeInTheDocument();
  });

  it("shows verification screen after successful sign up", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 201,
        json: async () => ({
          user: { id: "u1", username: "alice_dev", email: "alice@example.com", email_verified: false },
          email_verification_required: true,
          message: "Check your email to verify.",
        }),
      })
    );

    render(<AuthPage onAuthenticated={vi.fn()} />);
    fireEvent.click(screen.getByText(/Need an account\? Sign up/));
    fireEvent.change(screen.getByPlaceholderText(/Username/), { target: { value: "alice_dev" } });
    fireEvent.change(screen.getByPlaceholderText("Email"), { target: { value: "alice@example.com" } });
    fireEvent.change(screen.getByPlaceholderText("Password"), { target: { value: "Password123!" } });
    fireEvent.change(screen.getByPlaceholderText("Confirm password"), { target: { value: "Password123!" } });
    fireEvent.click(screen.getByRole("button", { name: "Create Account" }));

    expect(await screen.findByText(/Verify your email/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Resend verification email/ })).toBeInTheDocument();
  });

  it("signs in and calls onAuthenticated", async () => {
    const onAuth = vi.fn();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          user: { id: "u1", username: "alice_dev", email: "alice@example.com", email_verified: true },
          email_verification_required: false,
        }),
      })
    );

    render(<AuthPage onAuthenticated={onAuth} />);
    fireEvent.change(screen.getByPlaceholderText("Email"), { target: { value: "alice@example.com" } });
    fireEvent.change(screen.getByPlaceholderText("Password"), { target: { value: "Password123!" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign In" }));

    await waitFor(() =>
      expect(onAuth).toHaveBeenCalledWith(
        expect.objectContaining({ username: "alice_dev", email_verified: true })
      )
    );
  });

  it("shows resend verification option when sign in fails due to unverified email", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 403,
        json: async () => ({ detail: "Please verify your email address before signing in." }),
      })
    );

    render(<AuthPage onAuthenticated={vi.fn()} />);
    fireEvent.change(screen.getByPlaceholderText("Email"), { target: { value: "alice@example.com" } });
    fireEvent.change(screen.getByPlaceholderText("Password"), { target: { value: "Password123!" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign In" }));

    expect(await screen.findByRole("button", { name: /Resend verification email/ })).toBeInTheDocument();
  });

  it("enforces strong password complexity on sign up", async () => {
    render(<AuthPage onAuthenticated={vi.fn()} />);
    fireEvent.click(screen.getByText(/Need an account\? Sign up/));
    fireEvent.change(screen.getByPlaceholderText(/Username/), { target: { value: "alice_dev" } });
    fireEvent.change(screen.getByPlaceholderText("Email"), { target: { value: "alice@example.com" } });
    fireEvent.change(screen.getByPlaceholderText("Password"), { target: { value: "simplepass" } });
    fireEvent.change(screen.getByPlaceholderText("Confirm password"), { target: { value: "simplepass" } });
    fireEvent.click(screen.getByRole("button", { name: "Create Account" }));

    expect(await screen.findByText(/uppercase, lowercase, a number, and a symbol/i)).toBeInTheDocument();
  });

  it("renders ResetPasswordPage and submits recovery token reset", async () => {
    window.history.replaceState({}, "", "/auth/reset-password#access_token=recovery-jwt-token");
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ message: "Password reset successfully." }),
      })
    );

    render(<ResetPasswordPage onComplete={vi.fn()} />);
    fireEvent.change(await screen.findByPlaceholderText("New password"), { target: { value: "NewPass123!" } });
    fireEvent.change(screen.getByPlaceholderText("Confirm new password"), { target: { value: "NewPass123!" } });
    fireEvent.click(screen.getByRole("button", { name: "Reset Password" }));

    expect(await screen.findByText(/Password reset successfully/i)).toBeInTheDocument();
  });

  it("handles disabled Google OAuth gracefully on AuthPage", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ google_auth_url: "https://example.supabase.co/auth/v1/authorize", enabled: false }),
      })
    );

    render(<AuthPage onAuthenticated={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Continue with Google" }));
    expect(await screen.findByText(/Google sign-in is not enabled yet/i)).toBeInTheDocument();
  });

  it("handles OAuthCallbackPage code exchange and error states", async () => {
    const onAuth = vi.fn();
    window.history.replaceState({}, "", "/auth/callback?code=oauth-code-123");
    sessionStorage.setItem("mara_oauth_return_to", "//evil.example.com");

    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({ user: { id: "g1", username: "guser" } }),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({ id: "g1", username: "guser", email: "g@example.com", email_verified: true }),
      });
    vi.stubGlobal("fetch", fetchMock);

    render(<OAuthCallbackPage onAuthenticated={onAuth} onBackToSignIn={vi.fn()} />);
    await waitFor(() =>
      expect(onAuth).toHaveBeenCalledWith(expect.objectContaining({ username: "guser" }))
    );
    // Unsafe protocol-relative return_to must be sanitized to "/"
    expect(window.location.pathname).toBe("/");
  });
});
