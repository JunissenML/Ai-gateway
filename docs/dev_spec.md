# Выжимка для разработки (из SRS v1.5 и ADR v1.3)

Источник истины: `02_srs.md` и `03_architecture_adr.md`. Если здесь чего-то не хватает, найди раздел через Grep и читай только его.

## API
| Метод | Роль | Кратко |
|---|---|---|
| POST /v1/chat/completions | client (svc-токен) | формат OpenAI; `content` каждого сообщения — только строка; проверяются и маскируются все сообщения всех ролей (system/user/assistant) и вся история; `origin` необязателен (по умолчанию `user`); `model` игнорируется (берётся `LLM_MODEL`); `stream: true`, поле `tools` и `content`-массив → 400 |
| POST /admin/auth/token | — | username, password → access_token, role, expires_in 3600 |
| GET, POST /admin/policies | policy_admin | фильтры category, enabled, limit, offset |
| PUT, PATCH, DELETE /admin/policies/{id} | policy_admin | PUT целиком, PATCH `enabled`, DELETE 204; встроенную политику (`is_builtin = true`) нельзя изменить/выключить/удалить → 409 |
| GET /admin/audit, /admin/audit/{id} | auditor, policy_admin | фильтры from, to, decision_type, category, session_id, limit, offset; `decision_type` включает `policy_change` |
| GET /health | — | 200 ok, 503 без БД |
| GET / | — | страница чата (src/web/) |

- Ответ прокси: `id`, `session_id`, `decision`; при pass/masked — `choices`, `usage`; при blocked — `choices[0].message` с `finish_reason = "content_filter"`; при unavailable/error — `message`.
- Заголовки ответа: X-Request-Id, X-Session-Id, X-Gateway-Decision (значения: pass | masked | blocked | unavailable | error).
- Клиент определяется только по svc-токену; чужой `client_id` или `X-Client-Id` → 403. `session_id` создаёт сервер. `origin` необязателен, по умолчанию `user`.
- Коды: 200 для pass, masked, blocked; 503 для unavailable (недоступность LLM — не блокировка) и error (технический сбой); 400 (некорректный запрос, включая stream/tools/content-массив), 401, 403, 404, 409 (встроенная политика неизменяема), 422 (политика не прошла проверку).
- Ошибка: `{"error": {"code", "message", "request_id", "session_id"}}`. Отказы без деталей.
- Изменять журнал аудита нельзя.
- DEMO_MODE=true: в ответе прокси debug {masked_messages, detected_types}; по умолчанию false.

## Конвейер
1. Проверка входа (все сообщения всех ролей и вся история): injection, запрещённые категории → block.
2. Маскирование PII во всех сообщениях; секреты → block. Номер плейсхолдера не должен совпадать со строками `<TYPE_N>` из запроса клиента. При пересечении детекций приоритет: сначала типы с проверкой контрольной суммы (карта, ИНН, СНИЛС), затем более длинный фрагмент.
3. Вызов LLM (таймаут 30 с); ошибка/таймаут → 503, unavailable (недоступность сервиса, не блокировка).
4. Проверка ответа: категории, утечка → безопасная замена.
5. Маскирование новых PII в ответе необратимой меткой `[СКРЫТО:TYPE]` (в карту не попадает, не демаскируется).
6. Демаскирование только записей карты текущего запроса; строки вида `<TYPE_N>` не из карты не трогать, зафиксировать аномалию.
7. Аудит каждого решения, затем ответ.

Приоритет: block > mask > pass. Сбой детектора, БД или записи аудита → 503, error, ничего не выдавать. Недоступность БД: инцидент пишется в файловый лог без PII (в БД записать нельзя), запрос всё равно отклоняется. Встроенные детекторы работают всегда; политика задаёт только действие (mask/block).

Аудит: на один запрос — **одна** запись о решении. При `blocked` категория — по решившему срабатыванию (блокировка важнее маскирования); при нескольких блокирующих срабатываниях порядок приоритета: injection, secret, forbidden_content, pii. `pass`/`unavailable`/`error` → категория `none`; `masked` → `pii`; `policy_change` → категория изменённой политики.

## Данные (6 таблиц)
- clients: client_id, name, token_hash (SHA-256 от svc-токена; сам токен не хранится), profile_id, created_at
- policy_profiles: profile_id, name (unique), created_at; в H1 один `default`
- policies: policy_id, profile_id, name, category (pii, secret, injection, forbidden_content), action (mask, block), rules JSONB [{type, pattern}] — тип только `keyword` (`regex`/`heuristic`/`ner` — внутренняя реализация встроенных детекторов, не пользовательские правила), enabled, is_builtin (true — создана миграцией, неизменяема → 409; false — пользовательская, по умолчанию), updated_at (обновляется ORM `onupdate`)
- detection_types: type_id, category (pii, secret), display_name, default_action (mask, block) — самостоятельный справочник типов, внешнего ключа из policies нет; политика действует на всю категорию
- sessions: session_id, client_id, started_at, ended_at, origin
- audit_events: record_id, timestamp, actor (client, policy_admin, auditor, system), session_id (NULL для админ-операций), client_id (NULL для админ-операций), decision_type (pass, masked, blocked, unavailable, error, policy_change), category (pii, secret, injection, forbidden_content, none; pass/unavailable/error → none, masked → pii, policy_change → категория политики), old_value (jsonb), new_value (jsonb), request_id

Стартовые данные (миграции 0001–0002): профиль `default` и четыре встроенные политики (`is_builtin = true`) — pii→mask, secret→block, injection→block, forbidden_content→block — задаются миграцией **отдельным списком**, из справочника `detection_types` не заполняются; единственное стартовое правило — синтетическое ключевое слово `синтетический-запрет`. Ограничения CHECK: action/default_action — mask, block; category политик — pii, secret, injection, forbidden_content; category типов — pii, secret; category аудита — pii, secret, injection, forbidden_content, none; decision_type — pass, masked, blocked, unavailable, error, policy_change; actor — client, policy_admin, auditor, system. UPDATE по audit_events запрещён триггером БД, DELETE сохранён для ротации; защиты отдельной записи от удаления на уровне БД нет — известное ограничение H1. Изменения схемы и данных (значения category, CHECK, триггер UPDATE, onupdate) реализует новая миграция 0003 (ещё не создана); миграции 0001 и 0002 не правятся. Тексты запросов и значения PII/секретов не пишутся ни в аудит, ни в логи. Карта маскирования в БД не хранится: она живёт только в памяти в `PipelineContext` одного запроса (ADR-003). Аудит хранится 90 дней.

## Детекторы
- Natasha: ФИО, адрес. Regex: телефон, e-mail, паспорт, СНИЛС, ИНН, карта (контрольные суммы и Луна).
- Телефон (только российские номера): `(?<!\d)(?:\+7|8)[\s\-]?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}(?!\d)`. Паспорт РФ: `(?<!\d)\d{2}\s?\d{2}\s?(?:№\s?)?\d{6}(?!\d)`; 10 цифр без пробелов — паспорт только при слове «паспорт» или «серия» в пределах 30 символов [ДОПУЩЕНИЕ: окно 30 символов], без ключевого слова не распознаётся.
- Негативные примеры в тестовом наборе (даты, номера заказов, прочие числовые последовательности) маскироваться не должны — контроль FPR.
- Секреты: API-ключ, пароль, токен, строка подключения. Injection: правила и эвристики.
- Плейсхолдеры `<PERSON_N>`, `<PHONE_N>`, `<EMAIL_N>`, `<PASSPORT_N>`, `<SNILS_N>`, `<INN_N>`, `<CARD_N>`, `<ADDRESS_N>`. Новые PII из ответа LLM — `[СКРЫТО:TYPE]` (TYPE: PHONE, EMAIL, PERSON и т.п.), необратимо.
- Recall: секреты и СНИЛС/ИНН/карта ≥ 95%, прочие PII ≥ 90%, injection ≥ 80%; FPR ≤ 5%.

## НФТ
p95 ≤ 300 мс без LLM; ≥ 5 запросов/с; ОЗУ ≤ 4 ГБ; покрытие критичных путей ≥ 80%; LLM в тестах мокается; пароли только bcrypt; токены не хранятся открыто.

## Пробелы: не решать самому, спросить пользователя
- Открытых пробелов нет: ранее перечисленные (хранение svc-токена клиента, исполнитель изменения политики, определение forbidden_content) закрыты решениями — см. `clients.token_hash`, поля `actor`/`old_value`/`new_value` и `decision_type = "policy_change"` в `audit_events`, правила типа `keyword` в `policies.rules`.
