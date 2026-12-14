// Only the trusted bridge injects this marker. Pages stays completely offline.
let bridge = document.querySelector('meta[name=bridge]')?.content;
const labels = {
  connecting: ['Подключение…','Connecting…'],
  ok: ['Вход выполнен','Signed in'],
  credentials: ['Логин или пароль отклонён. Проверьте пароль приложения и доступ к почте.','Sign-in rejected. Check your username, app password and mail access.'],
  refused: ['Сервер отказал в доступе. Проверьте разрешения почтового клиента.','Server refused access. Check mail client permissions.'],
  inbox: ['Вход выполнен, но папка «Входящие» недоступна.','Signed in, but INBOX is unavailable.'],
  network: ['Ошибка сети. Проверьте интернет и доступ к серверу.','Network error. Check connectivity.'],
  timeout: ['Сервер не ответил вовремя. Повторите позже.','Server timed out. Try again later.'],
  tls: ['Ошибка TLS. Проверьте дату и сертификаты системы.','TLS error. Check system time and certificates.'],
  internal: ['Ошибка проверки почты. Перезапустите MailChat.','Mail check failed. Restart MailChat.'],
  pairing: ['Проверьте код подключения.','Check the pairing code.'],
  bridgeError: ['Нет связи с MailChat. Проверьте окно запуска и обновите страницу.','Check the MailChat launcher and reload the page.'],

  connect: ['Подключить почту','Connect mail'], disconnect: ['Отключить','Disconnect'],
  address: ['Почтовый адрес','Email address'], password: ['Пароль приложения','App password'],
  code: ['Код с компьютера','Pairing code'], peer: ['Адрес собеседника','Peer email'],
  warning: ['Только тестовые ящики. История на сервере. Нет сквозного шифрования и проверки отправителя.',
            'Test accounts only. History on server. No end-to-end encryption or sender verification.'],
  auth: ['Проверьте адрес, пароль приложения, доступ к почте и код подключения.',
         'Check address, app password, mail access and pairing code.'],
  invalid: ['Проверьте адрес или текст сообщения.','Check address or message text.'],
  upload: ['Принято SMTP · ожидает синхронизации','SMTP accepted · sync pending'],
  keep: ['История офлайн на этом устройстве (без шифрования)','Offline history on this device (unencrypted)'],
  local: ['Офлайн · только чтение','Offline · read only'],
  cacheError: ['Офлайн-копия недоступна','Offline copy unavailable'],
  offline: ['Не удалось обновить почту','Mail sync failed'],
  sending: ['Отправляется','Sending'], accepted: ['Принято SMTP','Accepted by SMTP'],
  received: ['Получено по IMAP','Received via IMAP'], rejected: ['Отклонено SMTP','Rejected by SMTP'],
  uncertain: ['Результат неизвестен. Проверьте ящик перед повтором.','Outcome unknown. Check mailbox before retrying.'],
  smtp_error: ['Не отправлено','Not sent'], expired: ['Сеанс завершён','Session ended']
};
const label = key => labels[key][language === 'en' ? 1 : 0];
let owner = '', threads = {}, syncing = false, generation = 0, revision = 0;
const pending = new Map();

// IndexedDB contains a single opted-in snapshot for this browser profile.
// Never persist the cookie, the bridge token or any form fields.
function snapshot(operation, value) {
  return new Promise((resolve,reject) => {
    const open = indexedDB.open('mailchat-history',1);
    open.onupgradeneeded = () => open.result.createObjectStore('local');
    open.onerror = () => reject(open.error);
    open.onsuccess = () => {
      const db = open.result;
      const tx = db.transaction('local', operation==='read'?'readonly':'readwrite');
      const store = tx.objectStore('local');
      const result = operation==='read' ? store.get('history') :
        operation==='clear' ? store.clear() : store.put(value,'history');
      tx.oncomplete = () => { db.close(); resolve(result.result); };
      tx.onabort = () => { db.close(); reject(tx.error); };
    };
  });
}

let cachedOnly = false, keepHistory = false;
function cacheError() {
  document.querySelector('header .accent').textContent = label('cacheError');
}

async function resume() {
  if (bridge==='offline') {
    const response = await fetch('/', {cache:'no-store'});
    const html = new DOMParser().parseFromString(await response.text(),'text/html');
    const fresh = html.querySelector('meta[name=bridge]')?.content;
    if (!fresh || fresh==='offline') throw Error('offline');
    bridge = fresh;
  }
  return api('session');
}

async function api(action, fields = {}) {
  const response = await fetch('/api/chat', {
    method:'POST', redirect:'error', headers:{'X-MailChat-Token':bridge},
    body:new URLSearchParams({action,account:owner,...fields})
  });
  if (action==='login' && response.status===401 && response.headers.get('Content-Type')?.includes('application/json')) {
    return response.json();
  }
  if (!response.ok) throw new Error(String(response.status));
  return response.json();
}

function mailRows(root, query) {
  if (!owner) {
    row(root,label('connect'),label('warning'),()=>$('profile').click());
    return;
  }
  for (const [peer, items] of Object.entries(threads)) {
    if (peer.includes(query)) row(root,peer,items.at(-1)?.body || '',()=>openMail(peer));
  }
}

function openMail(peer) {
  $('message').value = '';
  active = {mail:true,id:peer};
  spaceParent = null;
  show('chat',peer);
  $('form').hidden = cachedOnly;
  renderMail(true);
}

function renderMail(force=false) {
  const detail = $('detail');
  const atBottom = detail.scrollHeight-detail.scrollTop-detail.clientHeight < 48;
  const offset = detail.scrollTop;
  const items = threads[active.id] || [];
  const nodes = [el('p',label('warning'),'notice')];
  for (const item of [...items, ...pending.values()]) {
    if (item.peer !== active.id || (pending.get(item.mid) === item && items.some(m=>m.mid===item.mid))) continue;
    const bubble = el('div',item.body,item.state==='received'?'bubble incoming':'bubble');
    bubble.append(el('small',label(item.pending ? 'upload' : item.state)));
    nodes.push(bubble);
  }
  detail.replaceChildren(...nodes);
  detail.scrollTop = force || atBottom ? detail.scrollHeight : offset;
}

function refresh() {
  if (active?.mail) renderMail();
  else if (view==='home' && tab==='chats') home();
}

function resetMail(account='') {
  generation++;
  cachedOnly = false;
  owner = account;
  threads = {};
  pending.clear();
  $('detail').replaceChildren();
  $('search').value = '';
  document.querySelector('header .accent').textContent = account || document.querySelector('meta[name=version]').content;
  $('connect').hidden = !!owner;
  $('authStatus').replaceChildren();
  $('mailSetup').hidden = !owner;
  $('mailSetup').textContent = label('disconnect');
  $('mailHint').textContent = account || label('warning');
  home();
}

async function update(action, fields={}) {
  const session = generation, request = ++revision;
  try {
    const data = await api(action,fields);
    if (session !== generation || data.account !== owner) return false;
    // A slow IMAP response may arrive after an SMTP update (or vice versa).
    if (request === revision) {
      threads = data.chats;
      refresh();
      if (keepHistory) {
        try { await snapshot('write',{account:owner,chats:threads}); }
        catch { cacheError(); return false; }
      }
    } else if (action !== 'history') {
      await update('history');
    }
    return true;
  } catch (error) {
    if (session !== generation) return false;
    if (['401','403'].includes(error.message)) {
      keepHistory = false;
      await snapshot('clear').catch(cacheError);
      resetMail();
      alert(label('expired'));
    } else if (error.message === '400') {
      alert(label('invalid'));
    } else if (action==='send') {
      const item = pending.get(fields.id);
      if (item) item.state = 'uncertain';
      refresh();
      return false;
    } else {
      document.querySelector('header .accent').textContent = label('offline');
    }
    return false;
  }
}

async function sync() {
  if (!owner || syncing || document.hidden) return;
  syncing = true;
  try {
    if (cachedOnly) {
      try {
        const session = await resume();
        if (session.account !== owner) return location.reload();
        cachedOnly = false;
        if (active?.mail) $('form').hidden = false;
      } catch (error) {
        if (['401','403'].includes(error.message)) location.reload();
        return;
      }
    }
    if (await update('sync')) document.querySelector('header .accent').textContent = owner;
    else if (owner) await update('history');
  } finally { syncing = false; }
}

async function addPeer() {
  if (cachedOnly) return alert(label('local'));
  if (!owner) return $('profile').click();
  const peer = prompt(label('peer'))?.trim().toLowerCase();
  if (peer && await update('add',{peer}) && view==='home' && tab==='chats') openMail(peer);
}

async function sendMail(text) {
  const peer = active.id, id = crypto.randomUUID();
  const item = {peer,mid:id,body:text,state:'sending'};
  pending.set(id,item);
  $('message').value = '';
  renderMail(true);
  const sent = await update('send',{peer,id,text});
  if (!sent && item.state !== 'uncertain' && active?.id === peer && !$('message').value) {
    $('message').value = text;
  }
  if (item.state !== 'uncertain') pending.delete(id);
  refresh();
}

async function initMail() {
  $('demoHint').hidden = true;
  const form = $('connect');
  const status = el('div');
  status.id = 'authStatus';
  status.setAttribute('role','status');
  form.after(status);
  for (const key of ['address','password','code']) {
    if (key==='code' && location.protocol!=='https:') continue;
    const input = el('input');
    input.type = key==='address'?'email':'password';
    input.placeholder = label(key);
    input.name = key;
    input.autocomplete = 'off';
    input.required = true;
    form.append(input);
  }
  const opt = el('input');
  opt.type = 'checkbox';
  if ('serviceWorker' in navigator && 'indexedDB' in window) {
    const line = el('label');
    line.append(opt,' ',label('keep'));
    form.append(line);
    navigator.serviceWorker.register('/offline-worker.js').catch(() => {
      opt.disabled = true;
      cacheError();
    });
  }
  const button = el('button',label('connect'),'primary');
  form.append(button);
  form.onsubmit = async event => {
    event.preventDefault();
    const fields = Object.fromEntries(new FormData(form));
    const remember = opt.checked;
    form.elements.password.value = '';
    for (const control of form.elements) control.disabled = true;
    button.textContent = label('connecting');
    status.replaceChildren(el('progress'));
    try {
      if (bridge==='offline') {
        await resume().catch(error => { if (error.message!=='401') throw error; });
      }
      const data = await api('login',fields);
      const lines = ['imap','smtp'].map(key =>
        el('p',key.toUpperCase()+' · '+label(data.auth[key])));
      if (!data.account) {
        status.replaceChildren(...lines);
        status.scrollIntoView({block:'nearest'});
        return;
      }
      form.reset();
      await snapshot('clear').catch(cacheError);
      keepHistory = remember;
      resetMail(data.account);
      status.replaceChildren(...lines);
      tab='chats';
      home();
      await update('history');
      sync();
    } catch (error) {
      status.textContent = label(error.message==='400' ? 'auth' : error.message==='401' ? 'pairing' : 'bridgeError');
      status.scrollIntoView({block:'nearest'});
    } finally {
      button.textContent = label('connect');
      for (const control of form.elements) control.disabled = false;
    }
  };
  $('mailSetup').onclick = async () => {
    if (cachedOnly) {
      // The HttpOnly cookie still belongs to the bridge. Do not claim logout.
      alert(label('offline'));
      return;
    }
    try { await api('logout'); }
    catch (error) { if (error.message!=='401') return alert(label('offline')); }
    keepHistory = false;
    await snapshot('clear').catch(cacheError);
    resetMail();
  };
  window.addEventListener('offline', () => {
    if (!owner) return;
    cachedOnly = true;
    if (active?.mail) $('form').hidden = true;
    document.querySelector('header .accent').textContent = label('local');
  });
  const saved = await snapshot('read').catch(() => null);
  try {
    const session = await resume();
    resetMail(session.account);
    keepHistory = saved?.account === owner;
    if (keepHistory) { threads = saved.chats; refresh(); }
    else if (saved) await snapshot('clear').catch(cacheError);
    await update('history');
    sync();
  } catch (error) {
    if (saved && !['401','403'].includes(error.message)) {
      resetMail(saved.account);
      cachedOnly = keepHistory = true;
      threads = saved.chats;
      document.querySelector('header .accent').textContent = label('local');
      refresh();
    } else {
      resetMail();
      if (saved) await snapshot('clear').catch(cacheError);
    }
  }
  setInterval(sync,20000);
  window.addEventListener('online', () => {
    sync();
    // The worker or an in-flight request may still be offline on the first event.
    for (const delay of [1000, 3500]) {
      setTimeout(() => { if (cachedOnly || document.querySelector('header .accent').textContent===label('offline')) sync(); },delay);
    }
  });
  document.addEventListener('visibilitychange',sync);
  window.addEventListener('pageshow', event => {
    if (event.persisted) location.reload();
  });
}
initLanguage();
if (bridge) initMail();
else home();
