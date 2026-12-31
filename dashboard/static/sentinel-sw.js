self.addEventListener('push', event => {
  event.waitUntil(self.registration.showNotification('ULTRON · Sentinela', {
    body: 'Alerta do PC. Toque para consultar as ocorrências.',
    icon: '/ultron.png', tag: 'sentinela'
  }));
});
self.addEventListener('notificationclick', event => {
  event.notification.close();
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({type:'window', includeUncontrolled:true});
    const panel = windows.find(w => new URL(w.url).pathname === '/');
    if (!panel) return self.clients.openWindow('/#sentinela');
    await panel.focus();
    panel.postMessage('sentinela');
  })());
});
