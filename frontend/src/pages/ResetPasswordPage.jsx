import { useEffect, useRef, useState } from "react";
import { exchangeCode, resetPassword } from "../lib/api.js";

function meetsPasswordPolicy(pw) {
  return (
    pw.length >= 8 &&
    /[a-z]/.test(pw) &&
    /[A-Z]/.test(pw) &&
    /\d/.test(pw) &&
    /[^a-zA-Z0-9]/.test(pw)
  );
}

export default function ResetPasswordPage({ onComplete }) {
  const [recoveryToken, setRecoveryToken] = useState("");
  const [usingCookie, setUsingCookie] = useState(false);
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [initializing, setInitializing] = useState(true);
  const [error, setError] = useState(null);
  const [success, setSuccess] = useState(null);
  const hasRun = useRef(false);

  useEffect(() => {
    if (hasRun.current) return;
    hasRun.current = true;

    const initRecovery = async () => {
      try {
        const hash = window.location.hash.startsWith("#") ? window.location.hash.slice(1) : "";
        const hashParams = new URLSearchParams(hash);
        const searchParams = new URLSearchParams(window.location.search);

        const directToken =
          hashParams.get("access_token") ||
          searchParams.get("access_token") ||
          searchParams.get("token") ||
          "";

        if (directToken) {
          setRecoveryToken(directToken);
          window.history.replaceState({}, "", "/auth/reset-password");
          return;
        }

        const code = searchParams.get("code");
        if (code) {
          await exchangeCode(code);
          setUsingCookie(true);
          window.history.replaceState({}, "", "/auth/reset-password");
          return;
        }

        setError("No recovery token found. Please re-open the link from your email or request a new reset.");
      } catch (err) {
        setError(err.message || "Invalid or expired recovery link.");
      } finally {
        setInitializing(false);
      }
    };

    initRecovery();
  }, []);

  async function handleSubmit(e) {
    e.preventDefault();
    setError(null);
    setSuccess(null);

    if (!recoveryToken && !usingCookie) {
      setError("Missing recovery token. Please request a new password reset email.");
      return;
    }
    if (!meetsPasswordPolicy(password)) {
      setError("Password must be at least 8 characters with uppercase, lowercase, a number, and a symbol.");
      return;
    }
    if (password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }

    setLoading(true);
    try {
      const res = await resetPassword(password, confirmPassword, recoveryToken || null);
      setSuccess(res.message || "Password reset successfully. Please sign in with your new password.");
      setRecoveryToken("");
      setPassword("");
      setConfirmPassword("");
    } catch (err) {
      setError(err.message || "Could not reset password.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="main" style={{ maxWidth: 460, marginTop: 72 }}>
      <div className="card">
        <h2 style={{ marginTop: 0 }}>Set New Password</h2>
        {initializing ? (
          <p style={{ color: "var(--muted)" }}>Verifying recovery link...</p>
        ) : success ? (
          <>
            <p style={{ color: "var(--success)", fontSize: "0.92rem" }}>{success}</p>
            <button className="btn" onClick={onComplete}>
              Back to Sign In
            </button>
          </>
        ) : (
          <form onSubmit={handleSubmit} style={{ display: "grid", gap: 12 }}>
            <input
              className="input"
              type="password"
              placeholder="New password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="new-password"
              required
            />
            <div style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
              At least 8 characters including uppercase, lowercase, a number, and a symbol.
            </div>
            <input
              className="input"
              type="password"
              placeholder="Confirm new password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              autoComplete="new-password"
              required
            />
            {error && <div style={{ color: "var(--danger)", fontSize: "0.85rem" }}>{error}</div>}
            <button className="btn" type="submit" disabled={loading || (!recoveryToken && !usingCookie)}>
              {loading ? "Updating..." : "Reset Password"}
            </button>
            <button type="button" className="btn btn-secondary" onClick={onComplete}>
              Back to Sign In
            </button>
          </form>
        )}
      </div>
    </main>
  );
}
