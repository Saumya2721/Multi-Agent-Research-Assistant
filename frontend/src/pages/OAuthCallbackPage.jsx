import { useEffect, useRef, useState } from "react";
import { Loader2 } from "lucide-react";
import { exchangeGoogleCode, getMe } from "../lib/api.js";

function sanitizeReturnPath(raw) {
  if (!raw || typeof raw !== "string") return "/";
  if (raw.startsWith("/") && !raw.startsWith("//") && !raw.includes("://")) {
    return raw;
  }
  return "/";
}

export default function OAuthCallbackPage({ onAuthenticated, onBackToSignIn }) {
  const [error, setError] = useState(null);
  const hasRun = useRef(false);

  useEffect(() => {
    // Guard against React StrictMode double-invocation
    if (hasRun.current) return;
    hasRun.current = true;

    const handleCallback = async () => {
      const params = new URLSearchParams(window.location.search);
      const oauthError = params.get("error");
      const oauthErrorDesc = params.get("error_description");
      const code = params.get("code");

      if (oauthError) {
        const desc = oauthErrorDesc
          ? decodeURIComponent(oauthErrorDesc.replace(/\+/g, " "))
          : oauthError;
        setError(`Google sign-in was denied or failed: ${desc}`);
        return;
      }

      if (!code) {
        setError("No authorization code received. Please try signing in again.");
        return;
      }

      try {
        await exchangeGoogleCode(code);
        const profile = await getMe();
        let returnTo = "/";
        try {
          const saved = sessionStorage.getItem("mara_oauth_return_to");
          sessionStorage.removeItem("mara_oauth_return_to");
          returnTo = sanitizeReturnPath(saved);
        } catch {
          returnTo = "/";
        }
        window.history.replaceState({}, "", returnTo);
        onAuthenticated(profile);
      } catch (err) {
        setError(err.message || "Google sign-in failed. Please try again.");
      }
    };

    handleCallback();
  }, [onAuthenticated]);

  if (error) {
    return (
      <main className="main" style={{ maxWidth: 460, marginTop: 72 }}>
        <div className="card" style={{ textAlign: "center" }}>
          <h2 style={{ marginTop: 0 }}>Google Sign-In Failed</h2>
          <p style={{ color: "var(--muted)", fontSize: "0.9rem" }}>{error}</p>
          <button className="btn" onClick={onBackToSignIn}>
            Back to Sign In
          </button>
        </div>
      </main>
    );
  }

  return (
    <main className="main" style={{ maxWidth: 420, marginTop: 80 }}>
      <div className="card" style={{ display: "flex", alignItems: "center", gap: 10 }}>
        <Loader2 size={18} />
        <span>Completing Google sign-in...</span>
      </div>
    </main>
  );
}
