(() => {
  const get = id => document.getElementById(id);
  const panel = get('sentinel'), list = get('incidents'), more = get('older');
  const camera = get('camera'), watch = get('watch'), liveInfo = get('liveInfo');
  const push = get('push'), info = get('pushInfo');
  let socket, generation = 0, cursor = '', registration, subscription, key;

  function clearImage(img) {
    if (img.src.startsWith('blob:')) URL.revokeObjectURL(img.src);
    img.removeAttribute('src');
  }
  function clearEvents() {
    list.querySelectorAll('img').forEach(clearImage);
    list.replaceChildren();
  }
  async function events(older = false) {
    const ticket = ++generation;
    more.hidden = true;
    if (!older) clearEvents();
    try {
      const res = await timedFetch('/api/sentinel' + (older ? '?before='+cursor : ''), {cache:'no-store'});
      if (!res.ok) throw Error();
      const data = await res.json();
      if (!panel.open || generation !== ticket) return;
      if (!data.items.length && !older) list.textContent = 'Nenhuma ocorrência registrada.';
      for (const item of data.items) {
        cursor = item.id;
        const card = document.createElement('article');
        const time = document.createElement('time');
        time.textContent = item.time;
        const text = document.createElement('p');
        text.textContent = item.label || {jpg:'Rosto detectado',activity:'Atividade sem rosto detectado',error:'Falha de captura ou gravação'}[item.kind];
        card.append(time,text);
        list.append(card);
        if (item.kind !== 'jpg') continue;
        const button = document.createElement('button');
        button.textContent = 'Ver foto';
        card.append(button);
        button.onclick = async () => {
          button.disabled = true;
          try {
            const result = await timedFetch('/api/sentinel/photo/'+item.id, {cache:'no-store'});
            if (!result.ok) throw Error();
            const blob = await result.blob();
            if (!card.isConnected || !panel.open) return;
            const img = new Image();
            img.alt = 'Registro de '+item.time;
            img.src = URL.createObjectURL(blob);
            button.replaceWith(img);
          } catch {
            button.textContent = 'Tentar abrir novamente';
            button.disabled = false;
          }
        };
        if (list.firstElementChild === card && !older) button.click();
      }
      more.hidden = !data.more;
    } catch {
      if (generation === ticket) list.append('Não foi possível carregar. Toque em Atualizar.');
    }
  }

  function stop(reason = '') {
    const old = socket;
    socket = null;
    if (old) old.close();
    camera.hidden = true;
    clearImage(camera);
    watch.classList.remove('live');
    watch.textContent = 'Ver ao vivo';
    liveInfo.textContent = reason;
  }
  watch.onclick = () => {
    if (socket) return stop();
    const ws = socket = new WebSocket(socketUrl('/ws/sentinel'));
    watch.textContent = 'Parar câmera';
    watch.classList.add('live');
    liveInfo.textContent = 'Abrindo webcam no PC…';
    ws.onopen = () => { if (socket === ws) ws.send(_authToken); };
    ws.onmessage = e => {
      if (socket !== ws) return;
      clearImage(camera);
      camera.onload = () => {
        if (socket === ws && ws.readyState === WebSocket.OPEN) ws.send('next');
      };
      camera.src = URL.createObjectURL(e.data);
      camera.hidden = false;
      liveInfo.textContent = '● Ao vivo · Sem gravação de vídeo';
    };
    ws.onclose = e => {
      if (socket === ws) stop(({4009:'Câmera ocupada.',4010:'Não foi possível abrir a webcam.',
        4001:'Sessão expirada. Entre novamente.'})[e.code] || 'Transmissão encerrada.');
    };
    ws.onerror = () => { if (socket === ws) stop('Sem conexão com a câmera.'); };
  };
  async function preparePush() {
    if (!('serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window)) {
      info.textContent = 'Para receber alertas, abra o ULTRON pela Tela de Início do iPhone.';
      return;
    }
    try {
      await navigator.serviceWorker.register('/sentinel-sw.js');
      registration = await navigator.serviceWorker.ready;
      subscription = await registration.pushManager.getSubscription();
      const res = await timedFetch('/api/sentinel/key', {});
      if (!res.ok) throw Error();
      const encoded = (await res.json()).key.replace(/-/g,'+').replace(/_/g,'/');
      key = Uint8Array.from(atob(encoded), c => c.charCodeAt(0));
      push.textContent = subscription ? 'Desativar alertas' : 'Ativar alertas';
      get('pushTest').hidden = !subscription;
      push.disabled = false;
    } catch { info.textContent = 'Não foi possível preparar os alertas.'; }
  }
  push.onclick = async () => {
    push.disabled = true;
    const remove = Boolean(subscription);
    let target;
    try {
      target = subscription || await registration.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:key});
      const res = await timedFetch('/api/sentinel/push', {method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({endpoint:target.endpoint,remove})});
      if (!res.ok) throw Error();
      if (remove) await target.unsubscribe();
      subscription = remove ? null : target;
      get('pushTest').hidden = !subscription;
      push.textContent = subscription ? 'Desativar alertas' : 'Ativar alertas';
      info.textContent = subscription ? 'Alertas ativados. Fotos disponíveis somente no painel.' : 'Alertas desativados.';
    } catch {
      if (!remove && target) await target.unsubscribe().catch(()=>{});
      info.textContent = 'Confira a permissão de notificações do ULTRON no iPhone e tente de novo.';
    } finally { push.disabled = false; }
  };
  get('pushTest').onclick = async () => {
    try {
      const r = await timedFetch('/api/sentinel/push', {method:'POST',
        headers:{'Content-Type':'application/json'},
        body:JSON.stringify({endpoint:subscription.endpoint,test:true})});
      if (r.status === 429) {
        info.textContent = 'Aguarde 30 segundos entre testes.';
        return;
      }
      if (!r.ok) throw Error();
      info.textContent = 'Bloqueie o iPhone agora. O PC enviará um alerta em 12 segundos.';
    } catch { info.textContent = 'Não foi possível agendar o alerta.'; }
  };
  window.openSentinel = () => {
    if (pcDialog.open) pcDialog.close();
    if (!panel.open) panel.showModal();
    dismissAlert();
    events();
    preparePush();
  };
  banner.onclick = window.openSentinel;
  more.onclick = () => events(true);
  get('refreshEvents').onclick = () => events();
  panel.onclose = () => { ++generation; stop(); clearEvents(); };
  window.addEventListener('sentinel-update', () => { if (panel.open) events(); });
  window.addEventListener('pagehide', () => stop());
  document.addEventListener('visibilitychange', () => {
    if (document.hidden && panel.open) panel.close();
  });
  navigator.serviceWorker?.addEventListener('message', e => {
    if (e.data === 'sentinela') window.openSentinel();
  });
  if (_authToken && (location.hash === '#sentinela' || sessionStorage.getItem('openSentinel'))) {
    sessionStorage.removeItem('openSentinel');
    window.openSentinel();
  }
})();
