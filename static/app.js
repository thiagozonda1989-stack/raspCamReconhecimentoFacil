const get = (id) => document.getElementById(id);
const token = document.querySelector('meta[name="raspcam-token"]').content;
const cameraForm = get('camera-form');
const peopleForm = get('people-form');
let initialized = false;

function tab(name) {
  for (const section of document.querySelectorAll('main > section')) {
    section.hidden = section.id !== name;
  }
  for (const button of document.querySelectorAll('[data-tab]')) {
    if (button.dataset.tab === name) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  }
}

for (const button of document.querySelectorAll('[data-tab],[data-go]')) {
  button.addEventListener('click', () => tab(button.dataset.tab || button.dataset.go));
}

async function send(path, method, body) {
  const response = await fetch(path, { method, body, headers: { 'X-RaspCam-Token': token } });
  if (response.status === 403) throw new Error('Recarregue o painel e tente novamente.');
  return response.json();
}

function line(parent, title, subtitle) {
  const item = document.createElement('li');
  const strong = document.createElement('strong');
  strong.textContent = title;
  item.append(strong);
  if (subtitle) {
    const detail = document.createElement('small');
    detail.textContent = subtitle;
    item.append(detail);
  }
  parent.append(item);
  return item;
}

async function refresh() {
  const response = await fetch('/api/status');
  if (!response.ok) throw new Error('Painel indisponível');
  const data = await response.json();
  get('health').textContent = data.camera;
  get('health').dataset.online = String(data.camera === 'Vídeo online');
  get('onboarding').hidden = Boolean(data.config && data.people.length);
  get('camera-title').textContent = data.config?.name || 'Imagem da câmera';
  get('motor').textContent = 'Reconhecimento: ' + data.motor;
  get('mail-status').textContent = data.email ? 'E-mail configurado' : 'Alertas disponíveis no painel';
  get('no-video').hidden = data.preview;
  get('preview').hidden = !data.preview;
  if (data.preview && !get('painel').hidden && !document.hidden) {
    get('preview').src = '/api/preview?t=' + Date.now();
  } else if (!data.preview) {
    get('preview').removeAttribute('src');
  }
  if (!initialized) {
    if (data.config) {
      for (const [key, value] of Object.entries(data.config)) cameraForm.elements.namedItem(key).value = value;
    }
    initialized = true;
  }
  const discovery = get('discovery-result');
  if (!discovery.textContent && data.addresses.length) {
    discovery.textContent = discoveryText(data.addresses);
  }
  const events = get('events');
  events.replaceChildren();
  for (const event of data.events) {
    const date = new Date(event.created * 1000).toLocaleString('pt-BR');
    line(events, event.name, [event.camera, date, event.status].join(' · '));
  }
  if (!data.events.length) line(events, 'Nenhum alerta registrado.');
  const list = get('people-list');
  // Preserve focus and buttons while the list contents are unchanged.
  const signature = JSON.stringify(data.people);
  if (signature !== list.dataset.signature) {
    list.dataset.signature = signature;
    list.replaceChildren();
    for (const person of data.people) {
      const item = line(list, person.name, person.photos + ' foto(s) de referência');
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'secondary';
      button.textContent = 'Excluir';
      button.addEventListener('click', async () => {
        if (!confirm('Excluir este cadastro e os alertas associados?')) return;
        await run(button, get('people-result'), async () => {
          const result = await send('/api/people/' + person.id, 'DELETE');
          get('people-result').textContent = result.message || result.error;
          await refresh();
        });
      });
      item.append(button);
    }
    if (!data.people.length) line(list, 'Nenhuma pessoa cadastrada.');
  }
}

async function run(button, output, action) {
  button.disabled = true;
  output.textContent = 'Aguarde…';
  try {
    await action();
  } catch (error) {
    output.textContent = error instanceof TypeError ? 'Sem comunicação com o Raspberry.' : error.message;
  } finally {
    button.disabled = false;
  }
}

function discoveryText(addresses) {
  return addresses.length
    ? 'IPs encontrados: ' + addresses.join(', ') + '. Use o IP desejado na URL RTSP abaixo.'
    : 'Nenhuma resposta ONVIF. Você pode inserir a URL RTSP manualmente.';
}

get('discover').addEventListener('click', (event) => {
  const result = get('discovery-result');
  run(event.currentTarget, result, async () => {
    const data = await send('/api/discover', 'POST');
    result.textContent = data.error || discoveryText(data.addresses);
  });
});

cameraForm.addEventListener('submit', (event) => {
  event.preventDefault();
  const result = get('camera-result');
  run(event.submitter, result, async () => {
    const data = await send('/api/camera', 'POST', new FormData(cameraForm));
    result.textContent = data.message || data.error;
    if (data.message) cameraForm.elements.namedItem('url').value = '';
  });
});

peopleForm.addEventListener('submit', (event) => {
  event.preventDefault();
  const result = get('people-result');
  const rejected = get('rejected');
  rejected.replaceChildren();
  run(event.submitter, result, async () => {
    const data = await send('/api/people', 'POST', new FormData(peopleForm));
    result.textContent = data.message || data.error;
    for (const file of data.rejected || []) line(rejected, file.file, file.reason);
    if (data.message) {
      peopleForm.reset();
      await refresh();
    }
  });
});

async function poll() {
  try {
    await refresh();
  } catch {
    get('health').textContent = 'Painel sem conexão';
    get('health').dataset.online = 'false';
    get('preview').hidden = true;
    get('no-video').hidden = false;
  } finally {
    setTimeout(poll, 1400);
  }
}
poll();
