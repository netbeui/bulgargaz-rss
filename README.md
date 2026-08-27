# Bulgargaz RSS

Безплатен RSS 2.0 feed за страницата „Прессъобщения“ на Булгаргаз:

https://www.bulgargaz.bg/bg/news/press_message

## Как работи

`generate_feed.py`:

1. отваря първите няколко страници с новини;
2. намира линковете `/bg/news/ЧИСЛО`;
3. отваря всяка публикация и извлича заглавието, датата и кратко описание;
4. записва `docs/feed.xml`.

GitHub Actions стартира скрипта автоматично веднъж на час, публикува папката `docs/` директно в GitHub Pages и записва новия `feed.xml` обратно в repository-то само ако има промяна.

## Инсталиране в GitHub

1. Създай **public** repository, например `bulgargaz-rss`.
2. Качи всички файлове от тази папка, включително скритата папка `.github`.
3. Отвори **Settings** → **Pages** и при **Build and deployment / Source** избери **GitHub Actions**.
4. Отвори **Actions** → **Update and publish Bulgargaz RSS** → **Run workflow** и го стартирай веднъж ръчно.
5. След успешното изпълнение `docs/feed.xml` ще съдържа публикациите, а GitHub Pages ще публикува feed-а.

Ако GitHub потребителското ти име е `USERNAME`, а repository-то е `bulgargaz-rss`, RSS адресът ще бъде:

`https://USERNAME.github.io/bulgargaz-rss/feed.xml`

Този URL може да се добави в Inoreader, Feedly, FreshRSS, NetNewsWire и други RSS четци.

## Настройки

Скриптът поддържа environment variables:

- `MAX_ITEMS` — брой публикации във feed-а; по подразбиране `20`.
- `INDEX_PAGES` — колко страници от архива да се проверяват; по подразбиране `3`.
- `HTTP_TIMEOUT` — HTTP timeout в секунди; по подразбиране `25`.
- `FEED_TITLE` — заглавие на RSS feed-а.
- `FEED_DESCRIPTION` — описание на RSS feed-а.
- `SOURCE_URL` — изходната страница, ако някога адресът бъде сменен.

## Локално стартиране

```bash
python -m venv .venv
source .venv/bin/activate       # Linux/macOS
# .venv\\Scripts\\activate      # Windows PowerShell
pip install -r requirements.txt
python generate_feed.py
```

## Ако сайтът промени структурата си

Парсерът нарочно не разчита на конкретен CSS клас. Той търси публикации по постоянния URL формат `/bg/news/<номер>`, заглавието по `h1` и българска дата във формата „26 август 2026“. Това го прави по-устойчив на козметични промени в сайта.
