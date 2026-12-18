<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'

const RAILWAY_API_URL = "https://accurate-harmony-production-56114fa0.up.railway.app"
const RAILWAY_WS_URL = "wss://accurate-harmony-production-56114fa0.up.railway.app"

const API = import.meta.env.VITE_API_URL || (
  window.location.protocol === "https:" ? RAILWAY_API_URL : `http://${window.location.hostname}:8000`
)
const WS_URL = import.meta.env.VITE_WS_URL || (
  window.location.protocol === "https:" ? RAILWAY_WS_URL : `ws://${window.location.hostname}:8000`
)
const user = ref(null)
const csrfToken = ref('')
const authMode = ref('login')
const username = ref('')
const password = ref('')
const authError = ref('')
const users = ref([])
const searchQuery = ref('')
const searchResult = ref(null)
const searchError = ref('')
const conversations = ref([])
const activeConversation = ref(null)
const messages = ref([])
const messageText = ref('')
const socket = ref(null)
const messagesElement = ref(null)
const openMenuId = ref(null)
let refreshTimer = null
const searchHistory = ref([])

function getCookie(name) {
  const value = `; ${document.cookie}`
  const part = value.split(`; ${name}=`)
  return part.length === 2 ? part.pop().split(';').shift() : ''
}

async function api(path, options = {}) {
  const headers = { 'Content-Type': 'application/json', ...(options.headers || {}) }
  const method = options.method || 'GET'
  if (method !== 'GET') {
    headers['X-CSRFToken'] = csrfToken.value || getCookie('csrftoken')
  }

  const response = await fetch(`${API}${path}`, {
    ...options,
    method,
    headers,
    credentials: 'include',
  })
  const data = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(data.detail || 'Request failed')
  return data
}

async function refreshCsrfToken() {
  const data = await api('/api/auth/csrf/')
  csrfToken.value = data.csrfToken
}

async function bootstrap() {
  await refreshCsrfToken()
  try {
    user.value = await api('/api/auth/me/')
    await loadWorkspace()
    loadSearchHistory()
    startRefresh()
  } catch {
    user.value = null
  }
}

async function submitAuth() {
  authError.value = ''
  try {
    const path = authMode.value === 'login' ? '/api/auth/login/' : '/api/auth/register/'
    user.value = await api(path, {
      method: 'POST',
      body: JSON.stringify({ username: username.value, password: password.value }),
    })
    await refreshCsrfToken()
    username.value = ''
    password.value = ''
    await loadWorkspace()
    loadSearchHistory()
    startRefresh()
  } catch (error) {
    authError.value = error.message
  }
}

async function logout() {
  await api('/api/auth/logout/', { method: 'POST' })
  closeSocket()
  user.value = null
  conversations.value = []
  users.value = []
  searchQuery.value = ''
  searchResult.value = null
  searchError.value = ''
  searchHistory.value = []
  activeConversation.value = null
  clearInterval(refreshTimer)
}

async function loadWorkspace() {
  conversations.value = await api('/api/conversations/')
}

async function searchUser() {
  searchError.value = ''
  searchResult.value = null
  const usernameQuery = searchQuery.value.trim()
  if (!usernameQuery) {
    searchError.value = 'Enter a username.'
    return
  }

  try {
    searchResult.value = await api(`/api/users/search/?username=${encodeURIComponent(usernameQuery)}`)
    rememberSearch(searchResult.value)
  } catch (error) {
    searchError.value = error.message
  }
}

async function startConversation(otherUser) {
  searchError.value = ''
  try {
    const conversation = await api('/api/conversations/direct/', {
      method: 'POST',
      body: JSON.stringify({ user_id: otherUser.id }),
    })
    searchQuery.value = ''
    searchResult.value = null
    await openConversation(conversation)
    await loadWorkspace()
  } catch (error) {
    searchError.value = error.message
  }
}

async function openConversation(conversation) {
  activeConversation.value = conversation
  await loadMessages(conversation.id)
  connectSocket(conversation.id)
}

async function loadMessages(id) {
  messages.value = await api(`/api/conversations/${id}/messages/`)
  await scrollToBottom()
}

async function refreshActiveMessages() {
  const conversationId = activeConversation.value?.id
  if (!conversationId || socket.value?.readyState === WebSocket.OPEN) return

  const latestMessages = await api(`/api/conversations/${conversationId}/messages/`)
  if (latestMessages.length !== messages.value.length || latestMessages.at(-1)?.id !== messages.value.at(-1)?.id) {
    messages.value = latestMessages
    await scrollToBottom()
  }
}

function connectSocket(conversationId) {
  closeSocket()
  socket.value = new WebSocket(`${WS_URL}/ws/chat/${conversationId}/`)
  socket.value.onmessage = async (event) => {
    const message = JSON.parse(event.data)
    messages.value.push(message)
    await scrollToBottom()
  }
}

function closeSocket() {
  if (socket.value) {
    socket.value.close()
    socket.value = null
  }
}

async function sendMessage() {
  const content = messageText.value.trim()
  if (!content || !activeConversation.value) return

  if (socket.value?.readyState === WebSocket.OPEN) {
    socket.value.send(JSON.stringify({ content }))
  } else {
    await api(`/api/conversations/${activeConversation.value.id}/messages/`, {
      method: 'POST',
      body: JSON.stringify({ content }),
    })
    await loadMessages(activeConversation.value.id)
  }
  messageText.value = ''
}

async function scrollToBottom() {
  await nextTick()
  if (messagesElement.value) {
    messagesElement.value.scrollTop = messagesElement.value.scrollHeight
  }
}

function conversationName(conversation) {
  const names = conversation.members
    .filter(member => member.id !== user.value?.id)
    .map(member => member.username)
  return names.join(', ') || 'Chat'
}

const activeName = computed(() =>
  activeConversation.value ? conversationName(activeConversation.value) : 'Select a conversation',
)

watch(activeConversation, (conversation) => {
  if (conversation) document.title = `${conversationName(conversation)} — Chat Messenger`
})

onBeforeUnmount(() => {
  closeSocket()
  clearInterval(refreshTimer)
})
bootstrap()

async function refreshWorkspace() {
  if (!user.value) return
  try {
    await loadWorkspace()
    await refreshActiveMessages()
  } catch {
    // Keep the current view if the backend is temporarily unavailable.
  }
}

function startRefresh() {
  clearInterval(refreshTimer)
  refreshTimer = window.setInterval(refreshWorkspace, 5000)
}

async function deleteConversation(conversation) {
  if (!window.confirm(`Delete conversation with ${conversationName(conversation)}?`)) return

  await api(`/api/conversations/${conversation.id}/`, { method: 'DELETE' })
  openMenuId.value = null

  if (activeConversation.value?.id === conversation.id) {
    closeSocket()
    activeConversation.value = null
    messages.value = []
  }

  await loadWorkspace()
}

function searchHistoryKey() {
  return `chathub-search-history:${user.value?.id || 'anonymous'}`
}

function loadSearchHistory() {
  try {
    searchHistory.value = JSON.parse(localStorage.getItem(searchHistoryKey()) || '[]')
  } catch {
    searchHistory.value = []
  }
}

function rememberSearch(person) {
  searchHistory.value = [
    person,
    ...searchHistory.value.filter(item => item.id !== person.id),
  ].slice(0, 8)
  localStorage.setItem(searchHistoryKey(), JSON.stringify(searchHistory.value))
}
</script>

<template>
  <main class="app-shell">
    <section v-if="!user" class="auth-card">
      <div class="brand-mark">C</div>
      <h1>Chat Messenger</h1>
      <p class="auth-subtitle">Sign in and start a conversation.</p>

      <div class="auth-tabs">
        <button :class="{ active: authMode === 'login' }" @click="authMode = 'login'">Sign in</button>
        <button :class="{ active: authMode === 'register' }" @click="authMode = 'register'">Create account</button>
      </div>

      <form @submit.prevent="submitAuth">
        <label>Username<input v-model="username" autocomplete="username" required /></label>
        <label>Password<input v-model="password" type="password" autocomplete="current-password" required /></label>
        <p v-if="authError" class="error">{{ authError }}</p>
        <button class="primary" type="submit">{{ authMode === 'login' ? 'Sign in' : 'Create account' }}</button>
      </form>
    </section>

    <section v-else class="chat-shell">
      <aside class="sidebar">
        <header class="sidebar-header">
          <div><span class="brand-mark small">C</span><strong>Chat Messenger</strong></div>
          <button class="icon-button" title="Sign out" @click="logout">↪</button>
        </header>

        <div class="profile"><span class="avatar">{{ user.username.slice(0, 1).toUpperCase() }}</span><strong>{{ user.username }}</strong></div>

        <div class="section-heading"><span>Find a person</span></div>
        <form class="people-search" @submit.prevent="searchUser">
          <input v-model="searchQuery" placeholder="Exact username" autocomplete="off" />
          <button type="submit" aria-label="Search username">⌕</button>
        </form>
        <p v-if="searchError" class="people-search-error">{{ searchError }}</p>
        <div v-if="searchResult" class="people-list">
          <button class="person" @click="startConversation(searchResult)">
            <span class="avatar muted">{{ searchResult.username.slice(0, 1).toUpperCase() }}</span>
            <span>{{ searchResult.username }}</span>
          </button>
        </div>

        <div v-if="searchHistory.length" class="search-history">
          <div class="section-heading"><span>Recent searches</span></div>
          <div class="people-list">
            <button
              v-for="person in searchHistory"
              :key="person.id"
              class="person"
              @click="startConversation(person)"
            >
              <span class="avatar muted">{{ person.username.slice(0, 1).toUpperCase() }}</span>
              <span>{{ person.username }}</span>
            </button>
          </div>
        </div>

        <div class="section-heading"><span>Recent chats</span></div>
        <div class="recent-chats">
          <div
            v-for="conversation in conversations"
            :key="conversation.id"
            class="conversation-row"
            :class="{ selected: activeConversation?.id === conversation.id }"
          >
            <button class="conversation" @click="openConversation(conversation)">
              <span class="avatar">{{ conversationName(conversation).slice(0, 1).toUpperCase() }}</span>
              <span class="conversation-copy">
                <strong>{{ conversationName(conversation) }}</strong>
                <small>{{ conversation.messages.at(-1)?.content || 'Start a conversation' }}</small>
              </span>
            </button>

            <button
              class="conversation-menu-button"
              title="Conversation options"
              @click.stop="openMenuId = openMenuId === conversation.id ? null : conversation.id"
            >⋮</button>

            <div v-if="openMenuId === conversation.id" class="conversation-menu">
              <button class="delete-conversation" @click.stop="deleteConversation(conversation)">Delete conversation</button>
            </div>
          </div>
        </div>
      </aside>

      <section class="chat-panel">
        <header class="chat-header">
          <div class="avatar">{{ activeName.slice(0, 1).toUpperCase() }}</div>
          <div><strong>{{ activeName }}</strong><small>Direct message</small></div>
        </header>

        <div ref="messagesElement" class="messages">
          <div v-if="!activeConversation" class="empty-state">
            <div class="brand-mark">C</div>
            <h2>Welcome to Chat Messenger</h2>
            <p>Search for someone by username to start a conversation.</p>
          </div>

          <div
            v-for="message in messages"
            :key="message.id"
            class="message-row"
            :class="{ own: message.sender.id === user.id }"
          >
            <div class="message-bubble">
              <small v-if="message.sender.id !== user.id">{{ message.sender.username }}</small>
              <p>{{ message.content }}</p>
            </div>
          </div>
        </div>

        <form v-if="activeConversation" class="composer" @submit.prevent="sendMessage">
          <input v-model="messageText" placeholder="Write a message" autocomplete="off" />
          <button type="submit" aria-label="Send message">➤</button>
        </form>
      </section>
    </section>
  </main>
</template>
