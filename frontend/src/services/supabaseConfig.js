/**
 * Auth configuration — provider-agnostic exports consumed by App.jsx, Login.jsx
 * and auth.js. Previously backed by Supabase; now backed by Amazon Cognito.
 * Export names are intentionally unchanged so no other file needs updating.
 */

// The pool ID is not needed client-side: SignUp / InitiateAuth / ForgotPassword
// are all addressed by ClientId alone. It stays in .env.example because the
// backend verifies the token issuer against it.
const COGNITO_REGION    = import.meta.env.VITE_COGNITO_REGION;
const COGNITO_CLIENT_ID = import.meta.env.VITE_COGNITO_CLIENT_ID;

/** True when real Cognito credentials are present. */
export const supabaseEnvPresent = Boolean(
  COGNITO_REGION && COGNITO_CLIENT_ID
);

/**
 * Local-development stand-in for the whole email-code flow, so sign-in can be
 * clicked through with no Cognito project and no backend. services/auth.js
 * answers every call itself: no email is sent, the "code" is DEV_MOCK_CODE,
 * and the session is a placeholder token that satisfies the route guards.
 */
export const devMockAuth = import.meta.env.DEV && import.meta.env.VITE_DEV_MOCK_OTP === '1';
export const DEV_MOCK_CODE = '00000000';

/** Where founders without access are sent — the waitlist site. */
export const WAITLIST_URL = import.meta.env.VITE_WAITLIST_URL || 'https://www.goxlally.ai';

export const supabaseConfigured = supabaseEnvPresent || devMockAuth;

if (!supabaseConfigured) {
  // eslint-disable-next-line no-console
  console.warn(
    'VITE_COGNITO_REGION / VITE_COGNITO_CLIENT_ID are not set — sign-in is disabled.'
  );
}

if (devMockAuth) {
  // eslint-disable-next-line no-console
  console.warn(
    `VITE_DEV_MOCK_OTP=1 — sign-in is MOCKED. No email is sent; the code is ${DEV_MOCK_CODE}.`
  );
}
