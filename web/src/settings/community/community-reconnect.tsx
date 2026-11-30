import { useEffect, useId, useState } from "react";
import { cancelCommunityReconnect, completeCommunityReconnect, startCommunityReconnect,
  type CommunityConnection, type CommunityRequest } from "../../api/api-community";
import { ModalDialog } from "../../ui/ModalDialog";
import { handoffState } from "./community-state";

function authorizationLink(value?: string, serviceUrl?: string): string | null {
  if (!value || !serviceUrl) return null;
  try {
    const url = new URL(value);
    return url.protocol === "https:" && url.origin === serviceUrl && url.pathname === "/v1/discord/start"
      && !url.username && !url.password && !url.hash ? url.href : null;
  } catch {
    return null;
  }
}

/** Explicitly prepare and activate a fresh Community connection for this Editarr account. */
export function CommunityReconnect({ connection, busy, allowed, run }: {
  connection: CommunityConnection | null;
  busy: boolean;
  allowed: boolean;
  run: (operation: (options?: CommunityRequest) => Promise<CommunityConnection>, verified?: boolean | "refresh") => Promise<void>;
}) {
  const [reference, setReference] = useState("");
  const [confirmation, setConfirmation] = useState<{ kind: "start" } | { kind: "complete"; stateId: string } | null>(null);
  const sectionId = useId();
  const dialogId = useId();
  const pending = connection?.pendingReconnect;
  const freshStateId = handoffState(reference, connection?.serviceUrl);
  const link = pending ? authorizationLink(connection?.authorizationUrl, connection?.serviceUrl) : null;
  const mayAuthorize = Boolean(pending && (!pending.stateId || pending.canReauthorize || link));

  useEffect(() => {
    setReference("");
    setConfirmation(null);
  }, [pending?.keyId, pending?.stateId, allowed]);

  return <section className="community-settings" aria-labelledby={sectionId} aria-busy={busy}>
    <h2 id={sectionId}>Reconnect Community</h2>
    {pending ? <>
      <p role="status">A new Community connection is awaiting confirmation.</p>
      {allowed && <>
        {pending.stateId && <p>Saved Discord reference: <code>{pending.stateId}</code></p>}
        {mayAuthorize && <>
          <p className="muted-copy">Sign in with your original Discord account to reuse its contributor record when available.</p>
          {link ? <p><a className="community-authorize-link" href={link} target="_blank" rel="noopener noreferrer" referrerPolicy="no-referrer">Authorize reconnect with Discord</a></p>
            : <div className="button-row"><button type="button" className="btn-secondary" disabled={busy} onClick={() => void run(startCommunityReconnect)}>Resume Discord authorization</button></div>}
          <label className="field"><span>Discord reconnection URL or reference</span><input value={reference}
            onChange={(event) => setReference(handoffState(event.target.value, connection?.serviceUrl) ?? event.target.value)}
            autoComplete="off" spellCheck={false} disabled={busy} /></label>
          {reference && !freshStateId && <p role="status" className="muted-copy">Enter a 64-character reference or a confirmation URL from this Community service.</p>}
        </>}
        <div className="button-row">
          {mayAuthorize && <button type="button" className="btn-primary" disabled={busy || !freshStateId || freshStateId === pending.stateId}
            onClick={() => { if (freshStateId) setConfirmation({ kind: "complete", stateId: freshStateId }); }}>Review reconnection</button>}
          {pending.stateId && <button type="button" className={mayAuthorize ? "btn-secondary" : "btn-primary"} disabled={busy}
            onClick={() => { if (pending.stateId) setConfirmation({ kind: "complete", stateId: pending.stateId }); }}>Retry reconnection</button>}
          {!pending.stateId && <button type="button" className="btn-secondary" disabled={busy} onClick={() => void run(cancelCommunityReconnect, "refresh")}>Cancel reconnection</button>}
        </div>
      </>}
    </> : <>
      <p className="muted-copy">Register a fresh Community installation when your existing connection cannot be recovered. Your scans and reviews stay on this Editarr installation.</p>
      <div className="button-row"><button type="button" className="btn-secondary" disabled={busy} onClick={() => setConfirmation({ kind: "start" })}>Reconnect with Discord</button></div>
    </>}
    {allowed && confirmation && <ModalDialog labelledBy={dialogId} className="confirmation-dialog community-confirmation" onClose={() => setConfirmation(null)}>
      <h2 id={dialogId}>{confirmation.kind === "start" ? "Prepare a fresh Community connection?" : "Activate this Community connection?"}</h2>
      {confirmation.kind === "start" ? <p>Editarr will prepare a new installation ID and signing key. It keeps your existing connection until you complete Discord authorization and confirm the new connection here.</p>
        : <><p>Confirm that you authorized the intended Discord account. The Community service may return a different contributor. Existing shares retain their original attribution.</p>
          <dl className="community-identity"><div><dt>New installation</dt><dd><code>{pending?.installationId}</code></dd></div><div><dt>New signing key</dt><dd><code>{pending?.keyId}</code></dd></div></dl></>}
      <div className="button-row">
        <button type="button" className="btn-secondary" disabled={busy} onClick={() => setConfirmation(null)}>Back</button>
        <button type="button" className="btn-primary" disabled={busy} onClick={() => {
          setConfirmation(null);
          if (confirmation.kind === "start") void run(startCommunityReconnect);
          else void run((options) => completeCommunityReconnect(confirmation.stateId, options), true);
        }}>{confirmation.kind === "start" ? "Prepare reconnection" : "Confirm reconnection"}</button>
      </div>
    </ModalDialog>}
  </section>;
}
