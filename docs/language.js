const english = {
  "Александра": "Alexandra",
  "Семья": "Family",
  "Избранное": "Saved messages",
  "Работа": "Work",
  "Технологии": "Technology",
  "Друзья": "Friends",
  "Чаты": "Chats",
  "Пространства": "Spaces",
  "Локальная переписка": "Local conversation",
  "Текстовые и голосовые комнаты": "Text and voice rooms",
  "Локальный прототип · отправки по сети нет": "Local prototype · no network sending",
  "Локально": "Local",
  "Текстовые каналы": "Text channels",
  "Общий": "General",
  "Обсуждения": "Discussions",
  "Текстовый канал": "Text channel",
  "Голосовые комнаты": "Voice rooms",
  "Гостиная": "Lounge",
  "Переговорная": "Meeting room",
  "Голосовая связь не подключена": "Voice is unavailable",
  "Голосовая связь пока не реализована.": "Voice is not available yet.",
  "Настройки": "Settings",
  "Имя нового чата": "New chat name",
  "Название пространства": "Space name",
  "Сохранено": "Saved",
  "Запустите локальный сервер MailChat. Пароли на публичной странице не вводятся.": "Start the local MailChat server. Never enter passwords on a public page.",
  "демо": "demo",
  "Профиль": "Profile",
  "Имя": "Name",
  "Сохранить профиль": "Save profile",
  "Почтовые аккаунты": "Mail accounts",
  "Для теста запустите python3 server/local_test.py и откройте http://127.0.0.1:8765. На GitHub Pages вход недоступен.": "For testing, run python3 server/local_test.py and open http://127.0.0.1:8765. Login is unavailable on GitHub Pages.",
  "Настройка почты": "Mail setup",
  "Язык": "Language",
  "Русский": "Русский",
  "Оформление": "Appearance",
  "Тёмное": "Dark",
  "Светлое": "Light",
  "Чаты работают локально. Голосовая и резервная связь пока недоступны.": "Chats are local. Voice and fallback transport are unavailable.",
  "Назад": "Back",
  "Создать": "Create",
  "Поиск": "Search",
  "Ваше имя": "Your name",
  "Сообщение": "Message"
};
let language = 'ru';
try {
  if (JSON.parse(localStorage.getItem('mc-lang')) === 'en') language = 'en';
} catch {}
const tr = key => language === 'en' ? english[key] ?? key : key;

function initLanguage() {
  document.documentElement.lang = language;
  const selector = document.getElementById('language');
  selector.value = language;
  selector.onchange = () => {
    save('mc-lang', selector.value);
    location.reload();
  };
  if (language !== 'en') return;
  const main = document.querySelector('main');
  const walker = document.createTreeWalker(main, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node = walker.currentNode;
    const key = node.data.trim();
    if (key) node.data = node.data.replace(key, tr(key));
  }
  for (const attr of ['aria-label', 'placeholder']) {
    for (const element of main.querySelectorAll('[' + attr + ']')) {
      element.setAttribute(attr, tr(element.getAttribute(attr)));
    }
  }
}
