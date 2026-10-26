# Frontend E2E suite

Playwright tests that drive the **real** React app — real routes, real
components, real services — with the API answered from a stub table instead of
a server.

## Running them

```bash
cd frontend
npm ci
npx playwright install chromium   # once per machine
npm run test:e2e                  # all projects
npm run test:e2e -- --project=desktop
npm run test:e2e -- e2e/talk-to-ally.spec.js
npm run test:e2e:ui               # watch them run
```

The config starts the Vite dev server itself on port 5186 (`E2E_PORT` to
change it) and shuts it down afterwards. Nothing else needs to be running: no
backend, no database.

In a sandbox that ships its own Chromium and cannot run `playwright install`,
point the runner at it:

```bash
PLAYWRIGHT_CHROMIUM_PATH=/opt/pw-browsers/chromium npm run test:e2e
```

## What a green run proves, and what it does not

Every request to `/api/v1/**` is intercepted and answered from
`e2e/fixtures/api.js`. **No backend is started and no database is touched.**

These tests prove the half unit tests cannot reach:

- the journey state the server returns lands a founder on the right screen
  (`login-routing.spec.js`)
- the workspace shell renders, every section stays reachable, and nothing is
  fabricated for a founder who has answered nothing (`workspace.spec.js`)
- Resume Diagnosis appears in exactly the state that has something to resume,
  with the real answered count (`resume-diagnosis.spec.js`)
- the frontend's conversation **call pattern**: nothing created on mount,
  reload or navigation; one create on the first send; none on the second
  (`talk-to-ally.spec.js`)

They prove nothing about server-side behaviour. That an answer is stored, that
a session resumes from the database, that exactly one conversation *row* exists
afterwards, that one founder cannot read another's — all of that lives in
`backend/tests/`, which runs against a real PostgreSQL in Backend CI. A pass
here is not evidence about any of it.

## Why they are not in pull-request CI

`Frontend CI` (`.github/workflows/frontend-ci.yml`) gates on `npm test`,
`npm run lint` and `npm run build` — seconds, no browser. This suite boots a
dev server and a browser per test and takes minutes, and adding it to the gate
means caching a browser download in CI and accepting the flake budget that
comes with real-browser tests. That is a deliberate trade to make on purpose,
not to inherit by accident. Run them locally before changing routing, the
workspace shell or the chat composer.

## Conventions

- One table per journey state in `fixtures/api.js`; add an endpoint there
  rather than stubbing it inside a test, so a missing endpoint shows up as a
  visibly broken page instead of a test that passes for the wrong reason.
- A path mapped to `null` is answered **404 on purpose** — that is how "no
  diagnosis session exists" is expressed, and the app's handling of it is under
  test. An unlisted path is answered `{}` so an endpoint a test does not care
  about cannot push the app into an error state.
- Prefer web-first assertions (`expect(locator).toBeVisible()`,
  `toHaveURL`, `expect.poll`) over `waitForTimeout`. They retry until the
  condition holds, which is both faster and not a guess about how slow the
  machine is.
- A test meaningful at one viewport declares that with `test.skip`, rather than
  weakening its assertion so it holds at both.
