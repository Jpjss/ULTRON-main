(() => {
  const box = document.getElementById('desktop');
  const find = selector => box.querySelector(selector);
  const screen = find('canvas'), controls = find('div'), status = find('output');
  const ctx = screen.getContext('2d'), info = find('small');
  const monitor = find('#desktopMonitor');
  const showDesktop = find('#showPcDesktop');
  let selected = 0, switching = false, failed = 0, uncertain = 0;
  let attempts = 0, resume = false, desired = 0, healthySince = 0;
  let socket, timer, generation = 0, pending, frames = 0, sent = 0, confirmed = 0;
  function progress() {
    info.textContent = 'Quadros ' + frames + ' · OK ' + confirmed + ' · Recusados ' + failed +
      (uncertain ? ' · Sem confirmação ' + uncertain : '') +
      ' · Pendentes ' + Math.max(0, sent-confirmed-failed-uncertain);
  }
  function discard() {
    if (!pending) return;
    clearTimeout(pending.timer);
    URL.revokeObjectURL(pending.url);
    pending = null;
  }
  function render(blob, ws) {
    if (pending) return;
    const image = new Image();
    const job = pending = {url:URL.createObjectURL(blob)};
    job.timer = setTimeout(() => { if (pending === job) discard(); }, 1500);
    image.onerror = () => { if (pending === job) discard(); };
    image.onload = () => {
      if (pending !== job || socket !== ws) return;
      try {
        if (screen.width !== image.naturalWidth || screen.height !== image.naturalHeight) {
          screen.width = image.naturalWidth;
          screen.height = image.naturalHeight;
        }
        ctx.drawImage(image, 0, 0);
        frames++;
        if (!healthySince) healthySince = Date.now();
        if (Date.now()-healthySince > 15000) attempts = 0;
        progress();
        timeout(9000);
      } finally { discard(); }
    };
    image.src = job.url;
  }
  function stop(message) {
    clearTimeout(timer);
    healthySince = 0;
    const old = socket;
    socket = null;
    old?.close();
    controls.hidden = true;
    showDesktop.style.outline = '';
    monitor.hidden = true;
    selected = 0;
    switching = false;
    discard();
    screen.width = screen.height = 0;
    frames = sent = confirmed = failed = uncertain = 0;
    info.textContent = '';
    find('input').value = '';
    generation++;
    status.textContent = message;
  }
  function recover(message) {
    if (!resume || !box.open || document.hidden || attempts >= 4) {
      stop(message);
      return;
    }
    attempts++;
    stop('Reconectando… ' + attempts + '/4');
    timer = setTimeout(() => {
      if (box.open && !document.hidden) connect(true);
    }, attempts*1500);
  }
  function timeout(ms) {
    clearTimeout(timer);
    timer = setTimeout(() => recover('Tempo esgotado. Toque em Reconectar.'), ms);
  }
  async function connect(retry = false) {
    if (!retry) { attempts = 0; resume = false; desired = 0; }
    document.getElementById('pc').close();
    stop('Identificando navegador…');
    if (!box.open) box.showModal();
    const id = generation;
    timeout(15000);
    try {
      const response = await fetch('/api/desktop-browser', {method:'POST',headers:_authHeader()});
      if (response.status === 401) {
        if (id === generation) stop('Entre novamente.');
        return;
      }
      if (!response.ok) throw Error();
    } catch {
      if (id === generation) recover('Falha ao identificar aparelho. Entre novamente.');
      return;
    }
    if (id !== generation || !box.open) return;
    const ws = socket = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws/desktop');
    timeout(retry ? 10000 : 38000);
    ws.onopen = () => { if (ws === socket) ws.send(_authToken); };
    ws.onclose = e => {
      if (ws === socket && ([1006,1011,4008,4010].includes(e.code) || (retry && e.code === 4009))) {
        recover('Conexão interrompida. Toque em Reconectar.');
        return;
      }
      if (ws === socket) stop(({4001:'Entre novamente.',4009:'PC ocupado ou Sentinela ativo.',
        4010:'Falha ao capturar a tela. Reconecte.',4008:'Conexão interrompida. Reconecte.',
        4003:'Sem autorização do PC.'})[e.code] || 'Sessão encerrada.');
    };
    ws.onmessage = e => {
      if (ws !== socket) return;
      if (typeof e.data === 'string') {
        const data = JSON.parse(e.data);
        if (data.still) {
          if (ws.readyState === 1) ws.send('next:lite');
          return;
        }
        if (Number.isInteger(data.monitor)) {
          selected = data.monitor;
          desired = selected;
          switching = false;
          monitor.disabled = false;
          return;
        }
        if (data.uncertain) {
          uncertain++;
          progress();
          status.textContent = 'Mouse a ' + data.uncertain + ' px do toque. Confira o PC.';
          return;
        }
        if (data.ack) {
          confirmed++;
          progress();
          showDesktop.style.outline = '';
          status.textContent = data.desktop ? 'Selecione um aplicativo na barra de tarefas.' : 'Controle ativo';
          return;
        }
        if (data.pair) {
          resume = false;
          timeout(35000);
          status.textContent = 'Confira no PC e cadastre uma vez. Código ' + data.pair;
          return;
        }
        if (data.error) {
          if (data.protected) showDesktop.style.outline = '2px solid #ffc266';
          failed++;
          progress();
          status.textContent = data.error;
          return;
        }
        timeout(16000);
        controls.hidden = data.mode !== 'control';
        resume = !controls.hidden;
        monitor.replaceChildren();
        (data.screens || []).forEach((size,i) => monitor.add(new Option('Tela ' + (i+1) + ' · ' + size, i)));
        monitor.hidden = monitor.length < 2;
        monitor.disabled = false;
        if (retry && desired > 0 && desired < monitor.length) {
          monitor.value = String(desired);
          monitor.onchange();
        }
        status.textContent = controls.hidden ? 'Somente visualização' : 'Toque na tela para controlar';
        return;
      }
      if (ws.readyState === 1) ws.send('next:lite');
      if (!switching) render(e.data, ws);
    };
  }
  document.getElementById('shareScreen').onclick = () => connect();
  find('#retryScreen').onclick = () => connect();
  function send(action) {
    if (!socket || socket.readyState !== 1 || controls.hidden || switching || socket.bufferedAmount > 8192) return false;
    action.monitor = selected;
    action.id = ++sent;
    socket.send(JSON.stringify(action));
    progress();
    return true;
  }
  monitor.onchange = () => {
    if (!send({type:'monitor',index:Number(monitor.value)})) {
      monitor.value = String(selected);
      return;
    }
    switching = monitor.disabled = true;
    discard();
    screen.width = screen.height = 0;
  };
  function tap(e) {
    const r = screen.getBoundingClientRect();
    if (!r.width || !r.height) return;
    send({type:controls.querySelector('select').value,x:(e.clientX-r.left)/r.width,y:(e.clientY-r.top)/r.height});
  }
  // iOS can cancel pointerup when a gesture scrolls the surrounding dialog.
  let finger, lastTouch = -Infinity;
  screen.addEventListener('touchstart', e => {
    finger = e.touches.length === 1 ? e.touches[0] : null;
  }, {passive:true});
  screen.addEventListener('touchcancel', () => { finger = null; });
  screen.addEventListener('touchend', e => {
    lastTouch = performance.now();
    const start = finger, end = e.changedTouches[0];
    finger = null;
    if (!start || !end || e.touches.length || start.identifier !== end.identifier) return;
    if (Math.hypot(start.clientX-end.clientX, start.clientY-end.clientY) > 12) return;
    if (e.cancelable) e.preventDefault();
    tap(end);
  }, {passive:false});
  screen.onclick = e => { if (performance.now()-lastTouch > 800) tap(e); };
  showDesktop.onclick = () => {
    if (send({type:'show_desktop'})) status.textContent = 'Minimizando janelas…';
  };
  for (const button of controls.querySelectorAll('[data-key],[data-scroll]')) {
    const {key,scroll} = button.dataset;
    button.type = 'button';
    button.onclick = () => {
      if (!send(key ? {type:'key',key} : {type:'scroll',delta:Number(scroll)}))
        status.textContent = 'Comando não enviado. Verifique a conexão.';
    };
  }
  find('form').onsubmit = e => {
    e.preventDefault();
    const input = find('input');
    if (input.value && send({type:'text',text:input.value})) input.value = '';
  };
  find('#endScreen').onclick = () => box.close();
  box.onclose = () => stop('');
  window.addEventListener('pagehide', () => stop('Sessão encerrada.'));
  document.addEventListener('visibilitychange', () => { if (document.hidden) stop('Sessão encerrada.'); });
})();
