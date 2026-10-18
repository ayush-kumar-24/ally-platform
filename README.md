# Ally Platform

**Ally** is an AI co-founder coach. Where most tools diagnose a *business*, Ally
diagnoses the **founder** first, then the business, then finds the root cause
sitting at their intersection — the Founder DNA Platform.

A guided flow walks a founder through:

1. **Founder DNA** — decision patterns, working style, blind spots
2. **Business DNA** — scored across 6 dimensions (Revenue & Growth, Product &
   Strategy, Team & Culture, Operations & Execution, Fundraising & Finance,
   Market & Positioning)
3. **Root Cause** — where founder-level patterns and business metrics intersect
4. **Clarity Report** — a scored diagnosis with a single Clarity Score
5. **Action Plan** — concrete next steps, plus optional 1:1 coaching calls

After onboarding, the founder lands in an ongoing dashboard: chat with Ally,
track a Clarity Score over time, review AI-detected patterns/insights, manage
daily goals, and book discovery calls with a human coach. Plans range from
Free to Max, gated by diagnosis volume, team seats, and coaching access.

Stack: FastAPI + SQLAlchemy on PostgreSQL (backend), Vite + React 19 +
Tailwind (frontend). In production the backend runs in Docker on an AWS EC2
server (ap-south-1) behind WAF and a load balancer, with the database on AWS
RDS; Supabase Auth handles sign-in. See `backend/DEPLOY_AWS.md`.

## Structure

```
backend/    FastAPI + SQLAlchemy + Alembic API — see backend/README.md
frontend/   Vite + React 19 + Tailwind + react-router — see frontend/README.md
```

## Quick start

Backend:

```bash
cd backend
cp .env.example .env          # fill in DATABASE_URL and SECRET_KEY
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Frontend:

```bash
cd frontend
npm install
npm run dev
```

## Launch day

Going live is a state the team sets from the Admin Panel, not a deploy. Ally
ships **open** — the gate does nothing until somebody arms it — and the whole
sequence lives at `/admin/launch` (Super Admin only):

1. **Arm the gate.** Every visitor now sees the holding screen. Sign-in and the
   whole app are behind it; `/admin` is not, so the panel stays reachable.
2. **Start the countdown.** One clock, computed on the server, so every browser
   in the room counts down together instead of drifting apart on its own wall
   clock. Ten seconds by default, 3–300 configurable.
3. **Abort** if something is wrong. That window is the reason the countdown
   exists — the launch button is refused until it reaches zero.
4. **Launch.** The platform opens to everyone, immediately.

5. **Close it again** — while any of the allowance remains, `Reset` takes the
   platform back behind an armed gate so the whole thing can be rehearsed.

The platform may be launched **three times in its lifetime** — two rehearsals
and the real one. `Reset` is the only way out of `launched`; arm, countdown and
abort all refuse from there, so reopening a live platform is never a side
effect of pressing something adjacent. Once the allowance is spent, `Reset` is
refused and the last launch is final.

That budget is the safety property, not a limitation to work around. An
un-launch with no limit is a toggle, and a toggle eventually gets pressed on a
platform full of founders mid-diagnosis. Raising the ceiling means changing
`launch_state.max_launches` in the database on purpose — deliberately not an
admin button.

Pressing launch twice while already launched returns the launch in effect and
does **not** spend a second. Every press is written to the admin audit trail
with who pressed it and from where.

If the launch state cannot be read at all — the migration has not run, the
database is unreachable — the gate **fails open** and the platform serves
normally. See `backend/app/launch/` for why that direction, and not the other.

See [backend/README.md](backend/README.md) and [frontend/README.md](frontend/README.md) for details on auth, database migrations, and project layout.
