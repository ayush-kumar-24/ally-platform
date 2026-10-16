/**
 * services/awsMarketplace.js — linking an AWS Marketplace subscription.
 *
 * AWS Marketplace POSTs the buyer's browser to app.goxlally.ai/aws-marketplace/register.
 * That path is rewritten to the API (vercel.json), which resolves the AWS token
 * server-side, sets a short-lived HttpOnly cookie and redirects here. This file
 * never sees the AWS token or the cookie: the browser sends the cookie on these
 * same-origin calls by itself, and nothing about the registration is ever put in
 * localStorage, sessionStorage or the URL.
 */

import { del, get, post } from './api';

/** 'pending' | 'expired' | 'used' | 'none' — no AWS identifiers. */
export async function getRegistrationState() {
  const { state } = await get('/aws-marketplace/registration');
  return state;
}

/** The signed-in founder's explicit confirmation. */
export function linkMarketplaceSubscription() {
  return post('/aws-marketplace/link', { confirm: true });
}

/** "Start over": drop this browser's registration cookie. */
export function forgetRegistration() {
  return del('/aws-marketplace/registration');
}
