<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import EmojiPicker from './components/EmojiPicker.vue'
import VoiceMessagePlayer from './components/VoiceMessagePlayer.vue'

const RAILWAY_WS_URL = "wss://accurate-harmony-production-56114fa0.up.railway.app"
const MESSAGE_GROUP_WINDOW_MS = 5 * 60 * 1000
const MAX_AUDIO_RECORDING_MS = 2 * 60 * 1000
const MAX_MESSAGE_ATTACHMENTS = 5
const MAX_ATTACHMENT_SIZE_BYTES = 10 * 1024 * 1024
const MAX_ATTACHMENT_TOTAL_SIZE_BYTES = 25 * 1024 * 1024
const MESSAGE_REPLY_SWIPE_THRESHOLD = 72
const REACTION_EMOJIS = ["❤️", "👍", "😂", "🎉", "😮", "😢"]

const API = import.meta.env.DEV
  ? import.meta.env.VITE_API_URL || `http://${window.location.hostname}:8000`
  : ''
const WS_URL = import.meta.env.VITE_WS_URL || (
  window.location.protocol === "https:" ? RAILWAY_WS_URL : `ws://${window.location.hostname}:8000`
)
const pushNotificationsSupported = Boolean(
  window.isSecureContext
  && 'serviceWorker' in navigator
  && 'PushManager' in window
  && 'Notification' in window,
)
const visualViewport = window.visualViewport

function updateVisualViewport() {
  document.documentElement.style.setProperty(
    '--visual-viewport-height',
    `${visualViewport?.height ?? window.innerHeight}px`,
  )
  document.documentElement.style.setProperty(
    '--visual-viewport-offset-top',
    `${visualViewport?.offsetTop ?? 0}px`,
  )
}

updateVisualViewport()
window.addEventListener('resize', updateVisualViewport)
visualViewport?.addEventListener('resize', updateVisualViewport)
visualViewport?.addEventListener('scroll', updateVisualViewport)

const user = ref(null)
const authInitialized = ref(false)
const csrfToken = ref('')
const pushPublicKey = ref('')
const pushConfigChecked = ref(false)
const pushNotificationsEnabled = ref(false)
const pushNotificationsConfigured = ref(false)
const pushNotificationsBusy = ref(false)
const pushNotificationsError = ref('')
const authMode = ref('login')
const username = ref('')
const password = ref('')
const authError = ref('')
const users = ref([])
const searchQuery = ref('')
const searchError = ref('')
const searchLoading = ref(false)
const messageSearchQuery = ref('')
const messageSearchResults = ref([])
const messageSearchError = ref('')
const messageSearchSubmitted = ref(false)
const conversations = ref([])
const activeConversation = ref(null)
const activePresence = ref(null)
const presenceError = ref('')
const scheduledMessages = ref([])
const scheduleOnOnline = ref(false)
const mobileChatOpen = ref(false)
const chatBackSwipeActive = ref(false)
const chatBackSwipeOffset = ref(0)
const mobileMessageToolbarId = ref(null)
const messages = ref([])
const selectedAttachments = ref([])
const attachmentPickerOpen = ref(false)
const swipeMessageId = ref(null)
const swipeOffset = ref(0)
const chatError = ref('')
const otherUserTyping = ref(false)
const messageText = ref('')
const sendingMessage = ref(false)
const audioRecording = ref(false)
const audioRecordingPending = ref(false)
const recordingSeconds = ref(0)
const socket = ref(null)
const messagesElement = ref(null)
const photoCameraOpen = ref(false)
const photoCameraPending = ref(false)
const cameraReady = ref(false)
const cameraPreview = ref(null)
const openMenuId = ref(null)
const messageMenuId = ref(null)
const replyingTo = ref(null)
const editingMessageId = ref(null)
const deleteMessageTarget = ref(null)
const reactionPickerMessageId = ref(null)
const composerInput = ref(null)
const mediaFileInput = ref(null)
const generalFileInput = ref(null)
const profileDialogOpen = ref(false)
const profileUsername = ref('')
const profileError = ref('')
const avatarInput = ref(null)
const avatarMenuOpen = ref(false)
const avatarUploading = ref(false)
const avatarError = ref('')
const currentPassword = ref('')
const newPassword = ref('')
const confirmPassword = ref('')
const passwordChangeOpen = ref(false)
const callState = ref(null)
const callType = ref('voice')
const callMuted = ref(false)
const callCameraOff = ref(false)
const localVideo = ref(null)
const remoteVideo = ref(null)
let refreshTimer = null
let presenceTimer = null
let typingTimer = null
let lastTypingSentAt = 0
let messageSearchRequestId = 0
let userSearchRequestId = 0
let userSearchTimer = null
let mediaRecorder = null
let mediaStream = null
let photoCameraStream = null
let photoCameraConversationId = null
let audioChunks = []
let audioRecordingTimer = null
let audioRecordingStartedAt = 0
let recordingConversationId = null
let recordingReplyToId = null
let discardAudioRecording = false
let messageSwipe = null
let callPeerConnection = null
let localMediaStream = null
let remoteMediaStream = null
let pendingCallOffer = null
let activeCallId = null
let activeCallConversationId = null
let ringtoneContext = null
let ringtoneTimer = null
let callPollTimer = null
let outgoingCallTimer = null
let chatBackSwipe = null
const callSocketConnections = new Map()
const callSocketReconnectTimers = new Map()
let activeSocketReconnectTimer = null
const searchHistory = ref([])

function getCookie(name) {
  const value = `; ${document.cookie}`
  const part = value.split(`; ${name}=`)
  return part.length === 2 ? part.pop().split(';').shift() : ''
}

async function api(path, options = {}) {
  const headers = {
    ...(options.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
    ...(options.headers || {}),
  }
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
  if (!response.ok) throw new Error(data.detail || data.error || `Request failed (${response.status})`)
  return data
}

function pushApplicationServerKey(publicKey) {
  const paddedKey = `${publicKey}${'='.repeat((4 - (publicKey.length % 4)) % 4)}`
  const binaryKey = atob(paddedKey.replace(/-/g, '+').replace(/_/g, '/'))
  return Uint8Array.from(binaryKey, character => character.charCodeAt(0))
}

async function loadPushNotificationConfig() {
  try {
    const config = await api('/api/push/config/')
    pushPublicKey.value = config.configured ? config.public_key : ''
    pushNotificationsConfigured.value = Boolean(pushPublicKey.value)
  } catch (error) {
    pushNotificationsError.value = `Couldn't load notification settings: ${error.message}`
  } finally {
    pushConfigChecked.value = true
  }
}

async function refreshPushNotificationState() {
  if (!('serviceWorker' in navigator) || !('PushManager' in window)) return
  try {
    const registration = await navigator.serviceWorker.getRegistration('/')
    const subscription = await registration?.pushManager.getSubscription()
    pushNotificationsEnabled.value = Boolean(subscription) && Notification.permission === 'granted'
  } catch (error) {
    pushNotificationsError.value = `Couldn't check notification settings: ${error.message}`
  }
}

async function enablePushNotifications() {
  if (!window.isSecureContext) throw new Error('Open ChatSpace using HTTPS before enabling notifications.')
  if (!('serviceWorker' in navigator)) throw new Error('Push notifications require a supported browser with service-worker support.')
  if (!('PushManager' in window)) throw new Error('Push notifications are not supported by this mobile browser.')
  if (!('Notification' in window)) throw new Error('Notification permission is not supported by this mobile browser.')
  if (!pushNotificationsConfigured.value) {
    throw new Error('Push notifications are not configured on the server yet.')
  }

  const isIOS = /iphone|ipad|ipod/i.test(navigator.userAgent)
  const isInstalled = window.matchMedia('(display-mode: standalone)').matches || navigator.standalone
  if (isIOS && !isInstalled) {
    throw new Error('On iPhone or iPad, add ChatSpace to your Home Screen before enabling notifications.')
  }

  let permission = Notification.permission
  if (permission === 'denied') {
    throw new Error('Notifications are blocked in Chrome. Open the site’s permission settings and allow Notifications, then reload and try again.')
  }
  if (permission !== 'granted') {
    permission = await Notification.requestPermission()
  }
  if (permission !== 'granted' || Notification.permission !== 'granted') {
    throw new Error('Notification permission was not granted in Chrome. Check Android Settings → Apps → Chrome → Notifications.')
  }

  const registration = await navigator.serviceWorker.register('/service-worker.js')
  await navigator.serviceWorker.ready
  const existingSubscription = await registration.pushManager.getSubscription()
  const subscription = existingSubscription || await registration.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: pushApplicationServerKey(pushPublicKey.value),
  })

  try {
    await api('/api/push/subscriptions/', {
      method: 'POST',
      body: JSON.stringify(subscription.toJSON()),
    })
  } catch (error) {
    if (!existingSubscription) await subscription.unsubscribe()
    throw error
  }
  pushNotificationsEnabled.value = true
}

async function disablePushNotifications() {
  if (!('serviceWorker' in navigator) || !('PushManager' in window)) return
  const registration = await navigator.serviceWorker.getRegistration('/')
  const subscription = await registration?.pushManager.getSubscription()
  if (!subscription) {
    pushNotificationsEnabled.value = false
    return
  }

  await api('/api/push/subscriptions/', {
    method: 'DELETE',
    body: JSON.stringify({ endpoint: subscription.endpoint }),
  })
  await subscription.unsubscribe()
  pushNotificationsEnabled.value = false
}

async function togglePushNotifications() {
  pushNotificationsBusy.value = true
  pushNotificationsError.value = ''
  try {
    if (pushNotificationsEnabled.value) await disablePushNotifications()
    else await enablePushNotifications()
  } catch (error) {
    pushNotificationsError.value = error.message
  } finally {
    pushNotificationsBusy.value = false
  }
}

async function refreshCsrfToken() {
  const data = await api('/api/auth/csrf/')
  csrfToken.value = data.csrfToken
}

async function bootstrap() {
  try {
    await refreshCsrfToken()
    user.value = await api('/api/auth/me/')
  } catch {
    user.value = null
    authInitialized.value = true
    return
  }

  loadSearchHistory()
  startRefresh()
  startCallPolling()
  try {
    await loadWorkspace()
    await openNotificationConversation()
    void loadPushNotificationConfig()
    void refreshPushNotificationState()
  } catch (error) {
    chatError.value = `Couldn't load conversations: ${error.message}`
  } finally {
    authInitialized.value = true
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
    await openNotificationConversation()
    void loadPushNotificationConfig()
    void refreshPushNotificationState()
    loadSearchHistory()
    startRefresh()
    startCallPolling()
  } catch (error) {
    authError.value = error.message
  }
}

async function logout() {
  cancelAudioRecording()
  closePhotoCamera()
  clearSelectedAttachments()
  attachmentPickerOpen.value = false
  await api('/api/auth/logout/', { method: 'POST' })
  closeSocket()
  closeCallSockets()
  if (callPollTimer) {
    clearInterval(callPollTimer)
    callPollTimer = null
  }
  if (callPollTimer) {
    clearInterval(callPollTimer)
    callPollTimer = null
  }
  closeProfileDialog()
  user.value = null
  mobileChatOpen.value = false
  conversations.value = []
  users.value = []
  searchQuery.value = ''
  clearTimeout(userSearchTimer)
  userSearchRequestId += 1
  searchLoading.value = false
  searchError.value = ''
  searchHistory.value = []
  messageSearchQuery.value = ''
  messageSearchResults.value = []
  messageSearchError.value = ''
  messageSearchSubmitted.value = false
  messageSearchRequestId += 1
  activeConversation.value = null
  chatError.value = ''
  messageText.value = ''
  replyingTo.value = null
  editingMessageId.value = null
  messageMenuId.value = null
  deleteMessageTarget.value = null
  clearInterval(refreshTimer)
  clearInterval(presenceTimer)
  activePresence.value = null
}

async function loadScheduledMessages(conversationId = null) {
  try {
    const query = conversationId ? `?conversation_id=${conversationId}` : ''
    scheduledMessages.value = await api(`/api/scheduled-messages/${query}`)
  } catch (error) {
    chatError.value = `Couldn't load scheduled messages: ${error.message}`
  }
}

async function loadWorkspace() {
  conversations.value = sortConversationsByRecentActivity(await api('/api/conversations/'))
  await loadScheduledMessages()
  connectCallSockets()
  const active = conversations.value.find(conversation => conversation.id === activeConversation.value?.id)
  if (active) {
    const readStatus = new Map(active.messages.map(message => [message.id, message.is_read]))
    messages.value = messages.value.map(message => (
      message.sender.id === user.value.id && readStatus.has(message.id)
        ? { ...message, is_read: readStatus.get(message.id) }
        : message
    ))
  }
}

function compareMessageActivity(a, b) {
  return Date.parse(a.created_at) - Date.parse(b.created_at) || a.id - b.id
}

function sortConversationsByRecentActivity(items) {
  return [...items].sort((a, b) => {
    const aLastMessage = a.messages.at(-1)
    const bLastMessage = b.messages.at(-1)
    const aActivity = Date.parse(aLastMessage?.created_at || a.created_at) || 0
    const bActivity = Date.parse(bLastMessage?.created_at || b.created_at) || 0
    return bActivity - aActivity || (bLastMessage?.id || b.id) - (aLastMessage?.id || a.id)
  })
}

function recordConversationActivity(message) {
  const conversation = conversations.value.find(item => item.id === message.conversation)
  if (!conversation) return

  const updatedConversation = {
    ...conversation,
    messages: [
      ...conversation.messages.filter(existing => existing.id !== message.id),
      message,
    ].sort(compareMessageActivity),
  }
  conversations.value = sortConversationsByRecentActivity(
    conversations.value.map(item => item.id === message.conversation ? updatedConversation : item),
  )
}

async function searchUser() {
  clearTimeout(userSearchTimer)
  searchError.value = ''
  const usernameQuery = searchQuery.value.trim()
  if (usernameQuery.length < 2) {
    users.value = []
    searchLoading.value = false
    searchError.value = 'Enter at least 2 characters.'
    return
  }

  const requestId = ++userSearchRequestId
  searchLoading.value = true
  try {
    const matches = await api(`/api/users/search/?username=${encodeURIComponent(usernameQuery)}&prefix=true`)
    if (requestId === userSearchRequestId) users.value = matches
  } catch (error) {
    if (requestId === userSearchRequestId) {
      users.value = []
      searchError.value = error.message
    }
  } finally {
    if (requestId === userSearchRequestId) searchLoading.value = false
  }
}

function searchUsersAsYouType() {
  clearTimeout(userSearchTimer)
  userSearchRequestId += 1
  searchError.value = ''
  users.value = []

  const usernameQuery = searchQuery.value.trim()
  searchLoading.value = usernameQuery.length >= 2
  if (usernameQuery.length < 2) return

  userSearchTimer = window.setTimeout(() => {
    void searchUser()
  }, 250)
}

async function searchMessages() {
  messageSearchError.value = ''
  messageSearchResults.value = []
  const requestId = ++messageSearchRequestId
  const query = messageSearchQuery.value.trim()
  if (!query) {
    messageSearchSubmitted.value = false
    messageSearchError.value = 'Enter a search term.'
    return
  }

  messageSearchSubmitted.value = true
  try {
    const results = await api(`/api/messages/search/?q=${encodeURIComponent(query)}`)
    if (requestId === messageSearchRequestId) messageSearchResults.value = results
  } catch (error) {
    if (requestId === messageSearchRequestId) messageSearchError.value = error.message
  }
}

function resetMessageSearch() {
  messageSearchRequestId += 1
  messageSearchError.value = ''
  messageSearchResults.value = []
  messageSearchSubmitted.value = false
}

async function openSearchResult(message) {
  const conversation = conversations.value.find(item => item.id === message.conversation)
  if (!conversation) {
    messageSearchError.value = 'That conversation is no longer available.'
    return
  }

  await openConversation(conversation)
  await nextTick()
  const target = messagesElement.value?.querySelector(`[data-message-id="${message.id}"]`)
  target?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  if (target) {
    target.classList.add('search-highlight')
    window.setTimeout(() => target.classList.remove('search-highlight'), 1800)
  }
  messageSearchResults.value = []
  messageSearchQuery.value = ''
}

function openProfileDialog() {
  profileUsername.value = user.value.username
  profileError.value = ''
  currentPassword.value = ''
  newPassword.value = ''
  confirmPassword.value = ''
  passwordChangeOpen.value = false
  profileDialogOpen.value = true
}

function closeProfileDialog() {
  profileDialogOpen.value = false
  currentPassword.value = ''
  newPassword.value = ''
  confirmPassword.value = ''
  passwordChangeOpen.value = false
  profileError.value = ''
}

function togglePasswordChange() {
  passwordChangeOpen.value = !passwordChangeOpen.value
  if (!passwordChangeOpen.value) {
    currentPassword.value = ''
    newPassword.value = ''
    confirmPassword.value = ''
  }
  profileError.value = ''
}

function chooseAvatar() {
  avatarMenuOpen.value = false
  avatarInput.value?.click()
}

function toggleAvatarMenu() {
  avatarMenuOpen.value = !avatarMenuOpen.value
  avatarError.value = ''
}

async function selectAvatar(event) {
  const file = event.target.files?.[0]
  if (!file) return
  event.target.value = ''
  if (file.size > 5 * 1024 * 1024) {
    avatarError.value = 'Image must be 5 MB or smaller.'
    return
  }
  if (file.type && !['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) {
    avatarError.value = 'Choose a JPEG, PNG, or WebP image.'
    return
  }
  avatarError.value = ''
  avatarUploading.value = true
  try {
    const formData = new FormData()
    formData.set('avatar', file)
    const updatedUser = await api('/api/auth/avatar/', { method: 'PUT', body: formData })
    applyUpdatedUser(updatedUser)
  } catch (error) {
    avatarError.value = error.message
  } finally {
    avatarUploading.value = false
  }
}

function applyUpdatedUser(updatedUser) {
  user.value = updatedUser
  conversations.value = conversations.value.map(conversation => ({
    ...conversation,
    members: conversation.members.map(member => member.id === updatedUser.id ? updatedUser : member),
  }))
  if (activeConversation.value) {
    activeConversation.value = {
      ...activeConversation.value,
      members: activeConversation.value.members.map(member => member.id === updatedUser.id ? updatedUser : member),
    }
  }
  messages.value = messages.value.map(message => (
    message.sender.id === updatedUser.id ? { ...message, sender: updatedUser } : message
  ))
}

function avatarUrl(person) {
  if (!person?.avatar_updated_at) return ''
  const version = encodeURIComponent(person.avatar_updated_at)
  return `${API}/api/users/${person.id}/avatar/?v=${version}`
}

function conversationAvatar(conversation) {
  return conversation?.members?.find(member => member.id !== user.value?.id) || conversation?.members?.[0]
}

function hideFailedAvatar(event) {
  event.target.hidden = true
}

async function removeAvatar() {
  avatarMenuOpen.value = false
  avatarError.value = ''
  avatarUploading.value = true
  try {
    const updatedUser = await api('/api/auth/avatar/', { method: 'DELETE' })
    applyUpdatedUser(updatedUser)
  } catch (error) {
    avatarError.value = error.message
  } finally {
    avatarUploading.value = false
  }
}

async function saveProfile() {
  profileError.value = ''
  const passwordFields = [currentPassword.value, newPassword.value, confirmPassword.value]
  const changingPassword = passwordFields.some(Boolean)
  if (changingPassword && passwordFields.some(value => !value)) {
    profileError.value = 'Enter your current password and both new password fields.'
    return
  }
  if (changingPassword && newPassword.value !== confirmPassword.value) {
    profileError.value = 'New passwords do not match.'
    return
  }

  try {
    const profileUpdate = { username: profileUsername.value }
    if (changingPassword) {
      Object.assign(profileUpdate, {
        current_password: currentPassword.value,
        new_password: newPassword.value,
        confirm_password: confirmPassword.value,
      })
    }
    const updatedUser = await api('/api/auth/profile/', {
      method: 'PATCH',
      body: JSON.stringify(profileUpdate),
    })
    applyUpdatedUser(updatedUser)
    closeProfileDialog()
  } catch (error) {
    profileError.value = error.message
  }
}

async function startConversation(otherUser) {
  searchError.value = ''
  try {
    const conversation = await api('/api/conversations/direct/', {
      method: 'POST',
      body: JSON.stringify({ user_id: otherUser.id }),
    })
    rememberSearch(otherUser)
    clearTimeout(userSearchTimer)
    userSearchRequestId += 1
    searchQuery.value = ''
    users.value = []
    searchLoading.value = false
    searchError.value = ''
    await openConversation(conversation)
    await loadWorkspace()
  } catch (error) {
    searchError.value = error.message
  }
}

async function openConversation(conversation) {
  clearSelectedAttachments()
  attachmentPickerOpen.value = false
  activeConversation.value = conversation
  scheduleOnOnline.value = false
  mobileChatOpen.value = true
  chatError.value = ''
  activePresence.value = null
  presenceError.value = ''
  void loadScheduledMessages(conversation.id)
  connectCallSockets()
  await nextTick()
  resizeComposer()
  void (async () => {
    void refreshConversationPresence(conversation.id)
    await loadMessages(conversation.id)
    connectSocket(conversation.id)
  })()
}

function closeMobileChat() {
  if (callState.value) endCall('ended')
  closePhotoCamera()
  clearSelectedAttachments()
  attachmentPickerOpen.value = false
  chatBackSwipe = null
  chatBackSwipeActive.value = false
  chatBackSwipeOffset.value = 0
  closeSocket()
  activeConversation.value = null
  messages.value = []
  activePresence.value = null
  presenceError.value = ''
  scheduleOnOnline.value = false
  mobileChatOpen.value = false
}

function startChatBackSwipe(event) {
  if (
    !mobileChatOpen.value
    || !window.matchMedia('(max-width: 760px)').matches
    || event.clientX > 28
  ) return

  chatBackSwipe = {
    pointerId: event.pointerId,
    startX: event.clientX,
    startY: event.clientY,
    axis: null,
  }
  event.currentTarget.setPointerCapture(event.pointerId)
}

function moveChatBackSwipe(event) {
  if (!chatBackSwipe || event.pointerId !== chatBackSwipe.pointerId) return

  const deltaX = event.clientX - chatBackSwipe.startX
  const deltaY = event.clientY - chatBackSwipe.startY
  if (!chatBackSwipe.axis && (Math.abs(deltaX) > 8 || Math.abs(deltaY) > 8)) {
    chatBackSwipe.axis = Math.abs(deltaX) > Math.abs(deltaY) ? 'horizontal' : 'vertical'
  }
  if (chatBackSwipe.axis !== 'horizontal' || deltaX < 0) return

  event.preventDefault()
  chatBackSwipeActive.value = true
  chatBackSwipeOffset.value = Math.min(deltaX, window.innerWidth * 0.78)
}

function endChatBackSwipe(event) {
  if (!chatBackSwipe || event.pointerId !== chatBackSwipe.pointerId) return

  const shouldClose = chatBackSwipe.axis === 'horizontal'
    && chatBackSwipeOffset.value >= 72
  chatBackSwipe = null
  chatBackSwipeActive.value = false
  chatBackSwipeOffset.value = 0
  if (shouldClose) closeMobileChat()
}

function sendCallSignal(payload) {
  const conversationId = activeCallConversationId
  const callSocket = conversationId
    ? callSocketConnections.get(conversationId)
    : null
  if (conversationId === activeConversation.value?.id && socket.value?.readyState === WebSocket.OPEN) {
    socket.value.send(JSON.stringify(payload))
  } else if (callSocket?.readyState === WebSocket.OPEN) {
    callSocket.send(JSON.stringify(payload))
  }
}

function playRingtonePattern() {
  try {
    if (!ringtoneContext) {
      ringtoneContext = new (window.AudioContext || window.webkitAudioContext)()
    }
    if (ringtoneContext.state === 'suspended') void ringtoneContext.resume()
    const oscillator = ringtoneContext.createOscillator()
    const gain = ringtoneContext.createGain()
    oscillator.type = 'sine'
    oscillator.frequency.value = 880
    gain.gain.value = 0.055
    oscillator.connect(gain)
    gain.connect(ringtoneContext.destination)
    const now = ringtoneContext.currentTime
    gain.gain.setValueAtTime(0.055, now)
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.55)
    oscillator.start(now)
    oscillator.stop(now + 0.55)
  } catch {
    // Browser audio policies may block the ringtone until the next user gesture.
  }
}

function startRingtone() {
  stopRingtone()
  playRingtonePattern()
  ringtoneTimer = window.setInterval(playRingtonePattern, 2200)
}

function startOutgoingCallTimeout() {
  if (outgoingCallTimer) clearTimeout(outgoingCallTimer)
  outgoingCallTimer = window.setTimeout(() => {
    outgoingCallTimer = null
    endCall('no_answer')
  }, 60_000)
}

function stopOutgoingCallTimeout() {
  if (outgoingCallTimer) {
    clearTimeout(outgoingCallTimer)
    outgoingCallTimer = null
  }
}

function stopRingtone() {
  if (ringtoneTimer) {
    clearInterval(ringtoneTimer)
    ringtoneTimer = null
  }
  if (ringtoneContext?.state === 'running') {
    void ringtoneContext.close()
    ringtoneContext = null
  }
}

function createCallPeerConnection() {
  const connection = new RTCPeerConnection({
    iceServers: [{ urls: 'stun:stun.l.google.com:19302' }],
  })
  connection.onicecandidate = event => {
    if (event.candidate && activeCallId) {
      sendCallSignal({
        type: 'call_ice',
        call_id: activeCallId,
        candidate: event.candidate.toJSON(),
        call_kind: callType.value,
      })
    }
  }
  remoteMediaStream = new MediaStream()
  connection.ontrack = event => {
    event.streams[0]?.getTracks().forEach(track => remoteMediaStream.addTrack(track))
    if (remoteVideo.value) remoteVideo.value.srcObject = remoteMediaStream
  }
  connection.onconnectionstatechange = () => {
    if (['failed', 'disconnected', 'closed'].includes(connection.connectionState)) {
      if (connection.connectionState === 'failed') endCall('connection_failed')
    }
  }
  return connection
}

async function getCallMedia(kind) {
  if (!navigator.mediaDevices?.getUserMedia) {
    throw new Error('Camera and microphone access is not supported by this browser.')
  }
  return navigator.mediaDevices.getUserMedia({
    audio: true,
    video: kind === 'video',
  })
}

function attachLocalMedia(stream) {
  localMediaStream = stream
  nextTick(() => {
    if (localVideo.value) localVideo.value.srcObject = stream
  })
}

function addLocalTracks(connection) {
  localMediaStream?.getTracks().forEach(track => connection.addTrack(track, localMediaStream))
}

async function startCall(kind) {
  if (!activeConversation.value || callState.value) return
  try {
    activeCallConversationId = activeConversation.value.id
    callType.value = kind
    callMuted.value = false
    callCameraOff.value = false
    activeCallId = typeof crypto.randomUUID === 'function'
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(36).slice(2)}`
    callState.value = 'outgoing'
    startRingtone()
    startOutgoingCallTimeout()
    const stream = await getCallMedia(kind)
    attachLocalMedia(stream)
    callPeerConnection = createCallPeerConnection()
    addLocalTracks(callPeerConnection)
    const offer = await callPeerConnection.createOffer()
    await callPeerConnection.setLocalDescription(offer)
    sendCallSignal({
      type: 'call_offer',
      call_id: activeCallId,
      call_kind: kind,
      sdp: callPeerConnection.localDescription,
    })
    void api(`/api/calls/${activeConversation.value.id}/`, {
      method: 'POST',
      body: JSON.stringify({
        call_id: activeCallId,
        call_kind: kind,
        sdp: callPeerConnection.localDescription,
      }),
    }).catch(() => {
      // WebSocket/WebRTC signaling remains the primary call path.
    })
  } catch (error) {
    endCall('failed')
    chatError.value = `Couldn't start call: ${error.message}`
  }
}

async function acceptCall() {
  if (!pendingCallOffer) return
  try {
    stopRingtone()
    const stream = await getCallMedia(pendingCallOffer.call_kind)
    attachLocalMedia(stream)
    callType.value = pendingCallOffer.call_kind
    callMuted.value = false
    callCameraOff.value = false
    callState.value = 'connected'
    activeCallId = pendingCallOffer.call_id
    callPeerConnection = createCallPeerConnection()
    addLocalTracks(callPeerConnection)
    await callPeerConnection.setRemoteDescription(pendingCallOffer.sdp)
    const answer = await callPeerConnection.createAnswer()
    await callPeerConnection.setLocalDescription(answer)
    sendCallSignal({
      type: 'call_answer',
      call_id: activeCallId,
      call_kind: callType.value,
      sdp: callPeerConnection.localDescription,
    })
    await api(`/api/calls/${activeCallConversationId}/${activeCallId}/`, {
      method: 'PATCH',
      body: JSON.stringify({ sdp: callPeerConnection.localDescription }),
    })
  } catch (error) {
    endCall('failed')
    chatError.value = `Couldn't accept call: ${error.message}`
  }
}

async function pollCallSessions() {
  if (!user.value || callState.value) return
  try {
    const call = await api('/api/calls/incoming/')
    if (call.active) {
      await handleCallSignal({
        type: 'call_offer',
        call_id: call.call_id,
        call_kind: call.call_kind,
        sender_id: call.caller.id,
        sender_name: call.caller.username,
        conversation_id: call.conversation_id,
        sdp: call.sdp,
      })
      return
    }
  } catch {
    // Fall back to the per-conversation poll below.
  }
  for (const conversation of conversations.value) {
    try {
      const call = await api(`/api/calls/${conversation.id}/`)
      if (!call.active) continue
      await handleCallSignal({
        type: 'call_offer',
        call_id: call.call_id,
        call_kind: call.call_kind,
        sender_id: call.caller.id,
        sender_name: call.caller.username,
        conversation_id: call.conversation_id,
        sdp: call.sdp,
      })
      return
    } catch {
      // Keep polling; a temporary backend failure must not disrupt chat.
    }
  }
}

function startCallPolling() {
  if (callPollTimer) clearInterval(callPollTimer)
  callPollTimer = window.setInterval(() => {
    void pollCallSessions()
  }, 1000)
  void pollCallSessions()
}

async function handleCallSignal(call) {
  if (call.sender_id === user.value?.id) return
  if (call.type === 'call_offer') {
    if (activeCallId === call.call_id && callState.value === 'incoming') {
      return
    }
    if (callState.value) {
      sendCallSignal({
        type: 'call_busy',
        call_id: call.call_id,
        call_kind: call.call_kind,
        reason: 'busy',
      })
      return
    }
    activeCallId = call.call_id
    activeCallConversationId = call.conversation_id
    callType.value = call.call_kind
    callState.value = 'incoming'
    pendingCallOffer = call
    chatError.value = ''
    startRingtone()
    return
  }
  if (call.call_id !== activeCallId) return
  if (call.type === 'call_answer') {
    stopRingtone()
    stopOutgoingCallTimeout()
    if (!callPeerConnection) return
    await callPeerConnection.setRemoteDescription(call.sdp)
    callState.value = 'connected'
  } else if (call.type === 'call_ice') {
    if (callPeerConnection && call.candidate) {
      await callPeerConnection.addIceCandidate(call.candidate)
    }
  } else if (call.type === 'call_busy') {
    stopRingtone()
    endCall('busy')
  } else if (call.type === 'call_end') {
    endCall(call.reason || 'ended', false)
  }
}

function endCall(reason = 'ended', notifyPeer = true) {
  stopRingtone()
  stopOutgoingCallTimeout()
  if (notifyPeer && activeCallId) {
    sendCallSignal({
      type: 'call_end',
      call_id: activeCallId,
      call_kind: callType.value,
      reason,
    })
    if (activeCallConversationId) {
      void api(`/api/calls/${activeCallConversationId}/${activeCallId}/`, { method: 'DELETE' })
        .catch(() => {})
    }
  }
  callPeerConnection?.close()
  callPeerConnection = null
  localMediaStream?.getTracks().forEach(track => track.stop())
  localMediaStream = null
  remoteMediaStream = null
  pendingCallOffer = null
  activeCallId = null
  activeCallConversationId = null
  callMuted.value = false
  callCameraOff.value = false
  callState.value = null
  if (localVideo.value) localVideo.value.srcObject = null
  if (remoteVideo.value) remoteVideo.value.srcObject = null
  if (reason === 'busy') chatError.value = 'The other user is busy.'
  if (reason === 'declined') chatError.value = 'Call declined.'
  if (reason === 'no_answer') chatError.value = 'No answer.'
  if (reason === 'connection_failed') chatError.value = 'Call connection failed.'
}

function toggleCallMute() {
  callMuted.value = !callMuted.value
  localMediaStream?.getAudioTracks().forEach(track => {
    track.enabled = !callMuted.value
  })
}

function toggleCallCamera() {
  if (callType.value !== 'video') return
  callCameraOff.value = !callCameraOff.value
  localMediaStream?.getVideoTracks().forEach(track => {
    track.enabled = !callCameraOff.value
  })
}

function declineCall() {
  if (activeCallId) {
    sendCallSignal({
      type: 'call_end',
      call_id: activeCallId,
      call_kind: callType.value,
      reason: 'declined',
    })
    if (activeCallConversationId) {
      void api(`/api/calls/${activeCallConversationId}/${activeCallId}/`, { method: 'DELETE' })
        .catch(() => {})
    }
  }
  endCall('declined', false)
}

async function openNotificationConversation() {
  const conversationId = Number(new URLSearchParams(window.location.search).get('conversation'))
  const incomingCallId = new URLSearchParams(window.location.search).get('incomingCall')
  if (!Number.isSafeInteger(conversationId) || conversationId < 1) {
    if (incomingCallId) void pollCallSessions()
    return
  }

  const conversation = conversations.value.find(item => item.id === conversationId)
  if (!conversation) return

  window.history.replaceState({}, '', window.location.pathname)
  await openConversation(conversation)
  if (incomingCallId) {
    window.setTimeout(() => {
      void pollCallSessions()
    }, 500)
  }
}

async function refreshConversationPresence(conversationId) {
  try {
    const presence = await api(`/api/conversations/${conversationId}/presence/`)
    if (activeConversation.value?.id === conversationId) {
      activePresence.value = presence
      presenceError.value = ''
    }
  } catch (error) {
    if (activeConversation.value?.id === conversationId) {
      activePresence.value = null
      presenceError.value = error.message
    }
  }
}

async function loadMessages(id) {
  messages.value = await api(`/api/conversations/${id}/messages/`)
  await markConversationRead(id)
  await scrollToBottom()
}

async function markConversationRead(conversationId) {
  try {
    await api(`/api/conversations/${conversationId}/messages/read/`, { method: 'POST' })
    conversations.value = conversations.value.map(conversation =>
      conversation.id === conversationId ? { ...conversation, unread_count: 0 } : conversation,
    )
    chatError.value = ''
  } catch (error) {
    chatError.value = `Couldn't update unread messages: ${error.message}`
  }
}

async function refreshActiveMessages() {
  const conversationId = activeConversation.value?.id
  if (!conversationId || socket.value?.readyState === WebSocket.OPEN) return

  const latestMessages = await api(`/api/conversations/${conversationId}/messages/`)
  if (latestMessages.length !== messages.value.length || latestMessages.at(-1)?.id !== messages.value.at(-1)?.id) {
    messages.value = latestMessages
    await markConversationRead(conversationId)
    await scrollToBottom()
  }
}

function connectSocket(conversationId) {
  closeSocket()
  const activeSocket = new WebSocket(`${WS_URL}/ws/chat/${conversationId}/`)
  socket.value = activeSocket
  activeSocket.onopen = () => {
    if (messageText.value.trim()) sendTypingIndicator(messageText.value)
  }
  activeSocket.onclose = () => {
    if (socket.value !== activeSocket || !user.value) return
    socket.value = null
    if (activeSocketReconnectTimer) clearTimeout(activeSocketReconnectTimer)
    activeSocketReconnectTimer = window.setTimeout(() => {
      activeSocketReconnectTimer = null
      if (activeConversation.value?.id === conversationId) {
        connectSocket(conversationId)
      }
    }, 1500)
  }
  activeSocket.onmessage = async (event) => {
    const message = JSON.parse(event.data)
    if ([
      'call_offer',
      'call_answer',
      'call_ice',
      'call_end',
      'call_busy',
      'call_error',
    ].includes(message.type)) {
      if (message.type === 'call_error') {
        chatError.value = message.detail
      } else {
        await handleCallSignal(message)
      }
      return
    }
    if (message.type === 'typing') {
      if (message.user_id !== user.value?.id) {
        otherUserTyping.value = true
        clearTimeout(typingTimer)
        typingTimer = window.setTimeout(() => {
          otherUserTyping.value = false
          typingTimer = null
        }, 1800)
        await scrollToBottom()
      }
      return
    }

    if (message.type === 'message_update') {
      replaceMessage(message.message)
      return
    }

    if (message.type === 'message_delete') {
      removeMessage(message.message_id)
      return
    }

    if (message.type === 'error') {
      chatError.value = message.detail
      return
    }

    if (message.type === 'reaction') {
      const target = messages.value.find(item => item.id === message.message_id)
      if (target) {
        target.reactions = message.reactions.map(reaction => ({
          ...reaction,
          reacted_by_me: reaction.user_ids.includes(user.value.id),
        }))
      }
      return
    }

    recordConversationActivity(message)
    if (messages.value.some(existing => existing.id === message.id)) return
    messages.value.push(message)
    await scrollToBottom()
    await markConversationRead(message.conversation)
  }
}

function sendTypingIndicator(text) {
  const now = Date.now()
  if (
    !text.trim()
    || socket.value?.readyState !== WebSocket.OPEN
    || now - lastTypingSentAt < 900
  ) return

  socket.value.send(JSON.stringify({ type: 'typing' }))
  lastTypingSentAt = now
}

function closeSocket() {
  if (activeSocketReconnectTimer) {
    clearTimeout(activeSocketReconnectTimer)
    activeSocketReconnectTimer = null
  }
  if (socket.value) {
    socket.value.close()
    socket.value = null
  }
  clearTimeout(typingTimer)
  typingTimer = null
  lastTypingSentAt = 0
  otherUserTyping.value = false
}

function closeCallSockets() {
  callSocketConnections.forEach(connection => connection.close())
  callSocketConnections.clear()
  callSocketReconnectTimers.forEach(timer => clearTimeout(timer))
  callSocketReconnectTimers.clear()
}

function connectCallSockets() {
  const availableConversationIds = new Set(conversations.value.map(conversation => conversation.id))
  callSocketConnections.forEach((connection, conversationId) => {
    if (
      !availableConversationIds.has(conversationId)
      || conversationId === activeConversation.value?.id
    ) {
      connection.close()
      callSocketConnections.delete(conversationId)
    }
  })

  conversations.value.forEach(conversation => {
    if (conversation.id === activeConversation.value?.id) return
    const existing = callSocketConnections.get(conversation.id)
    if (existing && existing.readyState !== WebSocket.CLOSED && existing.readyState !== WebSocket.CLOSING) return
    callSocketConnections.delete(conversation.id)

    const callSocket = new WebSocket(`${WS_URL}/ws/chat/${conversation.id}/`)
    callSocket.onclose = () => {
      if (callSocketConnections.get(conversation.id) === callSocket) {
        callSocketConnections.delete(conversation.id)
      }
      if (user.value && !callSocketReconnectTimers.has(conversation.id)) {
        const timer = window.setTimeout(() => {
          callSocketReconnectTimers.delete(conversation.id)
          connectCallSockets()
        }, 1500)
        callSocketReconnectTimers.set(conversation.id, timer)
      }
    }
    callSocket.onmessage = async event => {
      const message = JSON.parse(event.data)
      if ([
        'call_offer',
        'call_answer',
        'call_ice',
        'call_end',
        'call_busy',
        'call_error',
      ].includes(message.type)) {
        if (message.type === 'call_error') {
          chatError.value = message.detail
        } else {
          await handleCallSignal(message)
        }
      }
    }
    callSocketConnections.set(conversation.id, callSocket)
  })

  callSocketConnections.forEach((connection, conversationId) => {
    if (conversationId === activeConversation.value?.id) {
      connection.close()
      callSocketConnections.delete(conversationId)
    }
  })
}

function replaceMessage(updatedMessage) {
  const index = messages.value.findIndex(message => message.id === updatedMessage.id)
  if (index !== -1) messages.value[index] = updatedMessage
  messages.value = messages.value.map(message => (
    message.reply_to?.id === updatedMessage.id
      ? { ...message, reply_to: { ...message.reply_to, content: updatedMessage.content, sender: updatedMessage.sender } }
      : message
  ))
}

function removeMessage(messageId) {
  messages.value = messages.value
    .filter(message => message.id !== messageId)
    .map(message => message.reply_to?.id === messageId ? { ...message, reply_to: null } : message)
}

function stopAudioStream() {
  mediaStream?.getTracks().forEach(track => track.stop())
  mediaStream = null
}

function stopAudioRecording() {
  if (mediaRecorder && mediaRecorder.state !== 'inactive') mediaRecorder.stop()
}

function cancelAudioRecording() {
  discardAudioRecording = true
  clearInterval(audioRecordingTimer)
  audioRecordingTimer = null
  if (mediaRecorder && mediaRecorder.state !== 'inactive') {
    mediaRecorder.stop()
  } else {
    stopAudioStream()
    mediaRecorder = null
    audioChunks = []
    recordingConversationId = null
    recordingReplyToId = null
    audioRecording.value = false
    recordingSeconds.value = 0
    if (!audioRecordingPending.value) discardAudioRecording = false
  }
}

function formatRecordingDuration(seconds) {
  const minutes = Math.floor(seconds / 60)
  const remainingSeconds = seconds % 60
  return `${minutes}:${String(remainingSeconds).padStart(2, '0')}`
}

async function toggleAudioRecording() {
  if (audioRecording.value) {
    stopAudioRecording()
    return
  }
  if (audioRecordingPending.value || sendingMessage.value) return
  if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
    chatError.value = 'Audio recording is not supported by this browser.'
    return
  }

  const conversationId = activeConversation.value?.id
  if (!conversationId) return
  audioRecordingPending.value = true
  discardAudioRecording = false
  chatError.value = ''
  let stream
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    if (discardAudioRecording || activeConversation.value?.id !== conversationId) {
      stream.getTracks().forEach(track => track.stop())
      discardAudioRecording = false
      return
    }

    mediaStream = stream
    audioChunks = []
    recordingConversationId = conversationId
    recordingReplyToId = replyingTo.value?.id || null
    audioRecordingStartedAt = Date.now()
    recordingSeconds.value = 0
    const mimeCandidates = [
      'audio/webm;codecs=opus',
      'audio/mp4;codecs=mp4a.40.2',
      'audio/ogg;codecs=opus',
      'audio/aac',
    ]
    const mimeType = mimeCandidates.find(type => MediaRecorder.isTypeSupported?.(type))
    mediaRecorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined)
    mediaRecorder.ondataavailable = event => {
      if (event.data.size) audioChunks.push(event.data)
    }
    mediaRecorder.onerror = event => {
      discardAudioRecording = true
      chatError.value = `Audio recording failed: ${event.error?.message || 'Unknown recording error.'}`
      stopAudioRecording()
    }
    mediaRecorder.onstop = () => {
      const completedRecorder = mediaRecorder
      const blob = new Blob(audioChunks, { type: completedRecorder?.mimeType || mimeType || 'audio/webm' })
      const durationMs = Math.min(MAX_AUDIO_RECORDING_MS, Date.now() - audioRecordingStartedAt)
      const shouldDiscard = discardAudioRecording
      const targetConversationId = recordingConversationId
      const replyToId = recordingReplyToId
      clearInterval(audioRecordingTimer)
      audioRecordingTimer = null
      stopAudioStream()
      mediaRecorder = null
      audioChunks = []
      recordingConversationId = null
      recordingReplyToId = null
      audioRecording.value = false
      recordingSeconds.value = 0
      discardAudioRecording = false
      if (shouldDiscard) return
      if (!blob.size) {
        chatError.value = 'No audio was recorded. Please try again.'
        return
      }
      void sendAudioMessage(blob, durationMs, targetConversationId, replyToId)
    }
    mediaRecorder.start()
    audioRecording.value = true
    audioRecordingTimer = window.setInterval(() => {
      const elapsedMs = Date.now() - audioRecordingStartedAt
      recordingSeconds.value = Math.floor(elapsedMs / 1000)
      if (elapsedMs >= MAX_AUDIO_RECORDING_MS) stopAudioRecording()
    }, 250)
  } catch (error) {
    stream?.getTracks().forEach(track => track.stop())
    if (mediaStream === stream) mediaStream = null
    mediaRecorder = null
    audioRecording.value = false
    if (!discardAudioRecording) chatError.value = `Couldn't access the microphone: ${error.message}`
    discardAudioRecording = false
  } finally {
    audioRecordingPending.value = false
  }
}

async function sendAudioMessage(blob, durationMs, conversationId, replyToId) {
  sendingMessage.value = true
  chatError.value = ''
  try {
    const formData = new FormData()
    const extension = blob.type.includes('mp4') ? 'm4a' : blob.type.includes('ogg') ? 'ogg' : 'webm'
    formData.set('audio', blob, `voice-message.${extension}`)
    formData.set('duration_ms', String(durationMs))
    if (replyToId) formData.set('reply_to_id', String(replyToId))
    const message = await api(`/api/conversations/${conversationId}/audio/`, {
      method: 'POST',
      body: formData,
    })
    recordConversationActivity(message)
    if (activeConversation.value?.id !== conversationId) return
    if (!messages.value.some(existing => existing.id === message.id)) {
      messages.value.push(message)
    }
    if (replyingTo.value?.id === replyToId) replyingTo.value = null
    await scrollToBottom()
    await markConversationRead(conversationId)
  } catch (error) {
    chatError.value = `Couldn't send audio message: ${error.message}`
  } finally {
    sendingMessage.value = false
  }
}

function audioMessageUrl(message) {
  return `${API}${message.audio_url}`
}

function messageAttachmentUrl(attachment) {
  return `${API}${attachment.url}`
}

async function cancelScheduledMessage(scheduledId) {
  try {
    await api(`/api/scheduled-messages/${scheduledId}/`, { method: 'DELETE' })
    scheduledMessages.value = scheduledMessages.value.filter(item => item.id !== scheduledId)
  } catch (error) {
    chatError.value = `Couldn't cancel scheduled message: ${error.message}`
  }
}

async function sendMessage() {
  const originalText = messageText.value
  const content = originalText.trim()
  const hasAttachments = selectedAttachments.value.length > 0
  if ((!content && !hasAttachments) || !activeConversation.value || sendingMessage.value || audioRecording.value || audioRecordingPending.value) return

  const isEditing = Boolean(editingMessageId.value)
  const conversationId = activeConversation.value.id
  const replyId = replyingTo.value?.id
  const originalReply = replyingTo.value
  if (hasAttachments) {
    if (isEditing) {
      chatError.value = 'Attachments cannot be added while editing a message.'
      return
    }
    attachmentPickerOpen.value = false
    scheduleOnOnline.value = false
    await sendMessageWithAttachments(conversationId, content, replyId)
    return
  }

  const shouldScheduleForOnline = scheduleOnOnline.value
    && Boolean(activePresence.value)
    && !activePresence.value.is_online
  if (scheduleOnOnline.value && !shouldScheduleForOnline) scheduleOnOnline.value = false
  if (!isEditing) {
    messageText.value = ''
    attachmentPickerOpen.value = false
    composerInput.value?.focus({ preventScroll: true })
    if (replyingTo.value?.id === replyId) replyingTo.value = null
    if (shouldScheduleForOnline) scheduleOnOnline.value = false
  }

  let sendAccepted = false
  sendingMessage.value = true
  try {
    if (shouldScheduleForOnline) {
      const scheduled = await api('/api/scheduled-messages/', {
        method: 'POST',
        body: JSON.stringify({
          conversation_id: conversationId,
          content,
          reply_to_id: replyId || null,
        }),
      })
      sendAccepted = true
      scheduledMessages.value = [
        scheduled,
        ...scheduledMessages.value.filter(item => item.id !== scheduled.id),
      ]
      chatError.value = ''
      return
    }
    if (isEditing) {
      const response = await api(
        `/api/conversations/${conversationId}/messages/${editingMessageId.value}/`,
        { method: 'PATCH', body: JSON.stringify({ content }) },
      )
      sendAccepted = true
      replaceMessage(response)
      editingMessageId.value = null
    } else {
      const payload = { content }
      if (replyId) payload.reply_to_id = replyId
      if (socket.value?.readyState === WebSocket.OPEN) {
        socket.value.send(JSON.stringify(payload))
        sendAccepted = true
      } else {
        const sentMessage = await api(`/api/conversations/${conversationId}/messages/`, {
          method: 'POST',
          body: JSON.stringify(payload),
        })
        sendAccepted = true
        recordConversationActivity(sentMessage)
        if (activeConversation.value?.id === conversationId) await loadMessages(conversationId)
      }
    }
    if (
      activeConversation.value?.id === conversationId
      && messageText.value.trim() === content
    ) {
      messageText.value = ''
      if (replyingTo.value?.id === replyId) replyingTo.value = null
    }
    chatError.value = ''
  } catch (error) {
    if (!isEditing && !sendAccepted && activeConversation.value?.id === conversationId && !messageText.value) {
      messageText.value = originalText
      if (replyId && !replyingTo.value) replyingTo.value = originalReply
      if (shouldScheduleForOnline && activePresence.value && !activePresence.value.is_online) {
        scheduleOnOnline.value = true
      }
    }
    chatError.value = sendAccepted
      ? `Message sent, but couldn't refresh the conversation: ${error.message}`
      : `Couldn't ${isEditing ? 'update' : 'send'} message: ${error.message}`
  } finally {
    sendingMessage.value = false
  }
}

async function sendMessageWithAttachments(conversationId, content, replyId) {
  const attachmentsBeingSent = [...selectedAttachments.value]
  const originalText = messageText.value
  const shouldClearDraft = activeConversation.value?.id === conversationId
    && originalText.trim() === content
  if (shouldClearDraft) messageText.value = ''

  sendingMessage.value = true
  chatError.value = ''
  let sendAccepted = false
  try {
    const formData = new FormData()
    formData.set('content', content)
    if (replyId) formData.set('reply_to_id', String(replyId))
    for (const attachment of attachmentsBeingSent) {
      formData.append('attachments', attachment.file, attachment.file.name)
    }

    const message = await api(`/api/conversations/${conversationId}/attachments/`, {
      method: 'POST',
      body: formData,
    })
    sendAccepted = true
    recordConversationActivity(message)
    if (activeConversation.value?.id === conversationId) {
      if (!messages.value.some(existing => existing.id === message.id)) {
        messages.value.push(message)
      }
      if (replyingTo.value?.id === replyId) replyingTo.value = null
      clearSelectedAttachments()
      await scrollToBottom()
      await markConversationRead(conversationId)
    }
  } catch (error) {
    if (
      !sendAccepted
      && shouldClearDraft
      && activeConversation.value?.id === conversationId
      && !messageText.value
    ) {
      messageText.value = originalText
    }
    chatError.value = sendAccepted
      ? `Attachment sent, but couldn't refresh the conversation: ${error.message}`
      : `Couldn't send attachments: ${error.message}`
  } finally {
    sendingMessage.value = false
  }
}

function replyToMessage(message) {
  replyingTo.value = message
  editingMessageId.value = null
  messageText.value = ''
  messageMenuId.value = null
  nextTick(() => composerInput.value?.focus())
}

function startMessageSwipe(event, message) {
  if (!event.isPrimary || event.button !== 0 || event.target.closest('button, audio, input, textarea, a, .reaction-tools')) return

  messageSwipe = {
    message,
    pointerId: event.pointerId,
    startX: event.clientX,
    startY: event.clientY,
    axis: null,
  }
  event.currentTarget.setPointerCapture(event.pointerId)
}

function moveMessageSwipe(event) {
  if (!messageSwipe || event.pointerId !== messageSwipe.pointerId) return

  const deltaX = event.clientX - messageSwipe.startX
  const deltaY = event.clientY - messageSwipe.startY
  if (!messageSwipe.axis && (Math.abs(deltaX) > 8 || Math.abs(deltaY) > 8)) {
    messageSwipe.axis = Math.abs(deltaX) > Math.abs(deltaY) ? 'horizontal' : 'vertical'
  }
  if (messageSwipe.axis !== 'horizontal') return

  event.preventDefault()
  swipeMessageId.value = deltaX > 0 ? messageSwipe.message.id : null
  swipeOffset.value = Math.max(0, Math.min(deltaX, MESSAGE_REPLY_SWIPE_THRESHOLD + 24))
}

function endMessageSwipe(event) {
  if (!messageSwipe || event.pointerId !== messageSwipe.pointerId) return

  const shouldReply = messageSwipe.axis === 'horizontal' && swipeOffset.value >= MESSAGE_REPLY_SWIPE_THRESHOLD
  const message = messageSwipe.message
  messageSwipe = null
  swipeMessageId.value = null
  swipeOffset.value = 0
  if (shouldReply) replyToMessage(message)
}

function editMessage(message) {
  editingMessageId.value = message.id
  replyingTo.value = null
  messageText.value = message.content
  clearSelectedAttachments()
  messageMenuId.value = null
  nextTick(() => {
    composerInput.value?.focus()
    composerInput.value?.setSelectionRange(messageText.value.length, messageText.value.length)
  })
}

async function copyMessage(message) {
  try {
    await navigator.clipboard.writeText(message.content)
    messageMenuId.value = null
    chatError.value = ''
  } catch (error) {
    chatError.value = `Couldn't copy message: ${error.message}`
  }
}

async function deleteMessageFor(mode) {
  const message = deleteMessageTarget.value
  if (!message || !activeConversation.value) return

  try {
    const url = `/api/conversations/${activeConversation.value.id}/messages/${message.id}/`
    if (mode === 'hide') {
      await api(`${url}hide/`, { method: 'POST' })
    } else {
      await api(url, { method: 'DELETE' })
    }
    removeMessage(message.id)
    if (replyingTo.value?.id === message.id) replyingTo.value = null
    deleteMessageTarget.value = null
    await loadWorkspace()
  } catch (error) {
    chatError.value = `Couldn't delete message: ${error.message}`
  }
}

function cancelComposerAction() {
  replyingTo.value = null
  editingMessageId.value = null
  messageText.value = ''
  clearSelectedAttachments()
}

function handleComposerInput(event) {
  resizeComposer(event.target)
  sendTypingIndicator(event.target.value)
}

function handleComposerKeydown(event) {
  if (event.key !== 'Enter' || event.shiftKey || event.isComposing) return
  event.preventDefault()
  void sendMessage()
}

function resizeComposer(textarea = composerInput.value) {
  if (!textarea) return

  textarea.style.height = 'auto'
  const contentHeight = textarea.scrollHeight
  const maxHeight = 140
  textarea.style.height = `${Math.max(46, Math.min(contentHeight, maxHeight))}px`
  textarea.style.overflowY = contentHeight > maxHeight ? 'auto' : 'hidden'
}

function toggleAttachmentPicker() {
  reactionPickerMessageId.value = null
  attachmentPickerOpen.value = !attachmentPickerOpen.value
}

function chooseAttachmentSource(source) {
  attachmentPickerOpen.value = false
  const inputs = {
    media: mediaFileInput,
    files: generalFileInput,
  }
  inputs[source]?.value?.click()
}

function handleAttachmentSelection(event) {
  const input = event.target
  queueSelectedAttachments(Array.from(input.files || []))
  input.value = ''
}

function queueSelectedAttachments(files) {
  if (!files.length) return

  if (selectedAttachments.value.length + files.length > MAX_MESSAGE_ATTACHMENTS) {
    chatError.value = 'Choose up to 5 attachments per message.'
    return
  }
  if (files.some(file => !file.size || file.size > MAX_ATTACHMENT_SIZE_BYTES)) {
    chatError.value = 'Each attachment must be larger than 0 bytes and no more than 10 MB.'
    return
  }
  const totalSize = [
    ...selectedAttachments.value.map(attachment => attachment.file.size),
    ...files.map(file => file.size),
  ].reduce((total, size) => total + size, 0)
  if (totalSize > MAX_ATTACHMENT_TOTAL_SIZE_BYTES) {
    chatError.value = 'Attachments must total 25 MB or less.'
    return
  }

  selectedAttachments.value = [
    ...selectedAttachments.value,
    ...files.map(file => {
      const previewUrl = URL.createObjectURL(file)
      return { id: previewUrl, file, previewUrl }
    }),
  ]
  scheduleOnOnline.value = false
  chatError.value = ''
}

async function openPhotoCamera() {
  attachmentPickerOpen.value = false
  if (photoCameraPending.value || photoCameraOpen.value) return
  const conversationId = activeConversation.value?.id
  if (!conversationId) return
  if (!navigator.mediaDevices?.getUserMedia) {
    chatError.value = 'Camera capture is not supported in this browser.'
    return
  }

  photoCameraConversationId = conversationId
  photoCameraPending.value = true
  cameraReady.value = false
  chatError.value = ''
  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: 'environment' } },
      audio: false,
    })
    if (
      activeConversation.value?.id !== conversationId
      || photoCameraConversationId !== conversationId
    ) {
      stream.getTracks().forEach(track => track.stop())
      return
    }

    photoCameraStream = stream
    photoCameraOpen.value = true
    await nextTick()
    if (!cameraPreview.value) throw new Error('Camera preview could not be opened.')
    cameraPreview.value.srcObject = stream
    await cameraPreview.value.play()
  } catch (error) {
    closePhotoCamera()
    chatError.value = `Couldn't open the camera: ${error.message}`
  } finally {
    photoCameraPending.value = false
  }
}

function closePhotoCamera() {
  photoCameraOpen.value = false
  cameraReady.value = false
  photoCameraConversationId = null
  if (cameraPreview.value) cameraPreview.value.srcObject = null
  photoCameraStream?.getTracks().forEach(track => track.stop())
  photoCameraStream = null
}

async function capturePhoto() {
  const video = cameraPreview.value
  if (!video?.videoWidth || !video.videoHeight) {
    chatError.value = 'The camera is still starting. Try again in a moment.'
    return
  }

  const maxDimension = 1920
  const scale = Math.min(1, maxDimension / Math.max(video.videoWidth, video.videoHeight))
  const canvas = document.createElement('canvas')
  canvas.width = Math.round(video.videoWidth * scale)
  canvas.height = Math.round(video.videoHeight * scale)
  const context = canvas.getContext('2d')
  if (!context) {
    chatError.value = 'This browser could not capture the photo.'
    return
  }
  context.drawImage(video, 0, 0, canvas.width, canvas.height)

  const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.82))
  if (!blob) {
    chatError.value = 'The photo could not be captured. Try again.'
    return
  }

  const photo = new File([blob], `photo-${Date.now()}.jpg`, { type: 'image/jpeg' })
  closePhotoCamera()
  queueSelectedAttachments([photo])
}

function removeSelectedAttachment(attachmentId) {
  const attachment = selectedAttachments.value.find(item => item.id === attachmentId)
  if (attachment) URL.revokeObjectURL(attachment.previewUrl)
  selectedAttachments.value = selectedAttachments.value.filter(item => item.id !== attachmentId)
}

function clearSelectedAttachments() {
  selectedAttachments.value.forEach(attachment => URL.revokeObjectURL(attachment.previewUrl))
  selectedAttachments.value = []
}

function isPreviewableImage(mimeType) {
  return ['image/jpeg', 'image/png', 'image/webp', 'image/gif'].includes(mimeType)
}

function isPreviewableVideo(mimeType) {
  return ['video/mp4', 'video/webm', 'video/quicktime'].includes(mimeType)
}

function formatAttachmentSize(bytes) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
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
    .map(displayName)
  return names.join(', ') || 'Chat'
}

function displayName(person) {
  return person?.username || 'User'
}

function conversationLabel(conversationId) {
  const conversation = conversations.value.find(item => item.id === conversationId)
  return conversation ? conversationName(conversation) : 'Conversation'
}

function avatarInitials(person) {
  const name = displayName(person)
  const initials = name.trim().split(/\s+/).slice(0, 2).map(part => part[0]).join('')
  return initials.toUpperCase()
}

function areMessagesGrouped(first, second) {
  if (!first || !second || first.sender.id !== second.sender.id) return false

  const elapsed = Date.parse(second.created_at) - Date.parse(first.created_at)
  return Number.isFinite(elapsed) && elapsed >= 0 && elapsed <= MESSAGE_GROUP_WINDOW_MS
}

function isMessageGroupStart(index) {
  return index === 0 || !areMessagesGrouped(messages.value[index - 1], messages.value[index])
}

function isMessageGroupEnd(index) {
  return index === messages.value.length - 1
    || !areMessagesGrouped(messages.value[index], messages.value[index + 1])
}

function messageCalendarDate(timestamp) {
  const date = new Date(timestamp)
  if (Number.isNaN(date.getTime())) return null

  return `${date.getFullYear()}-${date.getMonth()}-${date.getDate()}`
}

function isMessageDateStart(index) {
  const currentDate = messageCalendarDate(messages.value[index]?.created_at)
  if (!currentDate) return false
  return index === 0 || currentDate !== messageCalendarDate(messages.value[index - 1]?.created_at)
}

function formatMessageDate(timestamp) {
  const date = new Date(timestamp)
  if (Number.isNaN(date.getTime())) return ''

  const today = new Date()
  const yesterday = new Date()
  yesterday.setDate(yesterday.getDate() - 1)

  if (messageCalendarDate(date) === messageCalendarDate(today)) return 'Today'
  if (messageCalendarDate(date) === messageCalendarDate(yesterday)) return 'Yesterday'

  return new Intl.DateTimeFormat(undefined, {
    year: 'numeric',
    month: 'long',
    day: 'numeric',
  }).format(date)
}

function formatMessageTime(timestamp) {
  const date = new Date(timestamp)
  if (Number.isNaN(date.getTime())) return ''

  return new Intl.DateTimeFormat(undefined, {
    hour: 'numeric',
    minute: '2-digit',
  }).format(date)
}

function toggleReactionPicker(messageId) {
  attachmentPickerOpen.value = false
  reactionPickerMessageId.value = reactionPickerMessageId.value === messageId ? null : messageId
}

function toggleMobileMessageToolbar(messageId) {
  const isOpen = mobileMessageToolbarId.value === messageId
  mobileMessageToolbarId.value = isOpen ? null : messageId
  messageMenuId.value = null
  reactionPickerMessageId.value = null
}

async function toggleReaction(message, emoji) {
  try {
    const response = await api(
      `/api/conversations/${message.conversation}/messages/${message.id}/reactions/`,
      { method: "POST", body: JSON.stringify({ emoji }) },
    )
    message.reactions = response.reactions
    reactionPickerMessageId.value = null
    chatError.value = ""
  } catch (error) {
    chatError.value = `Couldn't update reaction: ${error.message}`
  }
}

const activeName = computed(() =>
  activeConversation.value ? conversationName(activeConversation.value) : 'Select a conversation',
)
const activeAvatarPerson = computed(() => {
  const refreshedConversation = conversations.value.find(
    conversation => conversation.id === activeConversation.value?.id,
  )
  return conversationAvatar(refreshedConversation || activeConversation.value)
})
const lastOutgoingMessageId = computed(() =>
  messages.value.filter(message => message.sender.id === user.value?.id).at(-1)?.id,
)
const activePresenceLabel = computed(() => {
  if (presenceError.value) return 'Status unavailable'
  if (!activePresence.value) return 'Checking status…'
  if (activePresence.value.is_online) return 'Online'
  if (!activePresence.value.last_seen) return 'Offline'

  const elapsed = Math.max(0, Date.now() - new Date(activePresence.value.last_seen).getTime())
  if (elapsed < 60_000) return 'Last seen just now'
  if (elapsed < 60 * 60_000) return `Last seen ${Math.floor(elapsed / 60_000)}m ago`
  if (elapsed < 24 * 60 * 60_000) return `Last seen ${Math.floor(elapsed / (60 * 60_000))}h ago`
  return `Last seen ${Math.floor(elapsed / (24 * 60 * 60_000))}d ago`
})

watch(activeConversation, (conversation) => {
  if (callState.value) endCall('ended')
  if (photoCameraConversationId && conversation?.id !== photoCameraConversationId) {
    closePhotoCamera()
  }
  if (recordingConversationId && conversation?.id !== recordingConversationId) {
    cancelAudioRecording()
  }
  reactionPickerMessageId.value = null
  attachmentPickerOpen.value = false
  messageMenuId.value = null
  mobileMessageToolbarId.value = null
  activePresence.value = null
  presenceError.value = ''
  if (editingMessageId.value || replyingTo.value) {
    editingMessageId.value = null
    replyingTo.value = null
    messageText.value = ''
  }
  if (conversation) {
    document.title = `${conversationName(conversation)} — ChatSpace`
  }
})

watch(messageText, () => {
  void nextTick(resizeComposer)
})

watch(
  () => messages.value.at(-1)?.id,
  () => {
    void scrollToBottom()
  },
)

watch(activePresence, (presence) => {
  if (!presence || presence.is_online) scheduleOnOnline.value = false
})

onBeforeUnmount(() => {
  endCall('ended')
  stopRingtone()
  cancelAudioRecording()
  closePhotoCamera()
  clearSelectedAttachments()
  clearTimeout(userSearchTimer)
  closeSocket()
  closeCallSockets()
  clearInterval(refreshTimer)
  clearInterval(presenceTimer)
  window.removeEventListener('resize', updateVisualViewport)
  visualViewport?.removeEventListener('resize', updateVisualViewport)
  visualViewport?.removeEventListener('scroll', updateVisualViewport)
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
  clearInterval(presenceTimer)
  refreshTimer = window.setInterval(refreshWorkspace, 5000)
  void sendPresenceHeartbeat()
  void refreshActivePresence()
  presenceTimer = window.setInterval(async () => {
    await sendPresenceHeartbeat()
    await refreshActivePresence()
  }, 10_000)
}

async function sendPresenceHeartbeat() {
  try {
    await api('/api/auth/presence/', { method: 'POST' })
  } catch (error) {
    // Presence heartbeats do not determine the recipient's displayed status.
    return
  }
}

async function refreshActivePresence() {
  const conversationId = activeConversation.value?.id
  if (!conversationId) return
  await refreshConversationPresence(conversationId)
}

async function deleteConversation(conversation) {
  if (!window.confirm(`Delete conversation with ${conversationName(conversation)}?`)) return

  await api(`/api/conversations/${conversation.id}/`, { method: 'DELETE' })
  openMenuId.value = null

  if (activeConversation.value?.id === conversation.id) {
    closeSocket()
    activeConversation.value = null
    mobileChatOpen.value = false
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

function clearSearchHistory() {
  localStorage.removeItem(searchHistoryKey())
  searchHistory.value = []
}
</script>

<template>
  <main class="app-shell">
    <section v-if="!authInitialized" class="session-loading" role="status">
      <span class="brand-mark">C</span>
      <span>Restoring your session…</span>
    </section>
    <section v-else-if="!user" class="auth-card">
      <div class="auth-brand-panel">
        <div class="auth-brand-lockup">
          <span class="brand-mark">C</span>
          <strong>ChatSpace</strong>
        </div>
        <div class="auth-brand-copy">
          <span class="auth-eyebrow">A QUIETER KIND OF MESSAGING</span>
          <h2>Good conversations, kept close.</h2>
          <p>A simple space for the people and messages you want to keep up with.</p>
        </div>
        <div class="auth-brand-footer">
          <span class="auth-brand-dot"></span>
          <span>Private conversations, thoughtfully simple.</span>
        </div>
      </div>

      <div class="auth-form-panel">
        <div class="auth-form-brand">
          <span class="brand-mark small">C</span>
          <strong>ChatSpace</strong>
        </div>
        <div class="auth-form-heading">
          <span class="auth-eyebrow">{{ authMode === 'login' ? 'WELCOME BACK' : 'GET STARTED' }}</span>
          <h1>{{ authMode === 'login' ? 'Sign in' : 'Create your account' }}</h1>
          <p class="auth-subtitle">{{ authMode === 'login' ? 'Pick up where your conversations left off.' : 'Set up an account to start a conversation.' }}</p>
        </div>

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
      </div>
    </section>

    <section v-else class="chat-shell" :class="{ 'mobile-chat-open': mobileChatOpen }">
      <aside class="sidebar" @click="avatarMenuOpen = false">
        <header class="sidebar-header">
          <div class="brand-lockup">
            <span class="brand-mark small">C</span>
            <span class="brand-copy"><strong>ChatSpace</strong><small>YOUR PRIVATE CORNER</small></span>
          </div>
          <button class="logout-button" type="button" @click="logout">Log out</button>
        </header>

        <div class="profile">
          <div class="profile-avatar">
            <span class="avatar">
              {{ avatarInitials(user) }}
              <img v-if="avatarUrl(user)" :key="avatarUrl(user)" :src="avatarUrl(user)" alt="" @error="hideFailedAvatar" />
            </span>
            <button
              type="button"
              class="avatar-edit-trigger"
              aria-label="Edit profile picture"
              :aria-expanded="avatarMenuOpen"
              :disabled="avatarUploading"
              @click.stop="toggleAvatarMenu"
            >✎</button>
            <div v-if="avatarMenuOpen" class="avatar-actions" @click.stop>
              <button type="button" :disabled="avatarUploading" @click="chooseAvatar">
                {{ avatarUploading ? 'Uploading…' : 'Upload picture' }}
              </button>
              <button
                v-if="user?.avatar_updated_at"
                type="button"
                :disabled="avatarUploading"
                @click="removeAvatar"
              >Remove picture</button>
            </div>
            <input
              ref="avatarInput"
              class="avatar-file-input"
              type="file"
              accept="image/jpeg,image/png,image/webp"
              @change="selectAvatar"
            />
          </div>
          <span class="profile-copy"><small>Your account</small><strong>{{ displayName(user) }}</strong></span>
          <button
            type="button"
            class="notification-button"
            :class="{ enabled: pushNotificationsEnabled }"
            :disabled="pushNotificationsBusy"
            :aria-label="pushNotificationsEnabled ? 'Disable push notifications' : 'Enable push notifications'"
            :title="pushNotificationsEnabled
              ? 'Disable push notifications'
              : !pushConfigChecked
                ? 'Checking notification availability'
                : !pushNotificationsSupported
                  ? 'Push notifications are not supported by this browser'
                  : !pushNotificationsConfigured
                    ? 'Push notifications are not configured on the server'
                    : 'Enable push notifications'"
            @click="togglePushNotifications"
          >
            <svg v-if="pushNotificationsEnabled" viewBox="0 0 24 24" aria-hidden="true">
              <path d="M18 16v-5a6 6 0 0 0-4.8-5.88V4a1.2 1.2 0 0 0-2.4 0v1.12A6 6 0 0 0 6 11v5l-1.7 1.7A1 1 0 0 0 5 19h14a1 1 0 0 0 .7-1.7L18 16Zm-8 4h4a2 2 0 0 1-4 0Z"></path>
            </svg>
            <svg v-else viewBox="0 0 24 24" aria-hidden="true">
              <path d="M18 16v-5a6 6 0 0 0-4.8-5.88V4a1.2 1.2 0 0 0-2.4 0v1.12A6 6 0 0 0 6 11v5l-1.7 1.7A1 1 0 0 0 5 19h14a1 1 0 0 0 .7-1.7L18 16Zm-8 4h4a2 2 0 0 1-4 0Z"></path>
              <path d="M3.5 3.5 20.5 20.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"></path>
            </svg>
          </button>
          <button class="profile-edit-button" type="button" aria-label="Edit profile" @click="openProfileDialog">Edit</button>
        </div>
        <p v-if="pushNotificationsError" class="notification-error" role="alert">{{ pushNotificationsError }}</p>
        <p v-if="avatarError" class="profile-avatar-error" role="alert">{{ avatarError }}</p>

        <div class="section-heading"><span>Discover</span><small>People</small></div>
        <form class="people-search" @submit.prevent="searchUser">
          <input
            v-model="searchQuery"
            placeholder="Search by username"
            autocomplete="off"
            aria-controls="username-search-results"
            aria-autocomplete="list"
            @input="searchUsersAsYouType"
          />
          <button type="submit" aria-label="Search username">Find</button>
        </form>
        <p v-if="searchError" class="people-search-error" role="alert">{{ searchError }}</p>
        <p v-else-if="searchLoading" class="people-search-hint" role="status">Searching…</p>
        <div v-if="users.length" id="username-search-results" class="people-list" role="listbox" aria-label="Username matches">
          <button
            v-for="person in users"
            :key="person.id"
            class="person"
            role="option"
            @click="startConversation(person)"
          >
            <span class="avatar muted">
              {{ avatarInitials(person) }}
              <img v-if="avatarUrl(person)" :key="avatarUrl(person)" :src="avatarUrl(person)" alt="" @error="hideFailedAvatar" />
            </span>
            <span>{{ displayName(person) }}</span>
          </button>
        </div>
        <p v-else-if="searchQuery.trim().length >= 2 && !searchLoading && !searchError" class="people-search-hint">No matching usernames.</p>

        <div v-if="searchHistory.length" class="search-history">
          <div class="section-heading recent-searches-heading">
            <span>Recent searches</span>
            <button type="button" class="clear-search-history" aria-label="Clear recent searches" @click="clearSearchHistory">Clear</button>
          </div>
          <div class="people-list">
            <button
              v-for="person in searchHistory"
              :key="person.id"
              class="person"
              @click="startConversation(person)"
            >
              <span class="avatar muted">
                {{ avatarInitials(person) }}
                <img v-if="avatarUrl(person)" :key="avatarUrl(person)" :src="avatarUrl(person)" alt="" @error="hideFailedAvatar" />
              </span>
              <span>{{ displayName(person) }}</span>
            </button>
          </div>
        </div>

        <div class="section-heading"><span>Search</span><small>Messages</small></div>
        <form class="people-search message-search-form" @submit.prevent="searchMessages">
          <input v-model="messageSearchQuery" placeholder="Search all conversations" autocomplete="off" @input="resetMessageSearch" />
          <button type="submit" aria-label="Search messages">Search</button>
        </form>
        <p v-if="messageSearchError" class="people-search-error" role="alert">{{ messageSearchError }}</p>
        <div v-if="messageSearchResults.length" class="message-search-results">
          <button
            v-for="result in messageSearchResults"
            :key="result.id"
            type="button"
            class="message-search-result"
            @click="openSearchResult(result)"
          >
            <strong>{{ displayName(result.sender) }} · {{ conversationLabel(result.conversation) }}</strong>
            <span>{{ result.content }}</span>
            <small>{{ formatMessageTime(result.created_at) }}</small>
          </button>
        </div>
        <p v-else-if="messageSearchSubmitted && !messageSearchError" class="message-search-empty">No matching messages.</p>

        <div class="section-heading conversations-heading">
          <span>Recent chats</span><small>Conversations</small>
        </div>
        <div class="recent-chats">
          <div
            v-for="conversation in conversations"
            :key="conversation.id"
            class="conversation-row"
            :class="{ selected: mobileChatOpen && activeConversation?.id === conversation.id }"
          >
            <button
              class="conversation"
              :aria-current="mobileChatOpen && activeConversation?.id === conversation.id ? 'true' : undefined"
              @click="openConversation(conversation)"
            >
              <span
                class="avatar"
                :class="{ 'has-online-indicator': conversation.other_member_online }"
              >
                {{ avatarInitials(conversationAvatar(conversation)) }}
                <img
                  v-if="avatarUrl(conversationAvatar(conversation))"
                  :key="avatarUrl(conversationAvatar(conversation))"
                  :src="avatarUrl(conversationAvatar(conversation))"
                  alt=""
                  @error="hideFailedAvatar"
                />
                <span
                  v-if="conversation.other_member_online"
                  class="avatar-online-dot"
                  role="img"
                  :aria-label="`${displayName(conversationAvatar(conversation))} is online`"
                  title="Online"
                ></span>
              </span>
              <span class="conversation-copy">
                <strong>{{ conversationName(conversation) }}</strong>
                <span class="conversation-preview">
                  <small>{{ conversation.messages.at(-1)?.content || (conversation.messages.at(-1)?.audio_url ? '🎙️ Voice message' : conversation.messages.at(-1)?.attachments?.length ? '📎 Attachment' : 'Start a conversation') }}</small>
                  <span
                    v-if="conversation.unread_count"
                    class="unread-badge"
                    :aria-label="`${conversation.unread_count} unread messages`"
                  >{{ conversation.unread_count > 99 ? '99+' : conversation.unread_count }}</span>
                </span>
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
          <div v-if="!conversations.length" class="sidebar-empty">
            <strong>No conversations yet</strong>
            <span>Search for someone above to start chatting.</span>
          </div>
        </div>
      </aside>

      <section
        class="chat-panel"
        :class="{ 'chat-back-swipe-active': chatBackSwipeActive }"
        :style="{ '--chat-back-swipe-offset': `${chatBackSwipeOffset}px` }"
        @pointerdown="startChatBackSwipe"
        @pointermove="moveChatBackSwipe"
        @pointerup="endChatBackSwipe"
        @pointercancel="endChatBackSwipe"
        @lostpointercapture="endChatBackSwipe"
      >
        <header class="chat-header">
          <button class="mobile-back-button" aria-label="Back to chats" @click="closeMobileChat">←</button>
          <div class="avatar">
            {{ avatarInitials(activeAvatarPerson) }}
            <img v-if="avatarUrl(activeAvatarPerson)" :key="avatarUrl(activeAvatarPerson)" :src="avatarUrl(activeAvatarPerson)" alt="" @error="hideFailedAvatar" />
          </div>
          <div class="chat-title">
            <strong>{{ activeName }}</strong>
            <small v-if="activeConversation" :title="presenceError || activePresenceLabel">
              <span class="presence-dot" :class="{ online: activePresence?.is_online }" aria-hidden="true"></span>
              {{ activePresenceLabel }}
            </small>
            <small v-else>Your conversations</small>
          </div>
          <div class="chat-header-actions">
            <button
              v-if="activeConversation"
              class="call-button"
              type="button"
              :disabled="Boolean(callState)"
              aria-label="Start voice call"
              title="Voice call"
              @click="startCall('voice')"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M6.6 2.8 10 6.2 7.8 8.4a15.2 15.2 0 0 0 7.8 7.8l2.2-2.2 3.4 3.4-2.1 2.1c-.6.6-1.5.8-2.3.5A22.1 22.1 0 0 1 4.1 7.3c-.3-.8-.1-1.7.5-2.3l2-2.2Z" />
              </svg>
            </button>
            <button
              v-if="activeConversation"
              class="call-button"
              type="button"
              :disabled="Boolean(callState)"
              aria-label="Start video call"
              title="Video call"
              @click="startCall('video')"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M3 5h12a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2Zm16 4 4-3v12l-4-3V9Z" />
              </svg>
            </button>
          </div>
        </header>

        <div ref="messagesElement" class="messages">
          <p v-if="chatError" class="chat-error" role="alert">{{ chatError }}</p>
          <div v-if="!activeConversation" class="empty-state">
            <div class="brand-mark">C</div>
            <h2>Welcome to ChatSpace</h2>
            <p>Find someone by username and start a conversation.</p>
          </div>

          <template v-for="(message, index) in messages" :key="message.id">
            <div v-if="isMessageDateStart(index)" class="message-date-divider">
              <time :datetime="message.created_at">{{ formatMessageDate(message.created_at) }}</time>
            </div>
            <div
              class="message-row"
              :data-message-id="message.id"
              :class="{
                own: message.sender.id === user.id,
                'group-start': isMessageGroupStart(index),
                'group-end': isMessageGroupEnd(index),
                'mobile-actions-open': mobileMessageToolbarId === message.id,
              }"
            >
            <div
              class="message-bubble"
              :class="{
                'message-bubble-swiping': swipeMessageId === message.id,
                'message-bubble-reply-ready': swipeMessageId === message.id && swipeOffset >= MESSAGE_REPLY_SWIPE_THRESHOLD,
              }"
              :style="swipeMessageId === message.id ? { transform: `translateX(${swipeOffset}px)` } : undefined"
              @pointerdown="startMessageSwipe($event, message)"
              @pointermove="moveMessageSwipe"
              @pointerup="endMessageSwipe"
              @pointercancel="endMessageSwipe"
              @lostpointercapture="endMessageSwipe"
            >
              <small
                v-if="message.sender.id !== user.id && isMessageGroupStart(index)"
                class="message-author"
              >{{ displayName(message.sender) }}</small>
              <div v-if="message.reply_to" class="reply-preview">
                <strong>{{ displayName(message.reply_to.sender) }}</strong>
                <span>{{ message.reply_to.content || (message.reply_to.audio_url ? '🎙️ Voice message' : message.reply_to.attachments?.length ? '📎 Attachment' : '') }}</span>
              </div>
              <VoiceMessagePlayer
                v-if="message.audio_url"
                :key="message.id"
                :src="audioMessageUrl(message)"
                :label="`voice message from ${displayName(message.sender)}`"
              />
              <div v-if="message.attachments?.length" class="message-attachments">
                <div
                  v-for="attachment in message.attachments"
                  :key="attachment.id"
                  class="message-attachment"
                >
                  <a
                    v-if="isPreviewableImage(attachment.mime_type)"
                    class="message-image-link"
                    :href="messageAttachmentUrl(attachment)"
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    <img :src="messageAttachmentUrl(attachment)" :alt="attachment.name" loading="lazy" />
                  </a>
                  <video
                    v-else-if="isPreviewableVideo(attachment.mime_type)"
                    :src="messageAttachmentUrl(attachment)"
                    :aria-label="attachment.name"
                    controls
                    playsinline
                    preload="metadata"
                  ></video>
                  <a
                    v-else
                    class="message-file-link"
                    :href="messageAttachmentUrl(attachment)"
                    :download="attachment.name"
                  >
                    <span class="message-file-icon" aria-hidden="true">↧</span>
                    <span class="message-file-copy">
                      <strong>{{ attachment.name }}</strong>
                      <small>{{ formatAttachmentSize(attachment.size) }}</small>
                    </span>
                  </a>
                </div>
              </div>
              <p v-if="message.content">{{ message.content }}</p>
              <div v-if="message.reactions?.length" class="message-reactions">
                <button
                  v-for="reaction in message.reactions"
                  :key="reaction.emoji"
                  type="button"
                  class="message-reaction"
                  :class="{ selected: reaction.reacted_by_me }"
                  :aria-label="`${reaction.emoji}, ${reaction.count} reactions${reaction.reacted_by_me ? ', yours' : ''}`"
                  @click="toggleReaction(message, reaction.emoji)"
                >
                  <span>{{ reaction.emoji }}</span><span>{{ reaction.count }}</span>
                </button>
              </div>
              <div class="reaction-tools">
                <div class="message-hover-toolbar">
                  <div class="quick-reactions" role="group" :aria-label="`Quick reactions for ${message.sender.username}'s message`">
                    <button
                      v-for="emoji in REACTION_EMOJIS"
                      :key="emoji"
                      type="button"
                      class="quick-reaction-button"
                      :aria-label="`React with ${emoji}`"
                      @click="toggleReaction(message, emoji)"
                    >{{ emoji }}</button>
                    <button
                      type="button"
                      class="reaction-plus"
                      :aria-label="`More reactions for ${message.sender.username}'s message`"
                      :aria-expanded="reactionPickerMessageId === message.id"
                      @click="toggleReactionPicker(message.id)"
                    >+</button>
                  </div>
                  <div class="message-actions">
                    <button
                      type="button"
                      class="message-actions-trigger"
                      :aria-label="`Actions for message from ${displayName(message.sender)}`"
                      :aria-expanded="messageMenuId === message.id"
                      @click.stop="messageMenuId = messageMenuId === message.id ? null : message.id"
                    >···</button>
                    <div v-if="messageMenuId === message.id" class="message-actions-menu">
                      <button type="button" @click.stop="replyToMessage(message)">Reply</button>
                      <button v-if="message.content" type="button" @click.stop="copyMessage(message)">Copy text</button>
                      <template v-if="message.sender.id === user.id">
                        <button v-if="!message.audio_url" type="button" @click.stop="editMessage(message)">Edit message</button>
                        <button type="button" class="danger-action" @click.stop="deleteMessageTarget = message; messageMenuId = null">Delete…</button>
                      </template>
                    </div>
                  </div>
                </div>
                <div
                  v-if="reactionPickerMessageId === message.id"
                  class="reaction-picker"
                  role="dialog"
                  aria-label="Choose a reaction"
                >
                  <EmojiPicker @select="emoji => toggleReaction(message, emoji)" />
                </div>
              </div>
              <small class="message-meta">
                <time :datetime="message.created_at">{{ formatMessageTime(message.created_at) }}</time>
                <span v-if="message.edited_at" class="message-edited">Edited</span>
                <span v-if="message.id === lastOutgoingMessageId" class="message-status">
                  {{ message.is_read ? 'Seen' : 'Sent' }}
                </span>
              </small>
            </div>
            <button
              type="button"
              class="mobile-message-toolbar-trigger"
              :aria-label="`${mobileMessageToolbarId === message.id ? 'Hide' : 'Show'} reactions and actions for message`"
              :aria-expanded="mobileMessageToolbarId === message.id"
              @click.stop="toggleMobileMessageToolbar(message.id)"
            >{{ mobileMessageToolbarId === message.id ? '×' : '···' }}</button>
            </div>
          </template>
          <div
            v-if="otherUserTyping"
            class="typing-row"
            role="status"
            :aria-label="`${activeName} is typing`"
          >
            <span class="typing-bubble" aria-hidden="true">
              <span></span><span></span><span></span>
            </span>
          </div>
        </div>

        <form v-if="activeConversation" class="composer" @submit.prevent="sendMessage">
          <div v-if="replyingTo || editingMessageId || scheduleOnOnline" class="composer-context">
            <span>
              <strong>{{ scheduleOnOnline
                ? `Send when ${activeName} is online`
                : editingMessageId
                  ? 'Editing message'
                  : `Replying to ${displayName(replyingTo.sender)}` }}</strong>
              <small v-if="replyingTo">{{ replyingTo.content || (replyingTo.audio_url ? '🎙️ Voice message' : replyingTo.attachments?.length ? '📎 Attachment' : '') }}</small>
              <small v-if="scheduleOnOnline && !replyingTo">The message stays pending until the recipient comes online.</small>
            </span>
            <button
              type="button"
              aria-label="Cancel reply, schedule, or edit"
              @click="scheduleOnOnline ? scheduleOnOnline = false : cancelComposerAction()"
            >×</button>
          </div>
          <div v-if="audioRecording || audioRecordingPending" class="audio-recording-status" role="status">
            <span class="audio-recording-pulse" aria-hidden="true"></span>
            <span>{{ audioRecordingPending ? 'Waiting for microphone…' : `Recording ${formatRecordingDuration(recordingSeconds)} · tap stop to send` }}</span>
            <button v-if="audioRecording" type="button" @click="cancelAudioRecording">Cancel</button>
          </div>
          <div
            v-if="scheduledMessages.filter(item => item.conversation === activeConversation.id).length"
            class="scheduled-message-list"
          >
            <span>Waiting for {{ activeName }}</span>
            <button
              v-for="scheduled in scheduledMessages.filter(item => item.conversation === activeConversation.id)"
              :key="scheduled.id"
              type="button"
              class="scheduled-message-item"
              :title="scheduled.content"
              @click="cancelScheduledMessage(scheduled.id)"
            >
              <small>{{ scheduled.content }}</small>
              <span aria-label="Cancel scheduled message">×</span>
            </button>
          </div>
          <div v-if="selectedAttachments.length" class="selected-attachments" aria-label="Attachments to send">
            <div v-for="attachment in selectedAttachments" :key="attachment.id" class="selected-attachment">
              <img
                v-if="isPreviewableImage(attachment.file.type)"
                :src="attachment.previewUrl"
                :alt="attachment.file.name"
              />
              <video
                v-else-if="isPreviewableVideo(attachment.file.type)"
                :src="attachment.previewUrl"
                :aria-label="attachment.file.name"
                muted
                preload="metadata"
              ></video>
              <span v-else class="selected-file-icon" aria-hidden="true">↧</span>
              <span class="selected-attachment-name" :title="attachment.file.name">{{ attachment.file.name }}</span>
              <button
                type="button"
                :aria-label="`Remove ${attachment.file.name}`"
                :disabled="sendingMessage"
                @click="removeSelectedAttachment(attachment.id)"
              >×</button>
            </div>
          </div>
          <div class="composer-main">
            <div class="composer-attachment">
              <button
                type="button"
                class="attachment-toggle"
                aria-label="Add photos, videos, or files"
                aria-haspopup="menu"
                :aria-expanded="attachmentPickerOpen"
                :disabled="editingMessageId || audioRecording || audioRecordingPending || sendingMessage || photoCameraPending"
                @click="toggleAttachmentPicker"
              >
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M4 7h3l1.5-2h7L17 7h3a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2Z" />
                  <circle cx="12" cy="13" r="3.5" />
                </svg>
              </button>
              <div v-if="attachmentPickerOpen" class="attachment-picker-panel" role="menu" aria-label="Add an attachment">
                <button type="button" role="menuitem" @click="openPhotoCamera">Take a photo</button>
                <button type="button" role="menuitem" @click="chooseAttachmentSource('media')">Photos &amp; videos</button>
                <button type="button" role="menuitem" @click="chooseAttachmentSource('files')">Browse files</button>
              </div>
              <input ref="mediaFileInput" class="attachment-input" type="file" accept="image/*,video/mp4,video/webm,video/quicktime" multiple @change="handleAttachmentSelection" />
              <input ref="generalFileInput" class="attachment-input" type="file" multiple @change="handleAttachmentSelection" />
            </div>
            <textarea
              ref="composerInput"
              v-model="messageText"
              rows="1"
              aria-label="Message"
              autocomplete="off"
              :disabled="audioRecording || audioRecordingPending"
              @input="handleComposerInput"
              @keydown="handleComposerKeydown"
            ></textarea>
            <button type="submit" :disabled="sendingMessage || audioRecording || audioRecordingPending" :aria-label="editingMessageId ? 'Save message' : 'Send message'" @pointerdown.prevent>{{ sendingMessage ? '…' : editingMessageId ? '✓' : '➤' }}</button>
            <button
              type="button"
              class="schedule-send-button"
              :class="{ active: scheduleOnOnline }"
              :disabled="editingMessageId || selectedAttachments.length || sendingMessage || audioRecording || audioRecordingPending || !activePresence || activePresence.is_online"
              :aria-label="scheduleOnOnline ? 'Cancel send when online' : 'Schedule message until recipient is online'"
              :title="scheduleOnOnline ? 'Send when online is enabled' : 'Send when recipient is online'"
              @click="scheduleOnOnline = !scheduleOnOnline"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <circle cx="12" cy="12" r="8.5" />
                <path d="M12 7.5v5l3.2 2" />
              </svg>
            </button>
            <button
              type="button"
              class="audio-record-button"
              :class="{ recording: audioRecording }"
              :disabled="sendingMessage || audioRecordingPending || selectedAttachments.length"
              :aria-label="audioRecording ? 'Stop and send voice message' : 'Record voice message'"
              :title="audioRecording ? 'Stop and send voice message' : 'Record voice message'"
              @click="toggleAudioRecording"
            >
              <svg v-if="audioRecording" viewBox="0 0 24 24" aria-hidden="true">
                <rect class="audio-stop-icon" x="7" y="7" width="10" height="10" rx="1" />
              </svg>
              <svg v-else viewBox="0 0 24 24" aria-hidden="true">
                <rect x="9" y="2" width="6" height="12" rx="3" />
                <path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3m-4 0h8" />
              </svg>
            </button>
          </div>
        </form>
      </section>
    </section>

    <div v-if="callState" class="call-overlay" role="dialog" aria-modal="true" :aria-label="`${callType === 'video' ? 'Video' : 'Voice'} call`">
      <video
        v-if="callType === 'video'"
        ref="remoteVideo"
        class="call-video remote"
        autoplay
        playsinline
      ></video>
      <video
        v-if="callType === 'video' && callState !== 'incoming'"
        ref="localVideo"
        class="call-video local"
        autoplay
        muted
        playsinline
      ></video>
      <div class="call-card" :class="{ 'video-call': callType === 'video' }">
        <div class="call-avatar">{{ avatarInitials(activeAvatarPerson) }}</div>
        <h2>{{ activeName }}</h2>
        <p v-if="callState === 'incoming'">Incoming {{ callType }} call</p>
        <p v-else-if="callState === 'outgoing'">Calling…</p>
        <p v-else>Connected</p>
        <div v-if="callState === 'incoming'" class="call-actions incoming">
          <button type="button" class="call-action decline" aria-label="Decline call" @click="declineCall">✕</button>
          <button type="button" class="call-action accept" aria-label="Accept call" @click="acceptCall">✓</button>
        </div>
        <div v-else class="call-actions">
          <button type="button" class="call-action" :class="{ active: callMuted }" :aria-label="callMuted ? 'Unmute microphone' : 'Mute microphone'" @click="toggleCallMute">
            {{ callMuted ? 'Unmute' : 'Mute' }}
          </button>
          <button type="button" class="call-action decline" aria-label="End call" @click="endCall('ended')">End</button>
          <button
            v-if="callType === 'video'"
            type="button"
            class="call-action"
            :class="{ active: callCameraOff }"
            :aria-label="callCameraOff ? 'Turn camera on' : 'Turn camera off'"
            @click="toggleCallCamera"
          >{{ callCameraOff ? 'Camera on' : 'Camera off' }}</button>
        </div>
      </div>
    </div>

    <div v-if="photoCameraOpen" class="modal-backdrop camera-capture-backdrop" @click.self="closePhotoCamera">
      <section
        class="modal-card camera-capture-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="camera-capture-title"
      >
        <h2 id="camera-capture-title">Take a photo</h2>
        <video
          ref="cameraPreview"
          class="camera-capture-video"
          autoplay
          muted
          playsinline
          @loadedmetadata="cameraReady = true"
        ></video>
        <div class="modal-actions">
          <button type="button" class="secondary-button" @click="closePhotoCamera">Cancel</button>
          <button type="button" class="primary" :disabled="!cameraReady" @click="capturePhoto">Take photo</button>
        </div>
      </section>
    </div>

    <div v-if="profileDialogOpen" class="modal-backdrop" @click.self="closeProfileDialog">
      <form class="modal-card profile-modal" role="dialog" aria-modal="true" aria-labelledby="profile-dialog-title" @submit.prevent="saveProfile">
        <h2 id="profile-dialog-title">Your profile</h2>
        <p>Your username is used to sign in and find you.</p>
        <label class="modal-label">
          Username
          <input v-model="profileUsername" maxlength="150" autocomplete="username" autocapitalize="none" spellcheck="false" required />
        </label>
        <div class="profile-password-fields">
          <button
            type="button"
            class="profile-password-toggle"
            :aria-expanded="passwordChangeOpen"
            @click="togglePasswordChange"
          >
            <span>Change password</span>
            <span aria-hidden="true">{{ passwordChangeOpen ? '−' : '+' }}</span>
          </button>
          <div v-if="passwordChangeOpen" class="password-change-inputs">
            <label class="modal-label">
              Current password
              <input v-model="currentPassword" type="password" autocomplete="current-password" />
            </label>
            <label class="modal-label">
              New password
              <input v-model="newPassword" type="password" autocomplete="new-password" />
            </label>
            <label class="modal-label">
              Confirm new password
              <input v-model="confirmPassword" type="password" autocomplete="new-password" />
            </label>
          </div>
        </div>
        <p v-if="profileError" class="error" role="alert">{{ profileError }}</p>
        <div class="modal-actions">
          <button type="button" class="secondary-button" @click="closeProfileDialog">Cancel</button>
          <button type="submit" class="primary">Save changes</button>
        </div>
      </form>
    </div>

    <div v-if="deleteMessageTarget" class="modal-backdrop" @click.self="deleteMessageTarget = null">
      <section class="modal-card" role="dialog" aria-modal="true" aria-labelledby="delete-message-title">
        <h2 id="delete-message-title">Delete this message?</h2>
        <p>Choose whether to remove it just for you or for everyone in the conversation.</p>
        <div class="modal-actions delete-actions">
          <button type="button" class="secondary-button" @click="deleteMessageTarget = null">Cancel</button>
          <button type="button" class="secondary-button" @click="deleteMessageFor('hide')">Hide for me</button>
          <button type="button" class="danger-button" @click="deleteMessageFor('everyone')">Delete for everyone</button>
        </div>
      </section>
    </div>
  </main>
</template>
