/**
 * services/auth.js — email + OTP + password sign-in via Amazon Cognito.
 *
 * Two paths in, both ending at the same place:
 *
 *   New founder / forgot password  (OTP path)
 *     1. sendEmailOtp(email)
 *          new user    → signUp (Cognito sends verification code to email)
 *          existing    → forgotPassword (Cognito sends reset code to email)
 *     2. verifyOtpAndSetPassword(email, code, password, fullName)
 *          new user    → confirmSignUp → signIn (tempPw) → changePassword + updateAttributes
 *          existing    → confirmForgotPassword → signIn (newPw) → [updateAttributes]
 *          Both paths end at POST /auth/session → OUR tokens
 *
 *   Returning founder
 *     signInWithPassword(email, password) → initiateAuth → POST /auth/session
 *
 * The backend's CognitoAuthProvider (AUTH_PROVIDER=cognito) verifies the
 * Cognito ID token. Nothing about Cognito matters beyond that exchange.
 */

import { clearTokens, post, setTokens } from './api';
import { setPresenceHint } from './presenceHint';
import { refreshPlanName } from '../hooks/usePlanName';
import { DEV_MOCK_CODE, devMockAuth, supabaseConfigured } from './supabaseConfig';
import { isChunkLoadError, loadChunk } from '../utils/loadChunk';

import {
  ChangePasswordCommand,
  ConfirmForgotPasswordCommand,
  ConfirmSignUpCommand,
  ForgotPasswordCommand,
  InitiateAuthCommand,
  ResendConfirmationCodeCommand,
  SignUpCommand,
  UpdateUserAttributesCommand,
} from '@aws-sdk/client-cognito-identity-provider';

// ── Module-level state ───────────────────────────────────────────────────────
// Kept between the "send code" and "verify code" calls within a single
// sign-in attempt. Never persisted to localStorage (no security value there).

let _isNewUser = false;
let _tempPassword = null; // generated for new-user signUp; cleared after use

// ── Helpers ──────────────────────────────────────────────────────────────────

/** Cryptographically random password satisfying Cognito's default policy. */
function generateTempPassword() {
  const hex = crypto.randomUUID().replace(/-/g, '');
  return `Tmp${hex.slice(0, 8)}!${hex.slice(8, 12).toUpperCase()}`;
}

async function getCognito() {
  try {
    const { cognitoClient, COGNITO_CLIENT_ID } = await loadChunk(
      () => import('./cognitoClient'),
    );
    return { client: cognitoClient, clientId: COGNITO_CLIENT_ID };
  } catch (error) {
    if (isChunkLoadError(error)) {
      throw new AuthStepError(
        'We could not finish loading sign-in. Check your connection and reload the page.',
      );
    }
    throw error;
  }
}

/* A founder who predates the Supabase -> Cognito cutover has a real account
   whose password Cognito has never held, so their first sign-in fails exactly
   as a mistyped password does. Both outcomes get this same sentence: it is the
   true explanation for the migrated case, sound advice for the mistyped one,
   and identical either way, so the message never reveals whether an address is
   registered. */
const MIGRATION_HINT =
  'If you have not signed in since our sign-in upgrade, your previous password '
  + 'no longer works — use "Email me a code" to set a new one. Your account and '
  + 'data are safe.';

/** Map Cognito error names / messages to user-facing AuthStepErrors. */
function translate(error, fallback) {
  const name = error?.name || '';
  const msg  = (error?.message || '').toLowerCase();

  if (name === 'CodeMismatchException' || name === 'ExpiredCodeException') {
    return new AuthStepError('That code is wrong or has expired. Request a new one.');
  }
  if (name === 'NotAuthorizedException') {
    if (msg.includes('incorrect username or password') || msg.includes('password')) {
      return new AuthStepError(`That email and password do not match. ${MIGRATION_HINT}`);
    }
    return new AuthStepError('Sign-in was not authorised. Please try again.');
  }
  if (name === 'UserNotConfirmedException') {
    return new AuthStepError('Please verify your email first — use the "Send me a code" option.');
  }
  if (name === 'UserNotFoundException') {
    // Never assert that no account exists: with a migrated founder it would be
    // false, and it would leak registration status besides.
    return new AuthStepError(`That email and password do not match. ${MIGRATION_HINT}`);
  }
  if (name === 'InvalidPasswordException' || (msg.includes('password') && msg.includes('policy'))) {
    return new AuthStepError('Please choose a longer or more complex password.');
  }
  if (name === 'LimitExceededException' || name === 'TooManyRequestsException') {
    return new AuthStepError('Too many attempts. Please wait a minute and try again.');
  }
  if (name === 'InvalidParameterException') {
    return new AuthStepError('Something went wrong with that request. Please try again.');
  }
  return new AuthStepError(fallback);
}

/**
 * Mint a fresh ID token so it carries attributes written after sign-in.
 *
 * UpdateUserAttributes does not touch tokens that have already been issued, so
 * the ID token from the sign-in above still carries the claims as they stood
 * before the name was written. Exchanging that one provisions the founder
 * under provisioning.py's email-derived fallback name and quietly discards the
 * name they just typed.
 *
 * Best-effort: on failure the token already in hand is perfectly valid, and a
 * founder provisioned under the fallback can correct it on their profile.
 * Blocking a successful sign-in over a display name would be the worse trade.
 *
 * Needs ALLOW_REFRESH_TOKEN_AUTH on the app client.
 */
async function refreshIdToken(client, clientId, authResult) {
  if (!authResult.RefreshToken) return authResult.IdToken;
  try {
    const resp = await client.send(new InitiateAuthCommand({
      ClientId: clientId,
      AuthFlow: 'REFRESH_TOKEN_AUTH',
      AuthParameters: { REFRESH_TOKEN: authResult.RefreshToken },
    }));
    return resp.AuthenticationResult?.IdToken || authResult.IdToken;
  } catch {
    return authResult.IdToken;
  }
}

/** Exchange a Cognito ID token for our own backend session tokens. */
async function exchangeForBackendSession(cognitoIdToken, { forMarketplaceLink = false } = {}) {
  clearTokens();
  const sessionPath = forMarketplaceLink ? '/aws-marketplace/session' : '/auth/session';
  const result = await post(sessionPath, {}, {
    headers: { Authorization: `Bearer ${cognitoIdToken}` },
  });
  setTokens(result);
  setPresenceHint('in');
  return { ...result.founder, waitlisted: Boolean(result.waitlisted) };
}

// ── Exported error classes ────────────────────────────────────────────────────

export class AuthNotConfiguredError extends Error {
  constructor() {
    super('Sign-in is not configured (missing Cognito env vars).');
    this.name = 'AuthNotConfiguredError';
  }
}

export class AuthStepError extends Error {
  constructor(message) {
    super(message);
    this.name = 'AuthStepError';
  }
}

// ── Dev mock ─────────────────────────────────────────────────────────────────

function mockSession(email) {
  clearTokens();
  setTokens({ access_token: 'dev-mock-access-token' });
  setPresenceHint('in');
  return { id: 'dev-mock-founder', email: email.trim().toLowerCase(), provider: 'mock' };
}

// ── Public API ────────────────────────────────────────────────────────────────

/**
 * Mail a sign-in / verification code to `email`.
 *
 * New user  → SignUp (Cognito sends a confirmation code).
 * Existing  → ForgotPassword (Cognito sends a reset code).
 *
 * Both cases deliver a numeric code to the same email address; the UX never
 * differentiates them — the founder just types the code they received.
 */
export async function sendEmailOtp(email) {
  if (!supabaseConfigured) throw new AuthNotConfiguredError();
  if (devMockAuth) return;

  const { client, clientId } = await getCognito();
  const username = email.trim().toLowerCase();

  // SignUp is attempted FIRST, deliberately. ForgotPassword cannot be used to
  // probe whether an address is registered: with the pool's "Prevent user
  // existence errors" setting enabled, it returns a fake success for an unknown
  // address, so a brand-new founder would sit waiting for a code that was never
  // sent. SignUp always reports UsernameExistsException for a taken address,
  // which makes it the only reliable discriminator between the two paths.
  const tempPw = generateTempPassword();
  try {
    await client.send(new SignUpCommand({
      ClientId: clientId,
      Username: username,
      Password: tempPw,
      UserAttributes: [{ Name: 'email', Value: username }],
    }));
    _isNewUser    = true;
    _tempPassword = tempPw;
    return;
  } catch (err) {
    if (err.name !== 'UsernameExistsException') {
      throw translate(err, "We couldn't send that code. Please try again.");
    }
  }

  // The address is already registered: mail a password-reset code instead.
  try {
    await client.send(new ForgotPasswordCommand({
      ClientId: clientId,
      Username: username,
    }));
    _isNewUser    = false;
    _tempPassword = null;
  } catch (err) {
    if (err.name === 'InvalidParameterException' || err.name === 'UserNotConfirmedException') {
      // Signed up at some point but never confirmed, so there is no verified
      // address to reset against. Re-send the sign-up confirmation code.
      await client.send(new ResendConfirmationCodeCommand({
        ClientId: clientId,
        Username: username,
      }));
      _isNewUser    = true;
      // The temp password minted for the original signUp is long gone; the
      // verify step detects this and asks for one more code, which then takes
      // the reset path above.
      _tempPassword = null;
    } else {
      throw translate(err, "We couldn't send that code. Please try again.");
    }
  }
}

/**
 * Verify the emailed code, save the password (and name for new founders),
 * and start a backend session.
 *
 * New user path:
 *   confirmSignUp → signIn (with temp password) → changePassword → updateAttributes
 *
 * Existing / forgot-password path:
 *   confirmForgotPassword → signIn (with new password) → [updateAttributes if name given]
 */
export async function verifyOtpAndSetPassword(email, code, password, fullName = '', options = {}) {
  if (!supabaseConfigured) throw new AuthNotConfiguredError();
  if (devMockAuth) {
    if (code.trim() !== DEV_MOCK_CODE) {
      throw new AuthStepError(`Dev mock: the code is ${DEV_MOCK_CODE}.`);
    }
    return mockSession(email);
  }

  const { client, clientId } = await getCognito();
  const username = email.trim().toLowerCase();

  if (_isNewUser) {
    // ── New user: confirm sign-up, then sign in and set real password ─────────
    try {
      await client.send(new ConfirmSignUpCommand({
        ClientId: clientId,
        Username: username,
        ConfirmationCode: code.trim(),
      }));
    } catch (err) {
      throw translate(err, 'That code is wrong or has expired. Request a new one.');
    }

    if (!_tempPassword) {
      // The code came from a resent sign-up confirmation, and the temp password
      // minted for the original signUp did not survive the page load. The
      // address is verified now, so the next "Send a new code" takes the
      // password-reset path and completes normally.
      throw new AuthStepError(
        'Your email is verified. Please request a new code to finish setting your password.',
      );
    }

    // Sign in with the temporary password to obtain tokens.
    let authResult;
    try {
      const resp = await client.send(new InitiateAuthCommand({
        ClientId: clientId,
        AuthFlow: 'USER_PASSWORD_AUTH',
        AuthParameters: { USERNAME: username, PASSWORD: _tempPassword },
      }));
      authResult = resp.AuthenticationResult;
    } catch (err) {
      throw translate(err, 'Account confirmed but sign-in failed. Please try signing in with your password.');
    }

    // Change to the password the founder actually chose.
    try {
      await client.send(new ChangePasswordCommand({
        AccessToken: authResult.AccessToken,
        PreviousPassword: _tempPassword,
        ProposedPassword: password,
      }));
    } catch (err) {
      throw translate(err, "We couldn't save that password. Please choose another.");
    }

    _tempPassword = null;

    // Store the founder's name in Cognito attributes so the backend picks it
    // up from the ID token's `name` claim during provisioning.
    const name = fullName.trim();
    if (name) {
      try {
        await client.send(new UpdateUserAttributesCommand({
          AccessToken: authResult.AccessToken,
          UserAttributes: [{ Name: 'name', Value: name }],
        }));
      } catch {
        // Non-fatal: the founder can update their name on the profile page.
      }
      return exchangeForBackendSession(
        await refreshIdToken(client, clientId, authResult),
        options,
      );
    }

    return exchangeForBackendSession(authResult.IdToken, options);
  }

  // ── Existing user: confirm password reset and sign in with new password ─────
  try {
    await client.send(new ConfirmForgotPasswordCommand({
      ClientId: clientId,
      Username: username,
      ConfirmationCode: code.trim(),
      Password: password,
    }));
  } catch (err) {
    throw translate(err, 'That code is wrong or has expired. Request a new one.');
  }

  let authResult;
  try {
    const resp = await client.send(new InitiateAuthCommand({
      ClientId: clientId,
      AuthFlow: 'USER_PASSWORD_AUTH',
      AuthParameters: { USERNAME: username, PASSWORD: password },
    }));
    authResult = resp.AuthenticationResult;
  } catch (err) {
    throw translate(err, 'Password reset but sign-in failed. Please sign in with your new password.');
  }

  // Best-effort name update for returning founders who change their name.
  const name = fullName.trim();
  if (name) {
    try {
      await client.send(new UpdateUserAttributesCommand({
        AccessToken: authResult.AccessToken,
        UserAttributes: [{ Name: 'name', Value: name }],
      }));
    } catch { /* non-fatal */ }
    return exchangeForBackendSession(
      await refreshIdToken(client, clientId, authResult),
      options,
    );
  }

  return exchangeForBackendSession(authResult.IdToken, options);
}

/** Returning founder: email + the password they set previously. */
export async function signInWithPassword(email, password, options = {}) {
  if (!supabaseConfigured) throw new AuthNotConfiguredError();
  if (devMockAuth) return mockSession(email);

  const { client, clientId } = await getCognito();

  let authResult;
  try {
    const resp = await client.send(new InitiateAuthCommand({
      ClientId: clientId,
      AuthFlow: 'USER_PASSWORD_AUTH',
      AuthParameters: {
        USERNAME: email.trim().toLowerCase(),
        PASSWORD: password,
      },
    }));
    authResult = resp.AuthenticationResult;
  } catch (err) {
    throw translate(err, 'That email and password do not match. Try again, or reset your password.');
  }

  if (!authResult?.IdToken) {
    throw new AuthStepError('Sign-in incomplete. Please try again.');
  }

  return exchangeForBackendSession(authResult.IdToken, options);
}

/**
 * End the session, properly.
 *
 * The refresh token is revoked server-side (POST /auth/logout), then every
 * local trace of the founder is cleared. Never throws.
 */
export async function logout() {
  try {
    await post('/auth/logout');
  } catch {
    // Offline, or the token was already revoked. Clear locally regardless.
  } finally {
    clearTokens();
    setPresenceHint('out');
    localStorage.removeItem('ally_founder');
    refreshPlanName();
  }
}

/**
 * Local-development sign-in, used only when Cognito is not configured.
 * AUTH_PROVIDER=dev on the backend accepts the VITE_DEV_FOUNDER_TOKEN as-is.
 */
export async function startDevSession() {
  const token = import.meta.env.VITE_DEV_FOUNDER_TOKEN;
  if (!token) return null;
  clearTokens();
  const result = await post('/auth/session', {}, {
    headers: { Authorization: `Bearer ${token}` },
  });
  setTokens(result);
  setPresenceHint('in');
  return result.founder;
}
