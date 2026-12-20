# Chat Messenger

A full-stack real-time chat MVP built with Django REST Framework, Django Channels, SQLite, Vue 3, and Vite.

## Features

- Registration and session login
- Direct conversations
- User and conversation lists
- Message history
- Real-time WebSocket messaging
- In-chat voice messages with recording and playback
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

## Admin

Create a Django superuser from the backend directory:

```bash
python manage.py createsuperuser
```

Sign in at http://127.0.0.1:8000/admin/. Admins can manage user accounts, but conversations and messages are not exposed in Django admin. Passwords are stored as hashes and cannot be viewed in plaintext, though admins can reset them.

For the deployed app, create the superuser in the Railway backend shell and use the backend's `/admin/` URL. Operators with direct database access can still access stored message content; end-to-end encryption would be needed to protect messages from the server itself.
