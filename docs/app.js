const $=id=>document.getElementById(id), read=(k,f)=>{try{return JSON.parse(localStorage.getItem(k))??f}catch{return f}},save=(k,v)=>{try{localStorage.setItem(k,JSON.stringify(v))}catch{}};
const localMail = !!document.querySelector('meta[name=bridge]');
let chats=read('mc-chats',localMail?[]:[{id:'alexandra',name:tr('Александра')},{id:'family',name:tr('Семья')},{id:'saved',name:tr('Избранное')}]),spaces=read('mc-spaces',localMail?[]:[{id:'work',name:tr('Работа')},{id:'tech',name:tr('Технологии')},{id:'friends',name:tr('Друзья')}]),messages=read('mc-messages',{}),tab='chats',view='home',active=null,spaceParent=null;
if(!localMail && !messages.alexandra){messages.alexandra=read('mailchat-demo',[]);save('mc-messages',messages)}
const el=(tag,txt,cls)=>{let x=document.createElement(tag);if(txt!=null)x.textContent=txt;if(cls)x.className=cls;return x};
function row(root,name,sub,fn,space=false){let b=el('button',null,'row'+(space?' space':''));let a=el('span',name.slice(0,1).toUpperCase(),'avatar'),d=el('div');d.append(el('strong',name),el('small',sub));b.append(a,d);b.onclick=fn;root.append(b)}
function show(v,title){view=v;for(let s of ['home','detail','settings'])$(s).hidden= s!==(v==='home'?'home':v==='settings'?'settings':'detail');
$('title').textContent=title;
$('back').hidden=v==='home';
$('add').hidden=v!=='home';
$('profile').hidden=v!=='home';
$('nav').hidden=v!=='home';
$('form').hidden=v!=='chat'}
function home(){active=null;spaceParent=null;
$('message').value='';show('home',tab==='chats'?tr('Чаты'):tr('Пространства'));
$('chats').classList.toggle('active',tab==='chats');
$('spaces').classList.toggle('active',tab==='spaces');let r=$('rows');r.replaceChildren();let q=$('search').value.toLowerCase();if(bridge && tab==="chats")return mailRows(r,q);for(let x of (tab==='chats'?chats:spaces).filter(x=>x.name.toLowerCase().includes(q)))row(r,x.name,tab==='chats'?(messages[x.id]||[]).at(-1)||tr('Локальная переписка'):tr('Текстовые и голосовые комнаты'),()=>tab==='chats'?openChat(x.id,x.name):openSpace(x),tab==='spaces')}
function openChat(id,name,p=null){$('message').value='';active={id,name};spaceParent=p;show('chat',name);renderChat()}
function renderChat(){let d=$('detail');d.replaceChildren(el('p',tr('Локальный прототип · отправки по сети нет'),'notice'));for(let m of messages[active.id]||[]){let b=el('div',m,'bubble');b.append(el('small',tr('Локально')));d.append(b)}d.scrollTop=d.scrollHeight}
function openSpace(s){spaceParent=s;active=null;show('space',s.name);let d=$('detail');d.replaceChildren(el('h3',tr('Текстовые каналы')));for(let name of ['Общий','Обсуждения'])row(d,tr(name),tr('Текстовый канал'),()=>openChat(s.id+':'+name,tr(name),s));d.append(el('h3',tr('Голосовые комнаты')));for(let name of [tr('Гостиная'),tr('Переговорная')])row(d,name,tr('Голосовая связь не подключена'),()=>{alert(tr('Голосовая связь пока не реализована.'))})}
$('back').onclick=()=>view==='chat'&&spaceParent?openSpace(spaceParent):home();
$('chats').onclick=()=>{tab='chats';
$('search').value='';home()};
$('spaces').onclick=()=>{tab='spaces';
$('search').value='';home()};
$('search').oninput=home;
$('profile').onclick=()=>show('settings',tr('Настройки'));
$('add').onclick=()=>{if(bridge && tab==='chats')return addPeer();let n=prompt(tab==='chats'?tr('Имя нового чата'):tr('Название пространства'));if(!n||!n.trim())return;(tab==='chats'?chats:spaces).push({id:crypto.randomUUID(),name:n.trim().slice(0,80)});save('mc-chats',chats);save('mc-spaces',spaces);home()};
$('form').onsubmit=e=>{e.preventDefault();let m=$('message').value.trim();if(!m||!active)return;if(active.mail)return sendMail(m);(messages[active.id]??=[]).push(m);save('mc-messages',messages);
$('message').value='';renderChat()};
let theme=read('mc-theme',matchMedia('(prefers-color-scheme: light)').matches?'light':'dark');
$('theme').value=theme;document.documentElement.dataset.theme=theme;
$('theme').onchange=()=>{document.documentElement.dataset.theme=$('theme').value;save('mc-theme',$('theme').value)};
$('displayName').value=read('mc-profile','');
$('saveProfile').onclick=()=>{save('mc-profile',$('displayName').value.trim());
$('saveProfile').textContent=tr('Сохранено')};
$('mailSetup').onclick=()=>{if(location.origin==='http://127.0.0.1:8765')location.href='/mail-setup';else alert(tr('Запустите локальный сервер MailChat. Пароли на публичной странице не вводятся.'))};
