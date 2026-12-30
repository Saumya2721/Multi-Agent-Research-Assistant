import { useState } from "react";
import { BookCheck, Layers, MailCheck, ShieldCheck, Sparkles } from "lucide-react";
import { forgotPassword, getGoogleAuthUrl, resendVerification, signIn, signUp } from "../lib/api.js";

function meetsPasswordPolicy(pw) {
  return (
    pw.length >= 8 &&
    /[a-z]/.test(pw) &&
    /[A-Z]/.test(pw) &&
    /\d/.test(pw) &&
    /[^a-zA-Z0-9]/.test(pw)
  );
}

function passwordStrength(pw) {
  let score = 0;
  if (pw.length >= 8) score += 1;
  if (/[A-Z]/.test(pw) && /[a-z]/.test(pw)) score += 1;
  if (/\d/.test(pw)) score += 1;
  if (/[^a-zA-Z0-9]/.test(pw)) score += 1;
  if (score <= 1) return { score, label: "Weak", color: "var(--danger)" };
  if (score <= 2) return { score, label: "Fair", color: "var(--warn)" };
  return { score, label: "Strong", color: "var(--success)" };
}

export default function AuthPage({ onAuthenticated }) {
  const [mode, setMode] = useState("signin"); // "signin" | "signup" | "verify" | "forgot"
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [info, setInfo] = useState(null);
  const [showResend, setShowResend] = useState(false);

  const strength = passwordStrength(password);

  async function handleSubmit(e) {
    e.preventDefault();
    setError(null);
    setInfo(null);
    setShowResend(false);

    if (mode === "signup") {
      if (!/^[a-zA-Z0-9_]{3,24}$/.test(username.trim())) {
        setError("Username must be 3–24 characters (letters, numbers, underscore only).");
        return;
      }
      if (!meetsPasswordPolicy(password)) {
        setError("Password must be at least 8 characters and include uppercase, lowercase, a number, and a symbol.");
        return;
      }
      if (password !== confirmPassword) {
        setError("Passwords do not match.");
        return;
      }
    }

    setLoading(true);
    try {
      if (mode === "signup") {
        const res = await signUp({
          username: username.trim(),
          email: email.trim(),
          password,
          confirm_password: confirmPassword,
        });
        if (res.email_verification_required) {
          setInfo(res.message || "Check your inbox for a verification link before signing in.");
          setMode("verify");
        } else if (res.user) {
          onAuthenticated(res.user);
        }
      } else if (mode === "signin") {
        const res = await signIn({ email: email.trim(), password });
        if (res.user) {
          onAuthenticated(res.user);
        }
      } else if (mode === "forgot") {
        const res = await forgotPassword(email.trim());
        setInfo(res.message || "If an account exists, a password reset link has been sent.");
      }
    } catch (err) {
      const msg = err.message || "Authentication failed.";
      setError(msg);
      if (msg.toLowerCase().includes("verify your email")) {
        setShowResend(true);
      }
    } finally {
      setLoading(false);
    }
  }

  async function handleResend() {
    if (!email.trim()) return;
    setError(null);
    setLoading(true);
    try {
      const res = await resendVerification(email.trim());
      setInfo(res.message || "Verification email sent if an unverified account exists.");
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function handleGoogleLogin() {
    setError(null);
    setLoading(true);
    try {
      const data = await getGoogleAuthUrl(`${window.location.origin}/auth/callback`);
      if (!data.enabled) {
        setError("Google sign-in is not enabled yet. Use email/password or finish configuring Google OAuth in backend/.env and Supabase.");
        return;
      }
      try {
        const returnTo = window.location.pathname + window.location.search;
        if (returnTo.startsWith("/") && !returnTo.startsWith("/auth/")) {
          sessionStorage.setItem("mara_oauth_return_to", returnTo);
        }
      } catch {
        // ignore storage errors
      }
      window.location.assign(data.google_auth_url);
    } catch (err) {
      setError(err.message || "Could not start Google sign-in.");
    } finally {
      setLoading(false);
    }
  }

  if (mode === "verify") {
    return (
      <main className="main" style={{ maxWidth: 460, marginTop: 80 }}>
        <div className="card">
          <h2 style={{ marginTop: 0, display: "flex", alignItems: "center", gap: 8 }}>
            <MailCheck size={22} /> Verify your email
          </h2>
          <p style={{ color: "var(--muted)", fontSize: "0.92rem", lineHeight: 1.55 }}>
            {info || `We sent a verification link to ${email}. Click the link in your email, then sign in below.`}
          </p>
          {error && <div style={{ color: "var(--danger)", fontSize: "0.85rem", marginBottom: 10 }}>{error}</div>}
          <div style={{ display: "grid", gap: 10 }}>
            <button className="btn" onClick={() => { setMode("signin"); setPassword(""); }}>
              Go to Sign In
            </button>
            <button className="btn btn-secondary" onClick={handleResend} disabled={loading}>
              {loading ? "Sending..." : "Resend verification email"}
            </button>
          </div>
        </div>
      </main>
    );
  }

  return (
    <div className="auth-shell">
      <section className="auth-intro" aria-label="About Research Assistant">
        <div>
          <span className="nav-brand-eyebrow" style={{ marginBottom: 10 }}>
            Academic Workbench
          </span>
          <h1 style={{ margin: "0 0 12px", fontSize: "2.35rem", maxWidth: 440 }}>
            From open question to traceable literature review.
          </h1>
          <p style={{ margin: 0, color: "var(--muted)", fontSize: "0.98rem", maxWidth: 440, lineHeight: 1.65 }}>
            Retrieve peer-reviewed papers, inspect exact verified quotes and contradictions, and keep
            research threads grounded in your own evidence library.
          </p>
        </div>

        <ul className="auth-feature-list">
          <li>
            <BookCheck size={17} className="auth-feature-icon" aria-hidden="true" />
            <span><strong>Honest source coverage</strong> — clearly labels full text, partial extracts, and abstract-only papers.</span>
          </li>
          <li>
            <Layers size={17} className="auth-feature-icon" aria-hidden="true" />
            <span><strong>Adaptive reading levels</strong> — switch between Beginner, Intermediate, and Advanced views or Simplify any report.</span>
          </li>
          <li>
            <Sparkles size={17} className="auth-feature-icon" aria-hidden="true" />
            <span><strong>Persistent objectives &amp; chat</strong> — monitor evolving topics over time and ask multi-turn grounded follow-ups.</span>
          </li>
          <li>
            <ShieldCheck size={17} className="auth-feature-icon" aria-hidden="true" />
            <span><strong>Cookie-based sessions</strong> — HttpOnly JWT cookies with strict per-user isolation.</span>
          </li>
        </ul>
      </section>

      <main className="auth-form-pane">
        <div className="card" style={{ width: "100%", maxWidth: 420, marginBottom: 0 }}>
          <h2 style={{ marginTop: 0 }}>
            {mode === "signup"
              ? "Create Account"
              : mode === "forgot"
              ? "Reset Password"
              : "Sign In"}
          </h2>
          <p style={{ color: "var(--muted)", fontSize: "0.9rem" }}>
            {mode === "signup"
              ? "Register with a username, email, and password. We'll send a verification email."
              : mode === "forgot"
              ? "Enter your account email and we'll send a reset link."
              : "Sign in with your verified email and password."}
          </p>

          <form onSubmit={handleSubmit} style={{ display: "grid", gap: 12 }}>
            {mode === "signup" && (
              <input
                className="input"
                type="text"
                placeholder="Username (3–24 letters, numbers, _)"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                autoComplete="username"
                required
              />
            )}
            <input
              className="input"
              type="email"
              placeholder="Email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              autoComplete="email"
              required
            />
            {mode !== "forgot" && (
              <div>
                <input
                  className="input"
                  type="password"
                  placeholder="Password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  autoComplete={mode === "signup" ? "new-password" : "current-password"}
                  required
                />
                {mode === "signup" && password.length > 0 && (
                  <>
                    <div className="strength-bars" aria-hidden="true">
                      {[1, 2, 3, 4].map((n) => (
                        <span
                          key={n}
                          className="strength-bar"
                          style={{
                            background: n <= strength.score ? strength.color : "var(--border)",
                          }}
                        />
                      ))}
                    </div>
                    <div style={{ fontSize: "0.78rem", marginTop: 4, color: strength.color }}>
                      Strength: {strength.label}
                    </div>
                  </>
                )}
              </div>
            )}
            {mode === "signup" && (
              <input
                className="input"
                type="password"
                placeholder="Confirm password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                autoComplete="new-password"
                required
              />
            )}

            {error && <div style={{ color: "var(--danger)", fontSize: "0.85rem" }}>{error}</div>}
            {info && <div style={{ color: "var(--success)", fontSize: "0.85rem" }}>{info}</div>}

            <button className="btn" type="submit" disabled={loading} style={{ justifyContent: "center" }}>
              {loading
                ? "Please wait..."
                : mode === "signup"
                ? "Create Account"
                : mode === "forgot"
                ? "Send Reset Link"
                : "Sign In"}
            </button>
          </form>

          {(mode === "signin" || mode === "signup") && (
            <button
              type="button"
              className="btn btn-secondary"
              style={{ marginTop: 10, width: "100%", justifyContent: "center" }}
              onClick={handleGoogleLogin}
              disabled={loading}
            >
              Continue with Google
            </button>
          )}

          {showResend && (
            <button
              className="btn btn-secondary"
              style={{ marginTop: 10, width: "100%", justifyContent: "center" }}
              onClick={handleResend}
              disabled={loading}
            >
              Resend verification email
            </button>
          )}

          <div style={{ display: "grid", gap: 8, marginTop: 14 }}>
            {mode === "signin" && (
              <button
                className="btn btn-secondary"
                style={{ width: "100%", justifyContent: "center" }}
                onClick={() => { setMode("forgot"); setError(null); setInfo(null); }}
              >
                Forgot password?
              </button>
            )}
            <button
              className="btn btn-secondary"
              style={{ width: "100%", justifyContent: "center" }}
              onClick={() => {
                setMode(mode === "signup" ? "signin" : "signup");
                setError(null);
                setInfo(null);
                setShowResend(false);
              }}
            >
              {mode === "signup" ? "Already have an account? Sign in" : "Need an account? Sign up"}
            </button>
          </div>
        </div>
      </main>
    </div>
  );
}
