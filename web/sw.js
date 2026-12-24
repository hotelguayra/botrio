// Solo notificaciones: no guarda copias del panel, así siempre se ve lo último
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("push", e => {
  let d = {};
  try { d = e.data.json(); } catch {}
  e.waitUntil(self.registration.showNotification(String(d.titulo || "Bot del río"), {
    body: String(d.texto || ""), icon: "icono-192.png", badge: "icono-192.png", tag: "bot", renotify: true }));
});
self.addEventListener("notificationclick", e => {
  e.notification.close();
  const url = new URL("control.html", self.registration.scope).href;     // siempre el propio panel, nunca lo que venga en el mensaje
  e.waitUntil(self.clients.matchAll({type: "window"}).then(v => {
    const c = v.find(x => x.url.startsWith(url));
    return c ? c.focus() : self.clients.openWindow(url);
  }));
});
