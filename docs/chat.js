// Only the trusted bridge injects this marker. Pages stays completely offline.
const bridge = document.querySelector('meta[name=bridge]')?.content;
const labels = {
  connect: ['Подключить почту','Connect mail'], disconnect: ['Отключить','Disconnect'],
  address: ['Почтовый адрес','Email address'], password: ['Пароль приложения','App password'],
  code: ['Код с компьютера','Pairing code'], peer: ['Адрес собеседника','Peer email'],
  warning: ['Только тестовые ящики. История на сервере. Нет сквозного шифрования и проверки отправителя.',
            'Test accounts only. History on server. No end-to-end encryption or sender verification.'],
  auth: ['Проверьте адрес, пароль приложения, доступ к почте и код подключения.',
         'Check address, app password, mail access and pairing code.'],
  invalid: ['Проверьте адрес или текст сообщения.','Check address or message text.'],
  offline: ['Не удалось обновить почту','Mail sync failed'],
  sending: ['Отправляется','Sending'], accepted: ['Принято SMTP','Accepted by SMTP'],
  received: ['Получено по IMAP','Received via IMAP'], rejected: ['Отклонено SMTP','Rejected by SMTP'],
  uncertain: ['Результат неизвестен. Проверьте ящик перед повтором.','Outcome unknown. Check mailbox before retrying.'],
  smtp_error: ['Не отправлено','Not sent'], expired: ['Сеанс завершён','Session ended']
};
const label = key => labels[key][language === 'en' ? 1 : 0];
let owner = '', threads = {}, syncing = false, generation = 0, revision = 0;
const pending = new Map();

async function api(action, fields = {}) {
  const response = await fetch('/api/chat', {
    method:'POST', redirect:'error', headers:{'X-MailChat-Token':bridge},
    body:new URLSearchParams({action,account:owner,...fields})
  });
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
    bubble.append(el('small',label(item.state)));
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
  owner = account;
  threads = {};
  pending.clear();
  $('detail').replaceChildren();
  $('search').value = '';
  document.querySelector('header .accent').textContent = account || '0.4';
  $('connect').hidden = !!owner;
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
    } else if (action !== 'history') {
      await update('history');
    }
    return true;
  } catch (error) {
    if (session !== generation) return false;
    if (error.message === '401') {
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
    if (await update('sync')) document.querySelector('header .accent').textContent = owner;
    else if (owner) await update('history');
  } finally { syncing = false; }
}

async function addPeer() {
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
  const button = el('button',label('connect'),'primary');
  form.append(button);
  form.onsubmit = async event => {
    event.preventDefault();
    const fields = Object.fromEntries(new FormData(form));
    form.reset();
    button.disabled = true;
    try {
      const data = await api('login',fields);
      resetMail(data.account);
      tab='chats';
      home();
      await update('history');
      sync();
    } catch { $('mailHint').textContent = label('auth'); }
    finally { button.disabled = false; }
  };
  $('mailSetup').onclick = async () => {
    try { await api('logout'); }
    catch (error) { if (error.message!=='401') return alert(label('offline')); }
    resetMail();
  };
  try {
    resetMail((await api('session')).account);
    await update('history');
    sync();
  } catch { resetMail(); }
  setInterval(sync,20000);
  document.addEventListener('visibilitychange',sync);
  window.addEventListener('pageshow', event => {
    if (event.persisted) location.reload();
  });
}
initLanguage();
if (bridge) initMail();
else home();
