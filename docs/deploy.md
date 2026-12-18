# F1 Insight: первый запуск на VPS

Один адрес для браузера и APK. Пример ниже — `https://f1.example.org`,
везде замените его на своё имя. Нужен **Linux x86_64** (образ собирается
на GitHub), например Ubuntu 24.04 LTS, 2 vCPU, 4 ГБ RAM, 40 ГБ SSD,
публичный IPv4. Docker Compose v2 с поддержкой `--wait-timeout` и нескольких
`--env-file`. На сервере не нужны Git, JDK, Node и Python для приложения.

## 1. DNS и HTTPS

Можно взять поддомен FreeDNS или DuckDNS. У провайдера DNS направьте
запись A на IPv4 VPS. Если есть AAAA, она тоже должна вести на этот сервер.
Проверьте с ПК в PowerShell:

```powershell
Resolve-DnsName f1.example.org -Type A
```

Для Caddy нужны свободные и доступные извне 80 и 443 TCP. Для деплоя
используется SSH на 22 TCP. Порт приложения 8000 не публикуется.
Не запускайте второй веб-сервер на тех же портах. Caddy автоматически
выпускает публичный сертификат, продлевает его и перенаправляет HTTP на HTTPS.
Закрытый ключ TLS хранится в именованном томе `certificates`.
Для общего бесплатного домена возможны ограничения центра сертификации.

## 2. Сервер один раз

Установите [Docker Engine и Compose plugin](https://docs.docker.com/engine/install/ubuntu/).
Для деплоя нужен отдельный пользователь с доступом к Docker (высокие
привилегии). Под этим пользователем:

```sh
uname -m
docker compose version
docker info >/dev/null
systemctl is-enabled docker
df -h /
umask 077
mkdir -p ~/f1-insight
touch ~/f1-insight/.env
chmod 600 ~/f1-insight/.env
nano ~/f1-insight/.env
```

В редакторе задайте `GIGACHAT4_API_KEY` и `AI_HOURLY_LIMIT` по примеру
`.env.example`. Без ключа доступны аккаунты, статистика, ручное сохранение и
поиск FIA. Ключ модели не нужен GitHub и не попадает в APK. CI задаёт `SITE`
и `APP_REVISION` в отдельном `release.env` для конкретного релиза.

## 3. GitHub

Создайте **пустой** репозиторий с основной веткой `main`. Пока сервер
готовится, можно запустить только проверки, оставив `DEPLOY_ENABLED` выключенной.

В Settings → Secrets and variables → Actions → Variables:

| Имя | Значение |
|---|---|
| `API_URL` | `https://f1.example.org` — без `/api`, пути и завершающего слеша |
| `DEPLOY_ENABLED` | `true` после настройки сервера и ключей |

В Settings → Environments → `production` → Environment secrets:

| Имя | Что указать |
|---|---|
| `VPS_HOST` | IP или SSH-имя хоста без `https://` |
| `VPS_USER` | Пользователь деплоя |
| `VPS_SSH_KEY` | Отдельный приватный ключ деплоя OpenSSH целиком |
| `VPS_KNOWN_HOSTS` | Проверенная запись `known_hosts` именно для `VPS_HOST` |

Публичную часть ключа деплоя добавьте в `~/.ssh/authorized_keys` этого
пользователя. Отпечаток ключа **хоста** сверьте через консоль провайдера
(`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`) до сохранения записи.
Не копируйте приватные ключи в репозиторий. Для автоматического запуска
не задавайте обязательное ручное одобрение деплоя.

Для установки обновлений **тестового** APK поверх старой версии нужен
постоянный тестовый `debug.keystore` со стандартным Android debug alias
`androiddebugkey` и паролем `android`. Если такой файл уже есть, команда
PowerShell для копирования Base64 в буфер, без печати в консоль:

```powershell
[Convert]::ToBase64String([IO.File]::ReadAllBytes("$HOME\.android\debug.keystore")) | Set-Clipboard
```

Сохраните как **Repository secret** `ANDROID_DEBUG_KEYSTORE_BASE64` для job
`android`. Без него APK также собирается, но смена подписи может потребовать
удалить старый APK и войти заново. Для публикации в магазине нужна отдельная
release-подпись.

Первый push владелец выполняет из `f1-insight` после проверки состава файлов:

```powershell
git status -sb
git add .
git diff --cached --stat
git commit -m "F1 Insight: web, API, Android and deployment"
git remote add origin https://github.com/OWNER/REPOSITORY.git
git push -u origin main
```

Если переменные добавлены после push, выберите Actions → F1 Insight →
Run workflow → main. При следующих обновлениях достаточно push в `main`.

## 4. Что проверяет автоматизация

1. Тесты Python, сборка образа, запуск Compose, запись в том `state` и
   повторное чтение после пересоздания контейнеров, проверка HTTP через Caddy.
2. Сборка APK, проверка адреса в упакованном JavaScript. Артефакт
   `f1-insight-android` доступен в Actions. `unconfigured` не подключён к VPS.
3. Передача проверенного образа и конфигурации по SSH, запуск под одним
   именем проекта `f1-insight`. Если старт Compose завершается ошибкой,
   `ops/deploy.sh` пытается запустить предыдущую версию `current`.
4. Снаружи проверяются сертификат HTTPS, загрузка HTML и JS, совпадение
   `/api/health` с SHA коммита, разрешения Android, анонимная сессия и
   статья FIA B6.3.6. Это не вызывает GigaChat. Поле `ai` означает только
   наличие настройки. При ошибке внешней проверки GitHub сообщает о сбое;
   автоматического отката на этом шаге нет.

Из корня проекта в PowerShell:

```powershell
.\.venv\Scripts\python.exe ops/check.py https://f1.example.org
```

## 5. Приёмка на настоящем телефоне

1. Откройте сайт в браузере, зарегистрируйтесь. В «Пилотах» сохраните пару
   через «Спросить инженера» → «Сохранить выбор страницы» → «Подтвердить».
2. Распакуйте ZIP из Actions, установите `app-debug.apk`. На телефоне через
   мобильную сеть войдите **в тот же аккаунт**. Откройте «Мои сравнения»,
   проверьте пару. Перезапустите приложение, проверьте сохранение входа.
3. Для проверки AI после согласования расхода выберите в браузере и APK
   одинаковые сезон, пилотов и язык, нажмите «Получить разбор». Второй
   одинаковый запрос может быть обслужен кешем того же серверного процесса.
4. После следующего push проверьте новый SHA и сохранность аккаунта. Изменения
   API доступны сразу; новый интерфейс телефона требует установки нового APK.
   После согласованной перезагрузки VPS повторите проверку HTTPS и входа.

## Диагностика на VPS

```sh
cd ~/f1-insight/current
docker compose --env-file ../.env --env-file release.env ps
docker compose --env-file ../.env --env-file release.env logs --tail 60 edge
docker compose --env-file ../.env --env-file release.env exec -T app python -m apps.backend.metrics
docker system df
```

Старые образы оставляются для возврата, следите за местом на диске.
Для ручного возврата к ранее загруженному образу: из `~/f1-insight` выполнить
`sh OLD_SHA/ops/deploy.sh OLD_SHA f1.example.org`, подставив полный старый SHA.
Откат приложения не откатывает SQLite. База аккаунтов и журнал находятся
в томе `state`; `docker compose down -v` удалит постоянные данные.
