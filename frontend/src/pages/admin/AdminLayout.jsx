/**
 * Admin shell — nav + the signed-in admin's identity.
 *
 * Nav links are filtered by capability so staff aren't shown pages that would only
 * 403. That is presentation only: the backend authorizes every request regardless
 * of what this renders.
 */

import { useEffect, useState } from 'react';
import { NavLink, Outlet } from 'react-router-dom';
import { getMe } from '../../services/admin';
import { ErrorState, Loading } from './AdminUI';

const LINKS = [
  { to: '/admin', label: 'Dashboard', end: true, capability: 'view_users' },
  { to: '/admin/users', label: 'Users', capability: 'view_users' },
  { to: '/admin/usage', label: 'Usage', capability: 'view_users' },
  // Separate from Usage on purpose: that page is what FOUNDERS consumed, this
  // is what the MODEL costs us and where it goes. Same capability -- anyone who
  // can see usage can see the bill behind it.
  { to: '/admin/ai-spend', label: 'AI spend', capability: 'view_users' },
  // Support sees this too -- answering a call request is a scheduling decision
  // about the team's own diary, not account administration.
  { to: '/admin/calls', label: 'Calls', capability: 'manage_discovery_calls' },
  // view_users, not manage_waitlist: Support is the team who gets asked "did my
  // registration go through?", and they can answer that from the queue without
  // being able to let anyone in. The Approve button is what checks the stronger
  // capability -- see AdminWaitlist.
  { to: '/admin/waitlist', label: 'Waitlist', capability: 'view_users' },
  // view_users, not manage_privacy_requests: seeing the queue is the same
  // tier as seeing users, and hiding it from people who can read it but
  // not action it is how a request sits unnoticed for a month.
  { to: '/admin/privacy', label: 'Privacy', capability: 'view_users' },
  { to: '/admin/feedback', label: 'Feedback', capability: 'view_users' },
  // view_users, not modify_subscription: support is asked how many of a
  // capped code are left, and can answer without being able to mint one.
  { to: '/admin/coupons', label: 'Coupons', capability: 'view_users' },
  { to: '/admin/audit', label: 'Audit Log', capability: 'view_audit' },
  { to: '/admin/system', label: 'System', capability: 'view_users' },
  // view_users, not system_settings: on the day, the whole team wants the
  // countdown on a screen. Only the launch buttons check the stronger
  // capability -- see AdminLaunch -- and the backend refuses everyone else
  // regardless of what this renders.
  { to: '/admin/launch', label: 'Launch', capability: 'view_users' },
];

export default function AdminLayout() {
  const [me, setMe] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);

  const load = () => {
    setLoading(true);
    setError(null);
    getMe()
      .then(setMe)
      .catch(setError)
      .finally(() => setLoading(false));
  };

  useEffect(load, []);

  /* The loading and error branches returned a bare <div>, so on those states —
     which is what anyone without admin access, or anyone hitting a backend
     outage, actually sees — the page had no main landmark and no h1 for the
     skip link or a landmark menu to target. */
  if (loading) {
    return (
      <div className="adm">
        <main id="main-content" tabIndex={-1} className="adm-main">
          <h1 className="sr-only">Ally Admin</h1>
          <Loading label="Checking admin access…" />
        </main>
      </div>
    );
  }
  if (error) {
    // A non-admin lands here. Say so plainly rather than rendering an empty shell.
    return (
      <div className="adm">
        <main id="main-content" tabIndex={-1} className="adm-main">
          <h1 className="sr-only">Ally Admin</h1>
          <ErrorState error={error} onRetry={load} />
        </main>
      </div>
    );
  }

  const visible = LINKS.filter(l => me?.capabilities?.includes(l.capability));

  return (
    <div className="adm">
      <header className="adm-topbar">
        <h1 className="adm-brand">Ally Admin</h1>
        <span className="adm-badge">Internal</span>
        <nav className="adm-nav">
          {visible.map(l => (
            <NavLink key={l.to} to={l.to} end={l.end}
                     className={({ isActive }) => (isActive ? 'active' : '')}>
              {l.label}
            </NavLink>
          ))}
        </nav>
        <span className="adm-whoami">
          {me.email} · {me.role.replace('_', ' ')}
          {/* Which build is on screen. Admin-only and deliberately plain: it
              answers "is my change live?" in a glance, which is the question
              that cost us the first ten minutes of yesterday's 404.
              `title` carries the build time -- on the hover rather than on the
              bar, because the commit is what someone checks and the timestamp
              is what they check second. */}
          {__BUILD_SHA__ && (
            <span className="adm-build" title={`Built ${__BUILD_TIME__}`}>
              {' · build '}{__BUILD_SHA__}
            </span>
          )}
        </span>
      </header>
      <main id="main-content" tabIndex={-1} className="adm-main">
        <Outlet context={{ me }} />
      </main>
    </div>
  );
}
