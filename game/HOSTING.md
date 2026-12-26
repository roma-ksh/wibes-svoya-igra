# Запуск на VPS (Ubuntu)

Нужен обычный VPS: **1 vCPU, 1 ГБ RAM, 10 ГБ диска, Ubuntu 22.04/24.04, публичный IP**.
Render и другие PaaS не нужны.

## 1. Подготовка VPS

Подключись по SSH и поставь Docker:

```bash
ssh root@IP_СЕРВЕРА
apt update && apt install -y docker.io docker-compose-plugin git
```

## 2. Код и настройки

```bash
git clone <URL_РЕПОЗИТОРИЯ> /opt/wibes-svoya-igra
cd /opt/wibes-svoya-igra
cp .env.example .env
nano .env
```

В `.env` поменяй `ADMIN_KEY` на свой токен ведущего, например:
```
ADMIN_KEY=admin-мой-секретный-токен
```

## 3. Запуск

```bash
docker compose up -d --build
```

Проверка:
```bash
docker compose ps
curl http://localhost/health
```

## 4. Адреса

- Вход игроков: `http://IP_СЕРВЕРА/` (вводят свои токены)
- Админка: `http://IP_СЕРВЕРА/admin` (ведущий вводит свой токен)
- Токены игроков: `http://IP_СЕРВЕРА/links` (тоже по токену ведущего)

Токены игроков генерируются автоматически из `ADMIN_KEY` и стабильны между перезапусками.

## 5. HTTPS и домен

Настроен домен `regress-svoyak.online` (A-запись → `81.26.185.244`).
В `docker-compose.yml` крутятся два контейнера:
- `game` — само приложение на внутреннем порту 8000 (наружу не опубликован);
- `caddy` — reverse proxy на 80/443, сам получает и продлевает бесплатный сертификат Let's Encrypt по `Caddyfile`.

Сайт доступен по `https://regress-svoyak.online/` (HTTP на домене автоматически редиректит на HTTPS).
Старый адрес `http://81.26.185.244/` тоже продолжает работать как HTTP-запасной.
Сертификаты и конфиг Caddy хранятся в docker-volume `caddy_data` / `caddy_config`.

## Автодеплой при пуше в GitHub

Файл `.github/workflows/deploy.yml` уже в репозитории: при каждом пуше в `main`
GitHub Actions заходит по SSH на VPS, делает `git fetch/reset --hard origin/main`
и пересобирает контейнер.

Один раз добавь в GitHub:
**Settings → Secrets and variables → Actions → New repository secret**

- Name: `VPS_SSH_KEY`
- Secret: содержимое приватного ключа `~/.ssh/id_ed25519_vps` целиком (можно скопировать в Терминале: `pbcopy < ~/.ssh/id_ed25519_vps`)

IP и пользователь (`81.26.185.244`, `roma`) уже прописаны в workflow.

После пуша в `main` смотри вкладку **Actions** → **Deploy to VPS**.
Если упало на подключении — проверь, что в Яндекс Cloud в группе безопасности открыт входящий TCP 22.

## Полезные команды

```bash
docker compose logs -f        # логи
docker compose restart        # перезапуск
docker compose down           # остановить
docker compose up -d --build  # обновить после git pull
```
