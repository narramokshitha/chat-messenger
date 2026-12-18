# Chat Messenger

A full-stack real-time chat MVP built with Django REST Framework, Django Channels, SQLite, Vue 3, and Vite.

## Features

- Registration and session login
- Direct conversations
- User and conversation lists
- Message history
- Real-time WebSocket messaging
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
