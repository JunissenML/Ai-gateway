# Подготовка окружения: AI Security Gateway, H1 (Windows)

## 1. Что установить

| ПО | Версия | Зачем | Примечание |
|---|---|---|---|
| Python | 3.12.10, 64-bit | Шлюз, консоль, тесты | Последняя 3.12 с установщиком; более поздние 3.12.x выходят только в исходниках |
| PostgreSQL | 16.x, установщик EDB | БД Шлюза | Нативно, без Docker |
| Git for Windows | актуальная | Необязательно | Нужен для коммитов из терминала или VS Code. При загрузке файлов через сайт GitHub `.gitignore` не действует |
| VS Code | уже есть | Редактор | Расширение `ms-python.python` |

Не нужны для H1: Node.js (уже стоит, проекту не требуется), Docker, WSL2, CUDA, локальные LLM.

Ещё понадобятся аккаунт GitHub и ключ ProxyAPI с положительным балансом.

## 2. Лимиты

| Ресурс | Лимит | Что делать |
|---|---|---|
| ОЗУ 12 ГБ, Шлюз не более 4 ГБ | НФТ-03 | Один воркер uvicorn; Locust запускать только на время замера |
| Диск 20–30 ГБ | НФТ-04 | [ДОПУЩЕНИЕ: всё окружение займёт до 5 ГБ, основное: PostgreSQL и `.venv`] |
| Без GPU | | PyTorch и transformers не ставить |

## 3. Установка

Команды выполняются в PowerShell.

### 3.1 Программы
1. Git (необязательно): https://git-scm.com/download/win
2. Python: https://www.python.org/downloads/release/python-31210/ , «Windows installer (64-bit)», отметить «Add python.exe to PATH».
3. PostgreSQL 16: https://www.postgresql.org/download/windows/
   - Компоненты: PostgreSQL Server и Command Line Tools. pgAdmin по желанию, Stack Builder не нужен.
   - Порт 5432. Пароль пользователя `postgres` сохранить.
   - В `C:\Program Files\PostgreSQL\16\data\postgresql.conf` задать `listen_addresses = 'localhost'` и перезапустить службу.

### 3.2 База данных
```powershell
& "C:\Program Files\PostgreSQL\16\bin\psql.exe" -U postgres -h localhost
```
```sql
CREATE USER gateway WITH PASSWORD 'придумайте_пароль';
CREATE DATABASE gateway_db OWNER gateway;
\q
```
Пароль берите из латинских букв и цифр: он попадёт в `DATABASE_URL`.

### 3.3 Проект
Положите `requirements.txt`, `.env.example`, `.gitignore`, `check_env.py` в `D:\AI-PROJECT`.
```powershell
cd D:\AI-PROJECT
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```
Если активация запрещена: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

### 3.4 Секреты для `.env`
```powershell
# выполнить дважды: для MASKING_ENCRYPTION_KEY и для JWT_SECRET
python -c "import secrets; print(secrets.token_hex(32))"
# выполнить для паролей admin и auditor
python -c "import bcrypt, getpass; print(bcrypt.hashpw(getpass.getpass().encode(), bcrypt.gensalt()).decode())"
```
Также впишите `LLM_API_KEY` и пароль БД в `DATABASE_URL`.

### 3.5 Проверка
```powershell
python check_env.py
```
После успешной проверки зафиксируйте версии: `pip freeze > requirements.lock.txt`.

## 4. Расхождения в документах

| Где | Что | Предложение |
|---|---|---|
| ADR §6.1 | `LLM_API_BASE_URL=https://proxyapi.ru` — адрес сайта, не API | `https://api.proxyapi.ru/v1` |
| `CLAUDE.md`, стек H1 | Нет `cryptography`, `bcrypt`, `pyjwt`, утверждённых в ADR-003/004 | Добавить в список |
| Стек и ADR | Нет ограничения `setuptools<81` для Natasha | Отразить в ADR-002 |
