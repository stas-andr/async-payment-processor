# Async Payment Processor

API для создания и просмотра платежей. В одной транзакции сервис создаёт платёж и добавляет событие `payments.new` в таблицу `outbox`.

## Запуск через Docker Compose

Из корня проекта выполните:

```sh
docker compose up --build
```

После готовности PostgreSQL контейнер `migrations` применит миграции и завершится с кодом 0. API запустится на http://127.0.0.1:8000. Publisher и Consumer дополнительно дождутся RabbitMQ.

Примеры запросов ниже используют настройки для локального запуска. Чтобы изменить порт API или ключ доступа, скопируйте `.env.example` в `.env` и задайте `API_PORT` и `API_KEY`. Пароли PostgreSQL и RabbitMQ задайте перед первым запуском, используя символы, безопасные для URL.

Если порт PostgreSQL занят, задайте в `.env` другой порт, например `POSTGRES_PORT=5433`.

Команда `docker compose down` остановит сервисы. База и очереди сохранятся в томах Docker.

## Запуск без Docker

Понадобятся Python 3.15.2 (или более свежий патч 3.15) и PostgreSQL. Создайте базу `payments` и укажите её адрес в `DATABASE_URL`.

```sh
python3.15 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
export DATABASE_URL=postgresql+asyncpg://localhost/payments
export API_KEY=local-development-key
alembic upgrade head
uvicorn app.external.api:create_app --factory
```

### Запустить Outbox Publisher

Запустите RabbitMQ. В отдельном терминале активируйте окружение и укажите ту же базу, что у API.

```sh
source .venv/bin/activate
export DATABASE_URL=postgresql+asyncpg://localhost/payments
export RABBITMQ_URL=amqp://guest:guest@localhost:5672/
python -m app.external.outbox_publisher
```

Publisher отправляет события в очередь `payments.new` и отмечает их в базе после подтверждения RabbitMQ. При сбое он повторяет попытку. Если процесс остановится между подтверждением и коммитом, одно событие может прийти дважды с тем же `event_id`.

### Запустить Consumer

В отдельном терминале с теми же `DATABASE_URL` и `RABBITMQ_URL` запустите обработчик:

```sh
source .venv/bin/activate
python -m app.external.consumer
```

Consumer получает сообщение из `payments.new` и эмулирует обработку за 2–5 секунд. После записи результата Consumer отправляет POST на `webhook_url` с полями `event_id`, `payment_id`, `status` и `processed_at`. Получатель может использовать `event_id` для обработки дубликатов. Успех — любой ответ 2xx. Адрес должен быть публичным, переходы по редиректам отключены.

При ошибке обработки сообщения Consumer делает до трёх попыток с паузами 1 и 2 секунды. Для webhook действует отдельный лимит в три попытки с такими же паузами. Если webhook исчерпал попытки, Consumer сразу отправляет сообщение в `payments.new.dlq`. Статус `failed` — итог платежа, который тоже отправляется клиенту.

После исчерпания попыток обработки сообщение также попадает в `payments.new.dlq`. Consumer подтверждает исходное сообщение после успешного webhook или подтверждения публикации в DLQ. Если процесс упал до подтверждения, при повторной доставке счётчики начинаются заново. Сохранённый результат платежа доступен через GET.

## Создать платёж

Для получения уведомления замените `https://example.com/webhook` на свой публичный URL. Укажите положительную сумму с точностью до двух знаков после запятой. Доступные валюты — RUB, USD и EUR.

```sh
curl -i http://127.0.0.1:8000/api/v1/payments \
  -H 'Content-Type: application/json' \
  -H 'X-API-Key: local-development-key' \
  -H 'Idempotency-Key: order-123' \
  -d '{"amount":"10.00","currency":"RUB","description":"Заказ 123","metadata":{"order_id":123},"webhook_url":"https://example.com/webhook"}'
```

API вернёт `202`, идентификатор `payment_id`, статус `pending` и время создания. Повтор с тем же ключом и данными вернёт прежний ответ. Если изменить данные и оставить ключ, API вернёт `409`.

## Получить платёж

Подставьте `payment_id` из ответа на создание платежа.

```sh
curl -i 'http://127.0.0.1:8000/api/v1/payments/<payment_id>' \
  -H 'X-API-Key: local-development-key'
```

API вернёт `200` с данными платежа или `404`, если платёж не найден.

## Локальные проверки

### Python через pyenv

Из корня проекта выполните один раз с установленным [pyenv](https://github.com/pyenv/pyenv#installation):

```sh
pyenv install -s 3.15.2
PYENV_VERSION=3.15.2 pyenv exec python -m venv .venv-315
source .venv-315/bin/activate
python -m pip install -e '.[test]'
```

В новом терминале достаточно выполнить `source .venv-315/bin/activate`.

### Линтер и форматирование

```sh
ruff check .
ruff format --check .
```

Обе команды только проверяют код. Чтобы применить автоматические исправления, выполните `ruff check --fix .`, затем `ruff format .`.

### Тесты

Запустите PostgreSQL через Compose. Следующая команда создаст `payments_test`, только если этой базы ещё нет. Блок можно запускать повторно.

```sh
docker compose up -d --wait postgres
docker compose exec -T postgres psql -U payments -d payments -v ON_ERROR_STOP=1 <<'SQL'
SELECT 'CREATE DATABASE payments_test'
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'payments_test')
\gexec
SQL
```

В активированном окружении выполните команды ниже. Если меняли пароль или порт в `.env`, подставьте их в адрес базы.

```sh
export DATABASE_URL=postgresql+asyncpg://payments:local-postgres@127.0.0.1:5432/payments_test
export API_KEY=local-development-key
alembic upgrade head
python -m unittest discover -s tests -v
```
