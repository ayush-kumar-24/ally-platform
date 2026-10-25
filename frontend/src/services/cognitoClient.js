/**
 * services/cognitoClient.js — the ONLY place the Cognito SDK client is created.
 *
 * Used exclusively for authentication: sending OTPs, verifying codes, signing
 * up new users, and signing in with a password. We never talk to Cognito for
 * anything else — the backend's own API is the single source of truth for
 * everything except "is this really the owner of that email address."
 *
 * Imported on demand by services/auth.js (via loadChunk) so the SDK is only
 * fetched when a founder actually submits the login form.
 */

import { CognitoIdentityProviderClient } from '@aws-sdk/client-cognito-identity-provider';
import { supabaseEnvPresent } from './supabaseConfig';

export const COGNITO_CLIENT_ID  = import.meta.env.VITE_COGNITO_CLIENT_ID;
export const COGNITO_REGION     = import.meta.env.VITE_COGNITO_REGION;

export const cognitoClient = supabaseEnvPresent
  ? new CognitoIdentityProviderClient({ region: COGNITO_REGION })
  : null;
