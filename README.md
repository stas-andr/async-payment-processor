# Async Payment Processor

API для создания и просмотра платежей. В одной транзакции сервис создаёт платёж и добавляет событие `payments.new` в таблицу `outbox`.

## Запуск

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

## Запустить Outbox Publisher

Запустите RabbitMQ. В отдельном терминале активируйте окружение и укажите ту же базу, что у API.

```sh
source .venv/bin/activate
export DATABASE_URL=postgresql+asyncpg://localhost/payments
export RABBITMQ_URL=amqp://guest:guest@localhost:5672/
python -m app.external.outbox_publisher
```

Publisher отправляет события в очередь `payments.new` и отмечает их в базе после подтверждения RabbitMQ. При сбое он повторяет попытку. Если процесс остановится между подтверждением и коммитом, одно событие может прийти дважды с тем же `event_id`.

## Создать платёж

Укажите положительную сумму с точностью до двух знаков после запятой. Доступные валюты — RUB, USD и EUR.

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

## Тесты

Создайте отдельную базу `payments_test` и выполните команды в активированном окружении.

```sh
export DATABASE_URL=postgresql+asyncpg://localhost/payments_test
export API_KEY=local-development-key
python -m pip install -e '.[test]'
alembic upgrade head
python -m unittest discover -s tests -v
ruff check .
```
