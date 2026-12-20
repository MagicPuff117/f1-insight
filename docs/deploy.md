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

В новой версии `AI_HOURLY_LIMIT=0` отключает общую часовую квоту.
В релизе `2278f16` ноль блокирует все вызовы. Для совместимости с ним на VPS
установлено `9223372036854775807`: прежний код считает это верхней границей,
новый пропускает учёт квоты. Оставьте это значение при возможном откате.
Для возврата порога установите `10` и пересоздайте `app` из каталога релиза:
`docker compose --env-file ../.env --env-file release.env up -d --no-deps --wait app`.
Лимиты входа, число шагов инженера и отдельный лимит CLI сохраняются.

## 3. GitHub

Создайте **пустой** репозиторий с основной веткой `main`. Пока сервер
готовится, можно оставить `DEPLOY_ENABLED` выключенной. Для релизной сборки
на `main` всё равно нужны адрес API и оба секрета Android.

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

### Ключ Android для обновлений поверх установленной версии

Создайте **один** ключ для прямой раздачи APK и храните резервную копию
зашифрованного файла вне репозитория. При потере ключа обновить установленные
копии с сохранением данных обычным способом не получится. Если уже есть
релизный ключ, не генерируйте новый. Для первой установки используем PKCS#12,
alias `f1insight`, RSA 3072. Ни SSH-ключ, ни сертификат сайта здесь не нужны.

На Windows откройте PowerShell. Команды используют OpenSSL из Git for Windows
и создают отдельный каталог в профиле. Если каталог уже есть, проверьте его
содержимое и не перезаписывайте старый ключ.

```powershell
$gitRoot = Split-Path (Split-Path (Get-Command git.exe).Source)
$ssl = Join-Path $gitRoot 'usr\bin\openssl.exe'
& $ssl version
$dir = Join-Path $HOME 'f1-insight-signing'
if (Test-Path $dir) { throw 'Папка уже существует, проверьте ключи' }
New-Item -ItemType Directory -Path $dir -ErrorAction Stop | Out-Null
& $ssl req -x509 -newkey rsa:3072 -sha256 -days 10950 -subj '/CN=F1 Insight Android' -keyout "$dir\android.key" -out "$dir\android.crt"
if ($LASTEXITCODE) { throw 'Не удалось создать сертификат' }
& $ssl pkcs12 -export -name f1insight -inkey "$dir\android.key" -in "$dir\android.crt" -out "$dir\f1insight.p12"
if ($LASTEXITCODE) { throw 'Не удалось создать PKCS#12' }
& $ssl x509 -in "$dir\android.crt" -noout -fingerprint -sha256
```

Для `PEM pass phrase` задайте длинную случайную фразу из менеджера паролей,
введите её повторно для чтения ключа. Для `Export Password` задайте пароль
контейнера (лучше случайные ASCII-символы). Сохраните оба пароля и отпечаток.

В Settings → Secrets and variables → Actions → **Repository secrets** добавьте:

* `ANDROID_KEYSTORE_PASSWORD` — значение **Export Password**.
* `ANDROID_KEYSTORE_BASE64` — содержимое `.p12` в Base64. Скопируйте его локально:

```powershell
[Convert]::ToBase64String([IO.File]::ReadAllBytes("$HOME\f1-insight-signing\f1insight.p12")) | Set-Clipboard
```

После вставки очистите буфер и историю буфера обмена. Base64 обратим.
Никому не пересылайте файлы ключа и пароли. Ограничьте доступ на запись
к workflow: тот, кто может менять его, может получить доступ к секретам.
Для публичного проекта защитите `main` от непроверенных изменений и разрешите
деплой в `production` только из `main`. Проверьте старые логи и артефакты
перед сменой видимости. APK и его ресурсы будут публичными. В `VITE_*`
допустимы только общедоступные значения.

### Первый push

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
2. Сборка release APK, проверка подписи и адреса в упакованном JavaScript.
   При отсутствии настроек выпуска на `main` сборка останавливается.
   Перед первым push подготовьте оба секрета подписи. Версия `1.0.N` и
   `versionCode = 1000 + N` зависят от номера запуска workflow. Для новой
   версии нужен новый запуск (push или Run workflow). Re-run jobs повторяет
   прежний номер. Не перезапускайте старые релизы поверх свежих.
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
   через панель гоночного инженера и подтвердите сохранение.
2. Откройте на телефоне `https://f1.example.org/download/f1-insight.apk`,
   подставив свой домен. При переходе с другой подписи один раз удалите
   старый debug APK после проверки данных для входа. Локальная сессия будет
   удалена; аккаунт и коллекция хранятся на сервере. На телефоне через
   мобильную сеть войдите **в тот же аккаунт**. Откройте «Мои сравнения»,
   выберите запись и проверьте сезон и обоих пилотов на открывшейся странице.
   Перезапустите приложение, проверьте сохранение входа.
3. Для проверки AI после согласования расхода выберите в браузере и APK
   одинаковые сезон, пилотов и язык, нажмите «Получить разбор». Второй
   одинаковый запрос может быть обслужен кешем того же серверного процесса.
4. После следующего push проверьте новый SHA и сохранность аккаунта. Изменения
   API доступны сразу; для нового интерфейса скачайте свежий APK по той же
   ссылке и выберите «Обновить». Проверьте, что вход и коллекция сохранились.
   Это ручное обновление с подтверждением Android.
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
