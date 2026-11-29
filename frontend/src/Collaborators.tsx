import React, { useEffect, useRef, useState } from "react";
import { api, Project } from "./model";

type Member = {
  id: string;
  email: string;
  display_name: string;
  role: "editor" | "viewer";
  status: "active" | "pending";
};

type MemberList = {
  owner: { id: string; display_name: string; email: string };
  members: Member[];
  can_manage: boolean;
};

export function Collaborators({
  project,
  close,
  report,
}: {
  project: Project;
  close: () => void;
  report: (message: string) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [data, setData] = useState<MemberList | null>(null);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<"editor" | "viewer">("editor");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function load() {
    setData(await api<MemberList>(`/api/projects/${project.id}/members`));
  }

  useEffect(() => {
    dialog.current?.showModal();
    load().catch((reason) => setError((reason as Error).message));
  }, [project.id]);

  async function invite(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const result = await api<Member & { email_sent: boolean }>(
        `/api/projects/${project.id}/members`, "POST", { email, role },
      );
      await load();
      setEmail("");
      const outcome = result.status === "active"
        ? `${result.display_name || result.email} can now open this project.`
        : `Invitation saved for ${result.email}. It will attach when that email registers.`;
      report(outcome + (result.email_sent ? " Invitation email sent." : " Email delivery is not configured, so share the studio sign-in address directly."));
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return <dialog ref={dialog} onCancel={close} className="collaboration-dialog" aria-labelledby="collaboration-title">
    <div className="modal-head">
      <div><span className="eyebrow">PROJECT ACCESS</span><h2 id="collaboration-title">Collaborate on {project.title}</h2></div>
      <button type="button" onClick={close} aria-label="Close">×</button>
    </div>
    <p className="collaboration-intro">Editors can change scenes, direction, takes, approvals, and mixes. Viewers can inspect and play the project but cannot save changes.</p>
    {data ? <>
      <div className="member-row owner-row">
        <span className="member-avatar">{data.owner.display_name.slice(0, 1).toUpperCase()}</span>
        <span><b>{data.owner.display_name}</b><small>{data.owner.email}</small></span>
        <em>Owner</em>
      </div>
      <div className="member-list">
        {data.members.map((member) => <div className="member-row" key={member.id}>
          <span className="member-avatar">{(member.display_name || member.email).slice(0, 1).toUpperCase()}</span>
          <span><b>{member.display_name || member.email}</b><small>{member.display_name ? member.email : "Invitation pending"}</small></span>
          {data.can_manage ? <select aria-label={`Role for ${member.email}`} value={member.role} onChange={async (event) => {
            const next = event.target.value as "editor" | "viewer";
            try { await api(`/api/projects/${project.id}/members/${member.id}`, "PUT", { role: next }); await load(); report("Collaborator role updated."); }
            catch (reason) { setError((reason as Error).message); }
          }}><option value="editor">Editor</option><option value="viewer">Viewer</option></select> : <em>{member.role}</em>}
          {data.can_manage && <button className="member-remove" type="button" aria-label={`Remove ${member.email}`} onClick={async () => {
            if (!confirm(`Remove access for ${member.email}?`)) return;
            try { await api(`/api/projects/${project.id}/members/${member.id}`, "DELETE"); await load(); report("Project access removed."); }
            catch (reason) { setError((reason as Error).message); }
          }}>Remove</button>}
        </div>)}
        {!data.members.length && <p className="empty-hint">Only you can access this project right now.</p>}
      </div>
      {data.can_manage && <form className="invite-form" onSubmit={invite}>
        <h3>Invite another person</h3>
        <p>They can sign in now, or register later using this exact email address.</p>
        <div><label>Email<input type="email" required maxLength={254} value={email} onChange={(event) => setEmail(event.target.value)} placeholder="collaborator@example.com" /></label><label>Access<select value={role} onChange={(event) => setRole(event.target.value as typeof role)}><option value="editor">Editor</option><option value="viewer">Viewer</option></select></label><button className="primary" disabled={busy}>{busy ? "Inviting…" : "Invite"}</button></div>
      </form>}
    </> : !error && <p>Loading project access…</p>}
    {error && <p role="alert" className="warning">{error}</p>}
  </dialog>;
}
