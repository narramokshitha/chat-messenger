# ChatSpace

A full-stack real-time chat MVP built with Django REST Framework, Django Channels, SQLite, Vue 3, and Vite.

## Features

- Registration and session login
- Direct conversations
- User and conversation lists
- Message history
- Real-time WebSocket messaging
- Camera, photo/video gallery, and file attachments
- In-chat voice messages with recording and playback
- Send-a-message-when-recipient-is-online scheduling
- Installable PWA with opt-in background push notifications
- Responsive chat interface

## Run locally

### Backend

```bash
cd backend
source .venv/bin/activate
python3 manage.py migrate
python3 manage.py runserver 127.0.0.1:8000
```

### Frontend

```bash
cd frontend
npm run dev
```

Open http://localhost:5173.

Create at least two accounts to start a direct chat.

## Push notifications

Apply database migrations, generate one VAPID key pair, and configure these backend environment variables (for Railway, set them in the service's Variables):

- `VAPID_PUBLIC_KEY`
- `VAPID_PRIVATE_KEY` (keep this secret; do not commit it)
- `VAPID_CLAIMS_EMAIL` (for example, `mailto:you@example.com`)

Generate the matching public/private values from the backend directory:

```bash
python - <<'PY'
import base64
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from py_vapid import Vapid

def encode(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")

vapid = Vapid()
vapid.generate_keys()
private_key = vapid.private_key.private_numbers().private_value.to_bytes(32, "big")
public_key = vapid.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
print("VAPID_PRIVATE_KEY=" + encode(private_key))
print("VAPID_PUBLIC_KEY=" + encode(public_key))
PY
```

After configuration, signed-in users can enable notifications from the profile sidebar. Browsers will ask for notification permission. On iPhone and iPad, install ChatSpace from Safari's **Add to Home Screen** action before enabling push notifications. Notification delivery also requires the backend to be deployed with the VAPID variables and migrations applied.

## Admin

Create a Django superuser from the backend directory:

```bash
python manage.py createsuperuser
```

Sign in at http://127.0.0.1:8000/admin/. Admins can manage user accounts, but conversations and messages are not exposed in Django admin. Passwords are stored as hashes and cannot be viewed in plaintext, though admins can reset them.

For the deployed app, create the superuser in the Railway backend shell and use the backend's `/admin/` URL. Operators with direct database access can still access stored message content; end-to-end encryption would be needed to protect messages from the server itself.
