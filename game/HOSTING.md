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

## 5. HTTPS и домен (по желанию)

Если купишь домен и направишь A-запись на IP сервера, можно добавить Caddy —
он сам получит Let's Encrypt сертификат. Тогда в `docker-compose.yml` поменяй порт игры на `127.0.0.1:8000:8000` и запусти Caddy как reverse proxy на 80/443.

Для старта можно работать и по `http://IP_СЕРВЕРА`: игра и токены уже защищены, персональных данных нет.

## Полезные команды

```bash
docker compose logs -f        # логи
docker compose restart        # перезапуск
docker compose down           # остановить
docker compose up -d --build  # обновить после git pull
```
