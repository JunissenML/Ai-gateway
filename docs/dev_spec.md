# Выжимка для разработки (из SRS v1.2 и ADR v1.1)

Источник истины: `02_srs.md` и `03_architecture_adr.md`. Если здесь чего-то не хватает, найди раздел через Grep и читай только его. Диаграммы SD-04 (коды ответа) и ER (`policy_rules`) в SRS устарели: верны таблицы и этот файл.

## API
| Метод | Роль | Кратко |
|---|---|---|
| POST /v1/chat/completions | client (svc-токен) | формат OpenAI; в сообщениях `origin` (в H1 `user`) |
| POST /admin/auth/token | — | username, password → access_token, role, expires_in 3600 |
| GET, POST /admin/policies | policy_admin | фильтры category, enabled, limit, offset |
| PUT, PATCH, DELETE /admin/policies/{id} | policy_admin | PUT целиком, PATCH `enabled`, DELETE 204 |
| GET /admin/audit, /admin/audit/{id} | auditor, policy_admin | фильтры from, to, decision_type, category, session_id, limit, offset |

- Ответ прокси: `id`, `session_id`, `decision`; при pass/masked — `choices`, `usage`; при blocked/error — `message`.
- Заголовки ответа: X-Request-Id, X-Session-Id, X-Gateway-Decision.
- Клиент определяется только по svc-токену; чужой `client_id` или `X-Client-Id` → 403. `session_id` создаёт сервер.
- Коды: 200 для pass, masked, blocked (включая недоступность LLM); 503 для error; 400, 401, 403, 404, 409, 422 (политика не прошла проверку).
- Ошибка: `{"error": {"code", "message", "request_id", "session_id"}}`. Отказы без деталей.
- Изменять журнал аудита нельзя.

## Конвейер
1. Проверка входа: injection, запрещённые категории → block.
2. Маскирование PII; секреты → block.
3. Вызов LLM (таймаут 30 с); ошибка → 200, blocked.
4. Проверка ответа: категории, утечка → безопасная замена.
5. Маскирование новых PII в ответе.
6. Демаскирование только плейсхолдеров сеанса; неизвестный не трогать, зафиксировать аномалию.
7. Аудит каждого решения, затем ответ.

Приоритет: block > mask > pass. Сбой детектора, БД или записи аудита → 503, error, ничего не выдавать.

## Данные (7 таблиц)
- clients: client_id, name, profile_id, created_at
- policy_profiles: profile_id, name (unique), created_at; в H1 один `default`
- policies: policy_id, profile_id, name, category (pii, secret, injection, forbidden_content), action (mask, block), rules JSONB [{type, pattern}], enabled, updated_at
- detection_types: type_id, category, display_name, default_action
- sessions: session_id, client_id, started_at, ended_at, origin
- masking_map: map_id, session_id, placeholder (unique в сеансе), original_ref (AES-256-GCM, свой IV), pii_type
- audit_events: record_id, timestamp, session_id, client_id, decision_type, category, request_id

Тексты запросов и значения PII/секретов не пишутся ни в аудит, ни в логи. Карты завершённых сеансов удаляются (раз в час). Аудит хранится 90 дней.

## Детекторы
- Natasha: ФИО, адрес. Regex: телефон, e-mail, паспорт, СНИЛС, ИНН, карта (контрольные суммы и Луна).
- Секреты: API-ключ, пароль, токен, строка подключения. Injection: правила и эвристики.
- Плейсхолдеры `<PERSON_N>`, `<PHONE_N>`, `<EMAIL_N>`, `<PASSPORT_N>`, `<SNILS_N>`, `<INN_N>`, `<CARD_N>`, `<ADDRESS_N>`.
- Recall: секреты и СНИЛС/ИНН/карта ≥ 95%, прочие PII ≥ 90%, injection ≥ 80%; FPR ≤ 5%.

## НФТ
p95 ≤ 300 мс без LLM; ≥ 5 запросов/с; ОЗУ ≤ 4 ГБ; покрытие критичных путей ≥ 80%; LLM в тестах мокается; пароли только bcrypt; токены не хранятся открыто.

## Пробелы: не решать самому, спросить пользователя
- Где хранить svc-токен клиента: в таблице clients нет поля. Предложение: `token_hash`. Нужно до E4.
- Кто изменил политику: в audit_events нет поля. Предложение: `actor`, а session_id и client_id сделать необязательными. Нужно до E1.
- Как определять forbidden_content: детектора в ADR нет. Предложение: ключевые слова из policies.rules. Нужно до E2.
