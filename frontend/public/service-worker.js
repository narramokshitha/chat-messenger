self.addEventListener('push', event => {
  let payload = {}
  try {
    payload = event.data?.json() || {}
  } catch {
    payload = { body: event.data?.text() || '' }
  }

  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
    if (windows.some(client => client.visibilityState === 'visible')) return

    await self.registration.showNotification(payload.title || 'Chat Messenger', {
      body: payload.body || 'You have a new message.',
      icon: '/favicon.svg',
      badge: '/favicon.svg',
      tag: payload.tag || 'chat-message',
      renotify: true,
      data: { url: payload.url || '/' },
    })
  })())
})

self.addEventListener('notificationclick', event => {
  event.notification.close()
  event.waitUntil((async () => {
    const requestedUrl = new URL(event.notification.data?.url || '/', self.location.origin)
    const targetUrl = requestedUrl.origin === self.location.origin
      ? requestedUrl
      : new URL('/', self.location.origin)
    const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
    for (const client of windows) {
      if (new URL(client.url).origin === self.location.origin) {
        await client.navigate(targetUrl.href)
        await client.focus()
        return
      }
    }
    await self.clients.openWindow(targetUrl.href)
  })())
})
