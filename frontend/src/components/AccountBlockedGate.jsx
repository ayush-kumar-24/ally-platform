import { useEffect, useState } from 'react';
import Modal from './Modal';
import { onAccountBlocked } from '../services/api';
import { logout } from '../services/auth';

/**
 * Explains a suspended, banned or erased account, instead of letting it look
 * like a broken app.
 *
 * WHY THIS EXISTS. `require_account_access` runs on every authenticated route
 * and raises `AccountSuspendedError` / `AccountErasedError` -- both 403,
 * deliberately, because a fresh token fixes neither. Nothing in the frontend
 * read either one. A founder suspended from the admin panel mid-session
 * therefore got a bare 403 on whatever they touched next, and every page
 * showed its own "couldn't reach the server", which reads as a network
 * glitch. The product appeared broken rather than closed, and they had no way
 * to find out which.
 *
 * This is the sibling of DeletionPendingGate, and the difference between them
 * is the point. A pending deletion is the founder's own decision, reversible,
 * so that gate offers the undo. A suspension is OURS, and nothing the founder
 * can click will lift it -- so this offers the truth and a way out of the
 * session, and never a button that pretends to help.
 *
 * DRIVEN BY THE 403 ITSELF, not by a status poll on mount. Suspension happens
 * while someone is using the app -- that is the whole scenario -- so a check
 * that only ran at mount would miss exactly the case this is for, and would
 * also cost every founder a request to ask a question that is answered for
 * free by the next refusal.
 *
 * THE MESSAGE COMES FROM THE SERVER. "This account no longer has access" and
 * "This account has been deleted" are written on the backend beside the rules
 * that raise them (app/core/auth/base.py), and an erased account is a
 * different sentence from a suspended one. Restating them here would mean two
 * copies to keep true, and a founder being told the wrong one.
 */
export default function AccountBlockedGate() {
  const [message, setMessage] = useState(null);
  const [signingOut, setSigningOut] = useState(false);

  useEffect(() => {
    onAccountBlocked((error) => {
      // First refusal wins. A blocked account 403s every in-flight request at
      // once -- a dashboard load is a dozen of them -- and re-setting state
      // per rejection would re-render the modal a dozen times for one event.
      setMessage((current) => current ?? (error?.detail || 'This account no longer has access.'));
    });
  }, []);

  const signOut = async () => {
    if (signingOut) return;
    setSigningOut(true);
    try {
      await logout();
    } finally {
      /* A full load, not an SPA navigate: it drops every cache this tab is
         holding along with the session. logout() clears the founder-scoped
         ones by hand (services/founderScope.js), and this makes sure nothing
         added later and forgotten there can outlive a blocked session. */
      window.location.href = '/guided/login';
    }
  };

  if (!message) return null;

  return (
    // dismissible={false}, like DeletionPendingGate: every authenticated route
    // is already refusing this founder, so letting them close it would just
    // return them to the silent-403 state this exists to end.
    <Modal open onClose={() => {}} title="This account can't be used right now" dismissible={false}>
      <p className="modal-sub">{message}</p>
      <p className="modal-sub">
        Nothing you can do from here will change this, so we have not left you a
        button that pretends otherwise. If you think it is a mistake, email{' '}
        <a href="mailto:info@goxl.in">info@goxl.in</a> and a person will look at
        your account.
      </p>
      <div className="modal-actions">
        <button className="btn btn-em" type="button" onClick={signOut} disabled={signingOut}>
          {signingOut ? 'Signing out…' : 'Sign out'}
        </button>
      </div>
    </Modal>
  );
}
