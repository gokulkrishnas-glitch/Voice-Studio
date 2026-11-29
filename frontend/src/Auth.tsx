import React, { FormEvent, useState } from "react";
import { api, AuthSession, setCsrf } from "./model";

export function BrandMark() {
  return <span className="mark" aria-hidden="true">{[12, 21, 29, 18, 10].map((n, i) => <i key={i} style={{ height: n }} />)}</span>;
}

type View = "login" | "register" | "recover";

export function Auth({ ready }: { ready: (session: AuthSession) => void }) {
  const [view, setView] = useState<View>("login");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [recovery, setRecovery] = useState("");
  const [pending, setPending] = useState<AuthSession | null>(null);
  const [show, setShow] = useState(false);
  const [resetSent, setResetSent] = useState("");

  function switchTo(next: View) {
    setView(next); setError(""); setRecovery(""); setPending(null); setResetSent("");
  }
  async function requestReset() {
    const email = (document.querySelector('input[name="email"]') as HTMLInputElement | null)?.value;
    if (!email) { setError("Enter your email address first."); return; }
    setBusy(true); setError("");
    try {
      const result = await api<{ message: string }>("/api/auth/request-password-reset", "POST", { email });
      setResetSent(result.message);
    } catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault(); setBusy(true); setError("");
    const form = new FormData(e.currentTarget);
    const values = {
      name: String(form.get("name") ?? ""),
      email: String(form.get("email") ?? ""),
      password: String(form.get("password") ?? ""),
      confirm: String(form.get("confirm") ?? ""),
      recovery: String(form.get("recovery") ?? ""),
      remember: form.get("remember"),
    };
    if (view !== "login" && values.password !== values.confirm) {
      setError("The passwords do not match."); setBusy(false); return;
    }
    try {
      const payload = view === "register"
        ? { display_name: values.name, email: values.email, password: values.password }
        : view === "recover"
          ? { email: values.email, recovery_code: values.recovery, new_password: values.password }
          : { email: values.email, password: values.password, remember: values.remember === "on" };
      const result = await api<AuthSession>(`/api/auth/${view === "register" ? "register" : view === "recover" ? "recover" : "login"}`, "POST", payload);
      setCsrf(result.csrf);
      if (result.recovery_code) { setRecovery(result.recovery_code); setPending(result); }
      else ready(result);
    } catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }
  if (recovery && pending) return (
    <AuthFrame>
      <section className="auth-card recovery-card">
        <span className="success-icon">✓</span>
        <p className="eyebrow">ACCOUNT SECURED</p>
        <h1>Save your recovery code</h1>
        <p>This one-time code is the only way to reset your password without email access. Store it somewhere private.</p>
        <code className="recovery-code">{recovery}</code>
        <button className="copy-button" onClick={() => navigator.clipboard.writeText(recovery)}>Copy recovery code</button>
        <button className="auth-primary" onClick={() => ready(pending)}>I’ve saved it — open the studio</button>
      </section>
    </AuthFrame>
  );
  return (
    <AuthFrame>
      <section className="auth-card">
        <p className="eyebrow">VOICE DIRECTION WORKSPACE</p>
        <h1>{view === "login" ? "Welcome back" : view === "register" ? "Create your studio" : "Recover your account"}</h1>
        <p className="auth-subtitle">{view === "login" ? "Sign in to continue directing performances." : view === "register" ? "Your scenes, takes and voice files stay inside your private workspace." : "Request a six-digit reset code, then choose a new password."}</p>
        <form className="auth-form" onSubmit={submit}>
          {view === "register" && <label>Full name<input name="name" autoComplete="name" autoFocus required minLength={2} maxLength={80} placeholder="Maya Chen" /></label>}
          <label>Email address<input name="email" type="email" autoComplete="email" autoFocus={view !== "register"} required placeholder="you@studio.com" /></label>
          {view === "recover" && <><label>Six-digit reset code<input name="recovery" inputMode="numeric" autoComplete="one-time-code" required placeholder="123456" /></label><button type="button" className="send-code" disabled={busy} onClick={requestReset}>Email me a reset code</button>{resetSent && <p className="auth-notice" role="status">{resetSent}</p>}</>}
          <label>{view === "recover" ? "New password" : "Password"}<span className="password-field"><input name="password" type={show ? "text" : "password"} autoComplete={view === "login" ? "current-password" : "new-password"} required minLength={view === "login" ? 1 : 12} placeholder={view === "login" ? "Your password" : "At least 12 characters"} /><button type="button" onClick={() => setShow(!show)}>{show ? "Hide" : "Show"}</button></span></label>
          {view !== "login" && <label>Confirm password<input name="confirm" type={show ? "text" : "password"} autoComplete="new-password" required minLength={12} placeholder="Repeat your password" /></label>}
          {view === "login" && <div className="auth-options"><label className="check"><input name="remember" type="checkbox" />Keep me signed in</label><button type="button" className="text-button" onClick={() => switchTo("recover")}>Forgot password?</button></div>}
          {error && <p className="auth-error" role="alert">{error}</p>}
          <button className="auth-primary" disabled={busy}>{busy ? "Please wait…" : view === "login" ? "Sign in" : view === "register" ? "Create account" : "Reset password"}</button>
        </form>
        <p className="auth-switch">{view === "login" ? "New to Voice Studio?" : "Already have an account?"} <button className="text-button" onClick={() => switchTo(view === "login" ? "register" : "login")}>{view === "login" ? "Create one" : "Sign in"}</button></p>
      </section>
    </AuthFrame>
  );
}

function AuthFrame({ children }: { children: React.ReactNode }) {
  return <main className="auth-page"><section className="auth-story"><div className="auth-brand"><BrandMark /> Voice Studio</div><div><p className="eyebrow">CRAFT THE PERFORMANCE</p><h2>Every line deserves to feel alive.</h2><p>Direct, compare and refine expressive voice performances in one focused workspace.</p><div className="auth-proof"><span>✓</span> Private project workspaces</div><div className="auth-proof"><span>✓</span> Human review before approval</div><div className="auth-proof"><span>✓</span> Precise phrase-level corrections</div></div><small>Voice Direction Studio</small></section><section className="auth-panel">{children}</section></main>;
}
