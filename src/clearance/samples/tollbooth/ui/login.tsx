// Login form. Talks to api/routes.py over HTTP, so no import links them.
import { useState } from "react";

export function LoginForm() {
  const [user, setUser] = useState("");
  async function submit() {
    const res = await fetch("/api/login", { method: "POST", body: JSON.stringify({ user }) });
    return res.json();
  }
  return (
    <form onSubmit={submit}>
      <input value={user} onChange={(e) => setUser(e.target.value)} />
      <button type="submit">Sign in</button>
    </form>
  );
}
