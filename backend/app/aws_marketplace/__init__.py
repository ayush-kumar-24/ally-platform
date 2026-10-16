"""AWS Marketplace SaaS integration -- application side only.

What lives here:

  client.py   ResolveCustomer behind a small Protocol, so tests never need AWS.
  models.py   The Marketplace customer identity and the temporary registration
              handle (migration c2d8e4f1a937).
  service.py  Registration (token -> verified identity -> handle) and the
              founder's explicit link of that identity to their Ally account.

What deliberately does NOT live here yet: subscription lifecycle events,
entitlement sync and metering. Those depend on the listing's pricing model and
the event contract, which the AWS team has not confirmed -- see
backend/docs/AWS_MARKETPLACE.md. Linking an identity grants no access.
"""
