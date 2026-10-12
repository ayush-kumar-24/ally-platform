"""repair avatar URLs stored with an http:// origin

founders.avatar_url holds a FULL absolute URL, written once at upload time
(app/api/v1/profile/routes.py) and served to browsers unchanged from then on.
It is never re-derived on read, so whatever origin was correct the day the
photo was uploaded is the origin that row carries forever.

Avatars uploaded before the container began passing --proxy-headers carry
`http://`. Uvicorn could not see past the load balancer's TLS termination and
reported every request as plain HTTP, so request.base_url -- which that URL
was built from -- said http://. The container flag fixed new uploads on
2026-08-22; it could not fix rows already written.

The symptom, live on 2026-10-12:

    Mixed Content: The page at 'https://app.goxlally.ai/app/recommendations'
    was loaded over HTTPS, but requested an insecure element
    'http://api.goxlally.ai/api/v1/profile/avatar/40/40.248208d....jpg'

Not fatal -- Chrome upgrades the request itself and the photo appears -- but it
is three console warnings on every page that shows a founder's photo, and a
browser that enforced mixed-content blocking instead of upgrading would show
no photo at all.

WHAT THIS TOUCHES. Only rows whose avatar_url starts with `http://`, and only
the scheme. Localhost and 127.0.0.1 are excluded: a developer database holds
`http://localhost:8000/...`, which is correct there and has no https listener
to be rewritten to.

NOT REVERSIBLE, deliberately. The downgrade is a no-op: these rows were wrong,
the pre-migration state is not worth restoring, and a blanket https -> http
rewrite would break every avatar uploaded correctly since August.

Revision ID: f4a1c93e72b8
Revises: a3d7f19c5e84
Create Date: 2026-10-12 14:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f4a1c93e72b8"
down_revision: Union[str, Sequence[str], None] = "a3d7f19c5e84"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            update founders
               set avatar_url = 'https://' || substring(avatar_url from 8)
             where avatar_url like 'http://%'
               and avatar_url not like 'http://localhost%'
               and avatar_url not like 'http://127.0.0.1%'
            """
        )
    )


def downgrade() -> None:
    """Intentionally does nothing -- see the module docstring."""
