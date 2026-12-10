# AEGIS NEXUS — чистая установка облачного демонстрационного стенда

Процедура для нового публичного сервера **Rocky Linux 9 или AlmaLinux 9 x86_64** (обе системы проверяются одинаково; остальные дистрибутивы установщик отклоняет). Все шаги выполняет `install_cloud_demo.sh`. Уже установленный стенд переводится на более новый коммит без переустановки и без потери данных режимом `--upgrade` (§13).

> **Статус.** Стенд предназначен для пилота на **синтетических** данных. Релиз остаётся «НА РАССМОТРЕНИИ / не сертифицирован для промышленной эксплуатации». По умолчанию обработчик подготовки данных (worker), LLM-черновик и ИИ-пояснение выключены; worker и ИИ-пояснение включаются отдельно и по желанию (§11, §12). Реальные датасеты, внешнее обучение и inference не используются.

## 1. Что устанавливается

| Компонент | Версия | Сеть | Порты наружу |
|---|---|---|---|
| PostgreSQL | `postgres:17-alpine` | `aegis-internal` (`internal: true`) | нет |
| API | `aegis-nexus-api:0.16.2-working` (сборка) | `aegis-internal` + `aegis-edge` | нет |
| Frontend | `aegis-nexus-frontend:0.12.1-working` (сборка) | `aegis-edge` | нет |
| Edge (TLS) | `nginx-unprivileged:1.27.5-alpine@sha256:65e3e85d…` | `aegis-edge` | **80, 443** |

- **Миграции:** `0001`–`0018`, строго по списку с проверкой sha256 каждого файла.
- **Compose:** только `compose.yaml` + `compose.backend.yaml` + `compose.cloud.yaml`. Файл `compose.llm.yaml` не используется никогда. `compose.worker.yaml`, `compose.cloud-worker.yaml` и `compose.cloud-llm.yaml` подключаются только режимами `--enable-worker` и `--enable-llm` (§11, §12), и всегда после `compose.cloud.yaml`.
- **Снаружи доступны:** SSH 22, HTTP 80 (ACME и редирект), HTTPS 443.
- **Только внутри Docker:** API `:8000`, frontend `:8080`, PostgreSQL `:5432`.

## 2. Данные от владельца сервера

1. **Провайдер и сеть:** провайдер, регион, публичный IPv4 (`AEGIS_EXPECTED_PUBLIC_IP`); IPv6 — есть ли и нужен ли.
2. **Домен:** `AEGIS_PUBLIC_HOSTNAME` (строчными буквами) и запись `A` на этот IPv4. Запись `AAAA` — только если IPv6 будет обслуживаться.
3. **Сертификат:** e-mail для Let's Encrypt (`AEGIS_ACME_EMAIL`). Передаётся только на сервере, в Git не попадает.
4. **Сервер:** образ Rocky Linux 9 или AlmaLinux 9 x86_64; не меньше 2 vCPU, 4 ГБ RAM и 40 ГБ SSD. Для ИИ-пояснения на CPU (§12) нужно существенно больше: рекомендуется 8 vCPU и 32 ГБ RAM (без GPU).
5. **SSH:** пользователь, публичный ключ оператора, по возможности — разрешённые IP для SSH.
6. **Фильтр провайдера (security group):** кто им управляет; разрешить только 22/80/443.
7. **Доступ к репозиторию:** read-only token или deploy key для клонирования (см. §4).
8. **Бэкапы:** куда хранить их вне сервера (процедура — PR 4).
9. **Администраторы:** название организации, часовой пояс, логины трёх администраторов. Пароли вводятся интерактивно и в чат не передаются.
10. **Пилот:** политика данных, состав пользователей, срок, дата удаления стенда, требования к стране размещения.

## 3. Подготовка хоста (оператор, один раз)

Установщик **проверяет** эти условия, но сам пакеты не ставит.

```bash
dnf -y install dnf-plugins-core epel-release git curl openssl python3 util-linux iproute chrony firewalld
dnf config-manager --add-repo https://download.docker.com/linux/rhel/docker-ce.repo
dnf -y install docker-ce docker-ce-cli containerd.io docker-compose-plugin container-selinux certbot
```

```bash
install -d -m 0755 /etc/docker
cat > /etc/docker/daemon.json <<'JSON'
{ "selinux-enabled": true, "live-restore": true, "log-driver": "json-file", "log-opts": { "max-size": "20m", "max-file": "5" } }
JSON
systemctl enable --now chronyd firewalld docker
```

- **Проверка:** `getenforce` → `Enforcing`; `docker info --format '{{.SecurityOptions}}'` содержит `name=selinux`; `docker compose version` ≥ 2.24.0.
- **Версии** Docker, Compose и certbot запишите в журнал приёмки.

## 4. Установщик с точного коммита

На рабочей станции с доступом к репозиторию:
```bash
git fetch origin
git show <RELEASE_SHA>:install_cloud_demo.sh > install_cloud_demo.sh
sha256sum install_cloud_demo.sh
scp install_cloud_demo.sh root@<server>:/root/
```
На сервере сверьте sha256.

По умолчанию установщик клонирует `https://github.com/McTrafka/aegis-nexus.git`. Для этого стенда код живёт в репозитории **fin**, поэтому задайте его явно перед любым запуском:
```bash
export AEGIS_REPO_URL=https://github.com/McTrafka/aegis-nexus-fin.git
```
Значение должно быть одним и тем же при `--preflight`, `--dry-run` и установке. Коммит `AEGIS_RELEASE_COMMIT` обязан быть в `origin/main` этого репозитория.

Репозиторий закрытый. Для клонирования используйте read-only token, переданный через `GIT_ASKPASS`. Токен не должен попасть в аргументы и в историю shell:
```bash
install -d -m 0700 /root/.aegis-git
read -rs TOKEN && printf '%s' "$TOKEN" > /root/.aegis-git/token && unset TOKEN && chmod 0600 /root/.aegis-git/token
printf '#!/bin/sh\ncase "$1" in Username*) echo x-access-token;; *) cat /root/.aegis-git/token;; esac\n' > /root/.aegis-git/askpass
chmod 0700 /root/.aegis-git/askpass
export GIT_ASKPASS=/root/.aegis-git/askpass
```
После установки удалите токен (`/root/.aegis-git`). Повторному запуску и продолжению (`resume`) ни сеть для Git, ни токен не нужны.

## 5. Порядок установки

Общие параметры:
```bash
export AEGIS_RELEASE_COMMIT=<40-hex>
export AEGIS_PUBLIC_HOSTNAME=<fqdn>
export AEGIS_EXPECTED_PUBLIC_IP=<ipv4>
```

| Шаг | Команда | Изменяет систему |
|---|---|---|
| 1 | `bash install_cloud_demo.sh --preflight` | нет |
| 2 | `bash install_cloud_demo.sh --dry-run` — точный план: коммит, образы, 19 файлов миграций (0001–0018) по порядку, файлы, firewall, units | нет |
| 3 | `bash install_cloud_demo.sh` — установка, edge в режиме **bootstrap** (только ACME на :80) | да |
| 4 | Снаружи: DNS указывает на сервер, порт 80 доступен | нет |
| 5 | `AEGIS_ACME_EMAIL=<email> bash install_cloud_demo.sh --issue-certificate --acme-staging` — тест на staging | да |
| 6 | `AEGIS_ACME_EMAIL=<email> bash install_cloud_demo.sh --issue-certificate` — боевой сертификат. Staging-сертификат заменяется с `--force-renewal` | да |
| 7 | `bash install_cloud_demo.sh --verify` | нет |
| 8 | Создание администраторов (§7) | да |
| (опц.) | `bash install_cloud_demo.sh --harden-ssh` — sshd: только ключи, `reload` (сессии не рвутся). Drop-in ставится через временный файл и атомарный rename; прежний файл сохраняется. При ошибке `sshd -t`, reload или `sshd -T` прежнее состояние восстанавливается (каждая файловая операция проверяется), затем снова выполняются `sshd -t` и reload. Если прежний файл вернуть или новый удалить не удалось — **CRITICAL**, копия прежнего файла сохраняется. Уже установленный drop-in всё равно проверяется через `sshd -T` | да |

**Preflight** (только чтение) проверяет:
- запуск от root, x86_64, Rocky Linux 9 или AlmaLinux 9;
- SELinux Enforcing, Docker с SELinux, Compose ≥ 2.24.0;
- NTP; DNS: имя указывает только на ожидаемый IP;
- доступность Docker Hub, npm, PyPI и ACME;
- репозиторий — **только для свежей установки** (`fresh`): `GIT_TERMINAL_PROMPT=0 git ls-remote <repo> refs/heads/main` с настроенным `GIT_ASKPASS` — только чтение, учётные данные не выводятся. При `resume` и `installed` удалённый репозиторий и учётные данные не нужны: локальный checkout проверяется на месте (detached на RELEASE, RELEASE в локальном `origin/main`, нет лишних файлов, установщик совпадает с релизом);
- порты 80/443 свободны (или их держит aegis-edge);
- не меньше 20 ГиБ свободного места;
- наличие certbot и утилит; firewalld запущен; ровно один интерфейс с IPv4-маршрутом по умолчанию; нет IPv6; зона этого интерфейса безопасна (п. 11 ниже); sshd на порту 22;
- состояние установки (`fresh` / `resume` / `installed` / `conflict`);
- при существующем checkout — итоговый `docker compose config`: порты публикует только edge.

**Установка выполняет по порядку:**
1. **Блокировки и лог:** lock от параллельного запуска, `umask 077`; лог в `/var/log/aegis-nexus/cloud-install-<utc>/` (каталог 0700, файлы 0600).
2. **Checkout:** `git clone --no-checkout` и `checkout --detach <SHA>`. Коммит обязан быть в `origin/main`; проверяются sha256 миграций, версии образов и наличие deploy-файлов.
   - **Запускаемый установщик сверяется побайтно** с `install_cloud_demo.sh` в этом коммите; расхождение — остановка.
   - **Целостность checkout:** проверяются tracked, untracked и ignored файлы. Разрешены только `.env`, три файла секретов и содержимое `import/`. Любой другой файл (например, `frontend/.npmrc`, `backend/src/sitecustomize.py`, лишний compose-файл) останавливает и preflight, и установку.
3. **Секреты** в `/opt/aegis-nexus/secrets` создаются **один раз** через `openssl rand` с записью сразу в файл:
   - `postgres_admin_password` — 0600, root;
   - `app_db_password` и `ml_fingerprint_key` — 0400, uid 10001, пользователь API.
4. **`.env`** (0600): worker, LLM и ИИ-пояснение выключены, `AEGIS_EDGE_MODE=bootstrap`, `AEGIS_EDGE_HSTS_MAX_AGE=0`.
5. **Проверка конфигурации:** `docker compose config` — порты есть только у edge (80→8080, 443→8443); ровно 4 сервиса; ожидаемые образы и флаги.
6. **PostgreSQL** → healthy. Роль `aegis_app` создаётся, только если её нет; пароль передаётся через stdin. Существующая роль **никогда не изменяется**, но всегда проверяется:
   - атрибуты: только LOGIN — без SUPERUSER, CREATEDB, CREATEROLE, REPLICATION и BYPASSRLS;
   - нет членства ни в одной роли;
   - вход по TCP с паролем из `app_db_password`. Пароль передаётся через stdin во временный pgpass-файл внутри контейнера — не через argv, не через окружение Docker и не в логи.

   Любое отклонение — остановка с пояснением.
7. **Миграции** с `ON_ERROR_STOP=1`:
   - применяются только недостающие и только подряд;
   - `0002_ml_foundation` и `0003_risk_response` сами себя не регистрируют — их применение определяется по созданным таблицам;
   - после этого запускаются проверки `v14_6b1` / `v14_6b2` / `v14_6b` (worker — NOLOGIN).
8. **API и frontend:**
   - на свежей установке образы **всегда собираются** из проверенного checkout — существующим тегам установщик не доверяет. ID обоих образов и коммит атомарно записываются в `/var/lib/aegis-nexus/cloud-install/state`;
   - при повторном запуске сборка пропускается, только если записанные ID, текущие теги и образы запущенных контейнеров совпадают;
   - при расхождении — остановка: без пересборки, перетегирования и пересоздания.
9. **Edge:** bootstrap. С `--issue-certificate`: certbot `--webroot` и deploy hook (транзакционная пара `edge-tls/current`), затем режим https, HSTS остаётся 0.
10. **Продление:** `aegis-certbot-renew.timer` — дважды в сутки; `certbot renew` с тем же deploy hook.
11. **Firewall** управляет зоной **интерфейса IPv4-маршрута по умолчанию**, а не просто зоной по умолчанию:
    - **Определение зоны:** runtime- и permanent-зона интерфейса должны совпадать. Несколько интерфейсов с маршрутом по умолчанию — остановка.
    - **IPv6 пока не поддерживается:** глобальный IPv6-адрес или IPv6 default route — остановка. Решение по IPv6 принимается отдельно.
    - **Зона не должна ничего открывать сама:** target не ACCEPT; нет rich rules, source/forward ports, protocols и masquerade. Ни одна другая активная зона не привязана к sources.
    - **Итог:** в зоне остаются ровно `ssh http https`, без портов.
    - **Снимок и откат:** перед изменениями делается точная копия `/etc/firewalld` в `/var/lib/aegis-nexus/cloud-install/firewalld-before-<utc>`. Снимок восстанавливается, и снова выполняется reload, если:
      - не прошла любая операция;
      - не прошёл reload;
      - reload прошёл, но runtime-конфигурация зоны не совпала с ожидаемой (новая permanent-конфигурация не остаётся).

      Если и восстановление не удалось, выводится **CRITICAL** с командой ручного восстановления.
    - **Повторный запуск:** на установленном хосте любое расхождение только останавливает установщик.
12. **Verify** и **evidence:** `summary.txt`; лог проверяется на отсутствие значений секретов и приватных ключей.

## 6. Проверки после установки (`--verify`, только чтение)

- **Контейнеры:** 4 healthy, restarts 0; `aegis-ml-worker` и `aegis-ollama` отсутствуют (если не включены режимами §11 и §12: тогда они обязаны быть healthy и проверяются дополнительно).
- **Порты:** публикует только `aegis-edge` (8080, 8443); TCP-слушатели снаружи — только 22, 80, 443.
- **БД:** миграции ровно `0001,0002,0002-ml-foundation,0003-risk-response,0004,…,0018`.
- **API изнутри контейнера:** `/api/v1/health/ready` = 200; версия `0.16.2-working`; digest OpenAPI совпадает с `frontend/contract/openapi-0.23.0-working.json`.
- **Флаги API:** `AEGIS_COOKIE_SECURE=true`; worker, LLM-черновик и ИИ-пояснение — `false`, пока не включены режимами §11 и §12.
- **Через edge (https):**
  - `/`, `/workspace`, `/workspace/infrastructure`, `/console` = 200; `/api/v1/health/ready` = 200;
  - `/api/docs` и `/api/openapi.json` = 404;
  - http → https;
  - HSTS: при 0 заголовка нет;
  - TLS 1.2 принимается, TLS 1.1 отклоняется;
  - отдаваемый сертификат совпадает с `edge-tls/current/fullchain.pem` (по fingerprint).
- **Прочее:** timer enabled и active; firewall — ровно `ssh http https`.

**Только вручную** и по отдельному разрешению:
- внешний `nmap -Pn -p 1-65535 <ip>` с другой машины;
- браузерная приёмка: флаги cookie `Secure; HttpOnly; SameSite=Strict` после входа;
- `certbot renew --dry-run`;
- HSTS: сначала 300, затем 31536000 — правкой `.env` и `docker compose … up -d --no-build --force-recreate edge`.

## 7. Администраторы

```bash
docker exec -it aegis-api python -m aegis_nexus.cli.bootstrap_admin
docker exec -it aegis-api python -m aegis_nexus.cli.create_admin --actor <первый> --username <второй>
docker exec -it aegis-api python -m aegis_nexus.cli.create_admin --actor <первый> --username <третий>
```
Пароли вводятся интерактивно и не логируются. Три администратора нужны для двухэтапного утверждения.

## 8. Повторный запуск, ошибки и восстановление

- **Повторный запуск на корректной установке** ничего не меняет:
  - секреты, `.env`, units и firewall остаются прежними;
  - миграции не применяются повторно, образы не пересобираются, контейнеры не пересоздаются;
  - действующий сертификат не перевыпускается.
- **Расхождения — остановка без исправления.** Установщик **останавливается и ничего не «чинит»**, если:
  - commit отличается или checkout изменён (обычный запуск не переводит стенд на другой коммит; для этого есть `--upgrade`, §13);
  - в реестре миграций есть неизвестная или пропущенная запись;
  - `.env` расходится с ожидаемым;
  - unit-файл отличается от релизного;
  - в firewall лишний сервис;
  - у секрета неверный режим доступа;
  - секрет отсутствует при уже существующей БД.
- **При сбое:**
  - останавливаются только контейнеры, которые запустил этот прогон;
  - данные, секреты, образы и применённые миграции сохраняются (миграции только вперёд и не откатываются);
  - путь к диагностическому логу выводится на экран.

  После устранения причины просто запустите установщик снова: он продолжит с места остановки (`resume`).
- **Полное удаление неудачной первой установки** — только для пустого стенда без данных, вручную и сознательно:
  ```bash
  docker compose --project-directory /opt/aegis-nexus --env-file /opt/aegis-nexus/.env -f /opt/aegis-nexus/compose.yaml -f /opt/aegis-nexus/compose.backend.yaml -f /opt/aegis-nexus/compose.cloud.yaml down
  ```
  Затем каталоги `/opt/aegis-nexus` и `/var/lib/aegis-nexus` удаляются вручную, после проверки путей.
- **`aegis-frontend` unhealthy на шаге `[API AND FRONTEND]`, в логе `20-envsubst-on-templates.sh: can't open /etc/nginx/templates/default.conf.template: Permission denied`.**
  - Причина: старые версии установщика клонировали релиз под `umask 077`, и файлы в `/opt/aegis-nexus` получали режим 0600 (каталоги 0700). `COPY nginx.conf` переносил этот режим в образ, а nginx работает не от root и не мог прочитать шаблон. Начиная с исправления релиз клонируется под `umask 022` (секреты, `.env`, состояние и логи остаются 0600/0700), а при повторном запуске установщик выставляет чтение для остальных только git-отслеживаемым файлам и их каталогам (`secrets/`, `.env`, `import/` не затрагиваются). Это помогает, только если образы ещё не собраны: уже собранный образ frontend записан в состояние установки и не пересобирается, поэтому **повторный запуск хост с таким образом не лечит** — нужна очистка ниже.
  - Если сбой случился на **чистом** хосте (администраторов и данных ещё нет), самый простой путь — убрать всё, что создал неудавшийся прогон, и запустить установщик нового релизного коммита с нуля. Установщик создаёт до шага `[API AND FRONTEND]` только: клон в `/opt/aegis-nexus`, секреты и `.env`, каталоги в `/var/lib/aegis-nexus` (`postgres/data`, `cloud-install` с файлом состояния, `ml-quarantine`, `acme-webroot`), контейнер `aegis-postgres` (миграции 0001–0018 применены), роль `aegis_app`, образы `aegis-nexus-api:0.16.2-working` и `aegis-nexus-frontend:0.12.1-working`, контейнеры `aegis-api` и `aegis-frontend`, сети `aegis-internal` и `aegis-nexus_aegis-edge`. Шаги edge, сертификат, systemd-таймер и firewall идут **после** `[API AND FRONTEND]` и в этом прогоне не выполнялись; `--preflight` и `--dry-run` ничего не меняют.
  - Проверьте, что это именно такой случай (первые четыре команды должны ничего не напечатать, пятая — `0`; иначе остановитесь и ничего не удаляйте). Команды и очистка ниже — только для путей по умолчанию (`AEGIS_PROJECT_DIR`, `AEGIS_STATE_DIR` не переопределялись):
    ```bash
    grep -E '^completed=' /var/lib/aegis-nexus/cloud-install/state
    systemctl list-unit-files 'aegis-certbot-renew.*' --no-legend
    ls /var/lib/aegis-nexus/edge-tls 2>&1 | grep -v 'No such file'
    docker ps -a --format '{{.Names}}' | grep -E '^aegis-(edge|ml-worker|ollama)$'
    docker start aegis-postgres >/dev/null && sleep 5 && docker exec aegis-postgres sh -c 'psql -At -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT count(*) FROM app_user"'
    ```
    Последняя команда должна напечатать `0` (в БД нет ни одной учётной записи): API мог быть здоров, и администратор мог быть создан вручную до очистки.
  - Очистка (по порядку; под root):
    ```bash
    cd /
    docker compose --project-directory /opt/aegis-nexus --env-file /opt/aegis-nexus/.env -f /opt/aegis-nexus/compose.yaml -f /opt/aegis-nexus/compose.backend.yaml -f /opt/aegis-nexus/compose.cloud.yaml down
    docker rmi aegis-nexus-api:0.16.2-working aegis-nexus-frontend:0.12.1-working
    rm -rf -- /opt/aegis-nexus /var/lib/aegis-nexus
    docker ps -a --format '{{.Names}}' | grep '^aegis-'; docker network ls --format '{{.Name}}' | grep '^aegis-'
    ```
    `down` останавливает и удаляет контейнеры и сети проекта (данные лежат в bind-каталоге `/var/lib/aegis-nexus/postgres`, а не в томе Docker; `down` без `-v` ничего не удаляет сверх этого). Последняя команда должна быть пустой; если осталась сеть или контейнер `aegis-*`, удалите их вручную (`docker rm -f <имя>`, `docker network rm <имя>`). Образ `postgres:17-alpine` и каталог логов `/var/log/aegis-nexus` оставляют: установщик их не пересоздаёт, а логи нужны для диагностики. Правила firewall и sshd на этом этапе установщик не менял, их трогать не нужно.
  - После этого `bash install_cloud_demo.sh --dry-run` должен показать `installation state: fresh`. Скачайте установщик нового релизного коммита (раздел 4), задайте `AEGIS_RELEASE_COMMIT` на него и запустите установку с шага 3 таблицы раздела 5. Повторный запуск со старым коммитом приведёт к той же ошибке, а запуск нового коммита без очистки остановится на конфликте с записанным состоянием.
  - Если на хосте уже есть администраторы или данные, этот способ не применять: сначала бэкап (раздел 10), затем решение принимает архитектор.
- **`deploy-hook: ERROR: nginx -t failed with version <id>; the previous pair stays active` при выпуске production-сертификата или продлении (`--issue-certificate` после `--acme-staging`, `aegis-certbot-renew.timer`).** Установщик в этом случае останавливается с сообщением, что активная пара не совпадает с сертификатом certbot или всё ещё staging.
  - Причина: на хосте с SELinux Enforcing каталог `/var/lib/aegis-nexus/edge-tls` монтируется в edge с `:Z` и получает метку контейнера (`container_file_t:s0:cNNN,cMMM`). Файлы, которые deploy hook создаёт на хосте, пока edge запущен, получали метку процесса hook (`s0` без категорий), и nginx в контейнере не мог их прочитать: `nginx -t` падал, hook откатывался на прежнюю (staging) пару. Тот же сбой ломал бы каждое автоматическое продление при работающем edge. Certbot при этом завершается с кодом 0 и лишь предупреждает.
  - В релизах с исправлением hook сам копирует SELinux-контекст `edge-tls` на новую версию и ссылки (`chcon -R -h --reference`), а установщик после certbot проверяет, что активная пара совпадает с `/etc/letsencrypt/live/aegis-cloud-demo/fullchain.pem` и не staging. Ручное восстановление нужно только на хосте со старым релизом (под root, пути по умолчанию):
    ```bash
    docker stop aegis-edge
    RENEWED_LINEAGE=/etc/letsencrypt/live/aegis-cloud-demo /opt/aegis-nexus/deploy/cloud/certbot/deploy-hook.sh
    chcon -R -h --reference=/var/lib/aegis-nexus/edge-tls /var/lib/aegis-nexus/edge-tls
    docker start aegis-edge
    bash /opt/aegis-nexus/install_cloud_demo.sh --verify
    ```
    Edge остановлен, поэтому hook лишь записывает пару; `chcon` выравнивает метки всего каталога по метке самого `edge-tls`; при старте контейнера метка `:Z` всё равно переприменяется. `--verify` подтверждает, что отдаётся именно `edge-tls/current/fullchain.pem`.
- **Бэкап с владельцами и ACL и пробное восстановление** — раздел 10. Пока для текущего релиза нет свежей копии с `RESTORE VERIFY: PASS`, стенд не используется для данных, которые нельзя потерять.

## 9. Ограничения, проверяемые только на чистом Rocky 9 / AlmaLinux 9

- SELinux Enforcing с `selinux-enabled` в Docker: метки `:Z` и `:z` на каталогах данных, edge-tls и шаблонах edge; контекст `container_t` у процессов.
- Пакеты Docker CE, compose-plugin, container-selinux и certbot из EPEL на Rocky 9: точные версии.
- firewalld в зоне провайдера; поведение `dhcpv6-client` и `cockpit` после их удаления — особенно сеть IPv6 у провайдера.
- firewalld policies (firewalld ≥ 1.0, `--list-all-policies`) установщик не анализирует: на чистых Rocky 9 и AlmaLinux 9 их нет, но после установки их нужно проверить вручную.
- IPv6 не поддерживается: на сервере не должно быть глобального IPv6-адреса и IPv6 default route, либо поддержку IPv6 нужно добавить отдельным решением.
- Реальный выпуск и продление Let's Encrypt (staging, затем боевой); работа systemd-таймера.
- sshd: порядок drop-in-файлов образа провайдера (`50-cloud-init.conf`) и итоговое `passwordauthentication no`.
- Публикация портов Docker по IPv6; внешний скан портов.
- Сборка образов на сервере: доступ к npm, PyPI и Docker Hub, лимиты Docker Hub.

CI проверяет установщик дважды: на подменённых командах (`backend/tests/test_install_cloud_demo.py`) и сквозным прогоном на временном runner'е с настоящими Docker, PostgreSQL 17 и edge (`deploy/cloud/ci/install-check.sh`). В CI подменяются только SELinux, firewalld, systemd, sshd, DNS и certbot: запросов к ACME нет, firewall и systemd хоста не меняются. Обновление (§13) проверяет отдельное задание на PR: установка на базовом коммите PR его собственным установщиком, затем `--upgrade` на вершину PR с настоящими Docker, PostgreSQL 17 и `backup.sh` (`deploy/cloud/ci/upgrade-check.sh`); на подменённых командах это покрывают тесты `--upgrade` в `test_install_cloud_demo.py`.

## 10. Бэкап и пробное восстановление

Три команды, все запускаются от root из установленного checkout'а:

- `deploy/cloud/backup.sh` — делает бэкап;
- `deploy/cloud/restore-verify.sh` — проверяет, что бэкап восстанавливается;
- `deploy/cloud/restore-stand.sh` — восстанавливает бэкап на **новый пустой** стенд (§10.5).

`backup.sh` и `restore-verify.sh` рабочую БД только **читают**:

- `pg_dump`, `pg_dumpall --roles-only` и запросы `SELECT`/`SHOW`;
- контейнеры не перезапускаются;
- миграции не применяются.

Восстановление проверяется **только в новом временном PostgreSQL 17** и никогда поверх `aegis-postgres`.

### 10.1 Формат бэкапа

```
/var/backups/aegis-nexus/cloud/                          root:root 0700
  aegis_cloud_<UTC>_<commit12>/                          0700, одна копия
    aegis_nexus.dump   pg_dump --format=custom с владельцами и ACL (без --no-owner/--no-acl)   0600
    roles.sql          pg_dumpall --roles-only --no-role-passwords: роли и членство, БЕЗ хэшей паролей  0600
    files.tar          файлы, на которые ссылаются строки БД (карантин датасетов и пакеты импорта)  0600
    manifest.json      метаданные релиза и опись файлов: без секретов, без данных таблиц      0600
    SHA256SUMS         sha256 четырёх файлов выше                                             0600
  evidence/<копия>.restore-verify-<UTC>.json             результат пробного восстановления, 0600
  evidence/<копия>.restore-stand-<UTC>.json              результат восстановления стенда (§10.5), 0600
```

`manifest.json` содержит:

- commit релиза, версии API и PostgreSQL;
- образы и image ID контейнеров, их состояние, health и число перезапусков;
- registry digest образа PostgreSQL (`repo_digests`), чтобы на другом хосте получить ровно тот же образ;
- sha256 OpenAPI;
- имя и владельца БД, её размер и число таблиц;
- привилегии уровня БД (`database.acl`, элементы ACL по порядку), в том числе `REVOKE TEMPORARY` из 0013;
- реестр миграций `0001`–`0018`;
- отпечаток владельцев и ACL — тот же запрос, что в `scripts/v14_6b2_restore_verify.sh`;
- атрибуты ролей и членство;
- sha256 и размер дампа, `roles.sql` и `files.tar`;
- опись файлов (`storage`): ключ, sha256 и размер каждого объекта из `files.tar`;
- `ml_fingerprint_key_check` — HMAC-SHA256 от фиксированной строки на ключе `ml_fingerprint_key`. По нему при восстановлении проверяется, что передан ключ именно исходного стенда; сам ключ из этого значения не получить.

**Файлы вне БД.** Две таблицы ссылаются на файлы на диске. Приложение не удаляет эти файлы, пока существует строка.

| Строка | Файл на стенде | Проверка |
|---|---|---|
| `ml_dataset_asset.storage_key` | `/var/lib/aegis-nexus/ml-quarantine/<storage_key>` — загруженный внешний датасет | `sha256` и `byte_size` строки |
| `import_job.stored_object_ref` | `/opt/aegis-nexus/import/<stored_object_ref>/` — файлы пакета импорта | `content_sha256` (sha256 по отсортированным именам и содержимому, как в приложении) и `size_bytes` |

В бэкап попадают **все** объекты, на которые ссылаются строки, — с владельцем и режимом. Ссылки читаются после `pg_dump`: файл пишется до вставки строки, поэтому каждая строка дампа покрыта. Временные `.upload-*` без строки не нужны и не копируются. Если строка ссылается на отсутствующий или изменённый файл, **бэкап не создаётся**.

**Атомарность.** Все файлы пишутся в `.incomplete-XXXXXXXX` рядом с копиями. Перед публикацией выполняются проверки:

- дамп читается `pg_restore --list`;
- в нём есть ACL;
- 17 функций SECURITY DEFINER (10 из 0014, 7 из 0017) принадлежат `aegis_function_owner`; две функции 0018 не SECURITY DEFINER, принадлежат учётной записи миграций и в подсчёт не входят;
- в `roles.sql` нет паролей;
- `sha256sum --check --strict` проходит.

Только после этого каталог одним `rename` получает итоговое имя. При любой ошибке скрипт удаляет свой `.incomplete-*` — и только его: имя, тип и inode проверяются. Каталог, похожий на готовую копию, не остаётся.

**Что не входит в бэкап:**

- пароли ролей и `secrets/` (`app_db_password`, `postgres_admin_password`, `ml_fingerprint_key`; от ключа хранится только проверочное значение);
- `.env`;
- TLS-ключи;
- образы.

Секреты сохраняются **отдельно**, по процедуре владельца сервера. `secrets/ml_fingerprint_key` исходного стенда **обязателен** для восстановления (§10.5): без него отпечатки (HMAC) внешних датасетов в восстановленной БД не сходятся. `restore-stand.sh` без этого ключа или с другим ключом откажет до любых изменений.

**Конфиденциальность.** Дамп содержит данные БД, в том числе хэши паролей пользователей приложения. Обращайтесь с ним как с конфиденциальными данными.

### 10.2 Команды

Бэкап:

```bash
sudo bash /opt/aegis-nexus/deploy/cloud/backup.sh
```

Проверка контрольных сумм. Каталог копии берётся из строки `backup: OK …`:

```bash
sudo sh -c 'cd /var/backups/aegis-nexus/cloud/aegis_cloud_<UTC>_<commit12> && sha256sum --check --strict SHA256SUMS'
```

Пробное восстановление во временный PostgreSQL 17:

```bash
sudo bash /opt/aegis-nexus/deploy/cloud/restore-verify.sh /var/backups/aegis-nexus/cloud/aegis_cloud_<UTC>_<commit12>
```

Копирование за пределы сервера. Запускается с машины оператора, на хранилище под его контролем:

```bash
rsync -a --chmod=D0700,F0600 root@<сервер>:/var/backups/aegis-nexus/cloud/aegis_cloud_<UTC>_<commit12> /secure/aegis-backups/
```

Затем на хранилище — повторная проверка контрольных сумм:

```bash
cd /secure/aegis-backups/aegis_cloud_<UTC>_<commit12> && sha256sum --check --strict SHA256SUMS
```

**Что делает `restore-verify.sh`, по порядку:**

1. Проверяет целостность до запуска чего-либо:
   - в каталоге ровно 4 файла;
   - `sha256sum --check --strict` проходит;
   - формат `manifest.json` верный;
   - sha256 дампа, `roles.sql` и `files.tar` совпадает с манифестом;
   - `files.tar` содержит ровно объекты описи, sha256 каждого пересчитан; недопустимые имена (абсолютные, `..`, ссылки) отклоняются;
   - в манифесте записаны миграции `0001`–`0018`.
   Образ PostgreSQL с image ID из манифеста должен быть на хосте. Скрипт ничего не скачивает: при отказе он называет точную команду `docker pull <repo>@sha256:<digest>` (§10.5, шаг 2).
2. Запускает временный PostgreSQL 17 `aegis-restore-verify-<UTC>-<rand>`:
   - образ — тот же image ID, что у `aegis-postgres` в момент бэкапа;
   - в нём есть только суперпользователь-владелец и база `postgres`;
   - `--network none`, без опубликованных портов, с меткой `aegis.restore-verify`;
   - каталог данных — `mktemp` в `/var/tmp`.
3. Читает `pg_restore --list`: есть ACL, 17 функций принадлежат `aegis_function_owner` (0018 их не добавляет).
4. Восстанавливает **сначала роли** из `roles.sql`, без строки `CREATE ROLE` суперпользователя-владельца. Атрибуты ролей и членство должны совпасть с манифестом.
5. Восстанавливает БД: `pg_restore --create --exit-on-error`. База создаётся так, как записана в дампе: владелец, кодировка, привилегии уровня БД (`REVOKE TEMPORARY` из 0013), владельцы и ACL объектов. Владелец и привилегии БД должны совпасть с манифестом.
6. Сверяет с рабочей БД на момент бэкапа:
   - отпечаток владельцев и ACL;
   - `schema_migrations` = `0001`–`0018`;
   - число таблиц;
   - каждая строка `ml_dataset_asset` и `import_job` восстановленной БД есть в описи `files.tar` с тем же sha256.
7. Запускает **без изменений** `scripts/v14_6b2_restore_verify.sh` против временного сервера. Он делает второе восстановление во временную БД, сравнивает владельцев и ACL и выполняет проверки безопасности V14.6b.1 и V14.6b.2.
8. Записывает evidence (`PASS` или `FAIL` с шагом) и удаляет временный контейнер и каталог. Удаляется только контейнер с меткой и префиксом этого запуска и только его `mktemp`-каталог.

Успех выглядит так: `restore-verify: RESTORE VERIFY: PASS (<копия>)`.

**Evidence** — анонимизированный JSON для релизного отчёта:

- commit, версии и image ID;
- состояние контейнеров;
- sha256 OpenAPI;
- реестр миграций;
- sha256 файлов бэкапа;
- пройденные проверки и итог.

Паролей, токенов, `.env`, данных таблиц и самого дампа в нём нет.

### 10.3 Хранение (параметры заданы явно)

| Параметр | Значение |
|---|---|
| Где на сервере | `/var/backups/aegis-nexus/cloud` (root:root, 0700); переопределяется только `AEGIS_BACKUP_ROOT` |
| Свободное место для бэкапа | не меньше 2 × размер БД + 512 MiB (`AEGIS_BACKUP_MARGIN_MIB`); иначе отказ до записи |
| Место для пробного восстановления | `/var/tmp` (`AEGIS_RESTORE_WORK_ROOT`): не меньше 2 × размер БД |
| Частота | ежедневно; дополнительно перед любым обновлением, повторным запуском установщика с изменениями и ручными работами с БД |
| Пробное восстановление | для каждой копии, которую копируют за пределы сервера, и не реже раза в неделю |
| Копия вне сервера | каждая ежедневная копия в тот же день, на хранилище оператора; после копирования — `sha256sum --check --strict` там |
| Хранение на сервере | 7 последних ежедневных копий |
| Хранение вне сервера | 30 ежедневных и 12 ежемесячных (первая копия месяца) |
| Удаление | **только вручную**: копия удаляется, когда есть более новая копия с `RESTORE VERIFY: PASS` и проверенной копией вне сервера; скрипты ничего не удаляют автоматически |
| Шифрование вне сервера | ответственность владельца хранилища (шифрованный том или `age`/`gpg` с ключом вне сервера) |

Автоматический таймер в этом PR не добавляется. Если запускать по расписанию — только `backup.sh`; удаление старых копий остаётся ручным.

### 10.4 Ошибки и действия

| Сообщение | Что значит | Действие |
|---|---|---|
| `backup: ERROR: … is not healthy` / `is not complete` | стенд не в рабочем состоянии | сначала `install_cloud_demo.sh --verify`; бэкап — после устранения |
| `backup: ERROR: not enough space …` | места меньше 2 × БД + запас | освободить место или вручную перенести старые копии за пределы сервера; запуск повторить |
| `backup: ERROR: pg_dump failed` / `pg_dumpall --roles-only failed` | дамп не получен (в том числе `no space left on device`) | `.incomplete-*` уже удалён; смотреть `docker logs aegis-postgres`, место на диске; повторить |
| `backup: ERROR: … pg_restore cannot read the dump` / `no ACL entries` / `… of 10 functions` | дамп повреждён или без владельцев и ACL | не использовать; проверить версию PostgreSQL и миграцию 0014; повторить |
| `backup: ERROR: roles.sql contains password material` | в выгрузке ролей оказались пароли | копия не создана; выяснить причину до следующей попытки |
| `restore-verify: ERROR [integrity]: sha256 mismatch` | копия изменена или повреждена при хранении или копировании | **не использовать**; взять другую копию; проверить носитель |
| `restore-verify: ERROR [integrity]: … image … is not on this host; get exactly this image with: docker pull …` | нет образа PostgreSQL, с которым делался бэкап | выполнить названную `docker pull <repo>@sha256:…` и сверить image ID (§10.5, шаг 2); запуск повторить |
| `… is not on this host and the backup records no registry digest` | образ не из registry (собран или загружен локально) | перенести образ с исходного хоста (`docker save <id>` → `docker load`) или восстанавливать на хосте, где он есть; иначе восстановление невозможно |
| `backup: … database rows refer to missing or changed files (no backup made)` | строка ссылается на файл, которого нет или который изменён | копия не создана; восстановить файл из предыдущей копии или разобрать причину; бэкап повторить |
| `restore-verify: ERROR [compare]: the backup does not contain every file its rows refer to` / `files.tar …` | в копии нет файла, на который ссылается строка, или архив изменён | копия **недействительна** для восстановления |
| `restore-stand: ERROR [arguments]: --ml-fingerprint-key FILE is required` / `[integrity]: … is not the ml_fingerprint_key of the source stand` | ключ исходного стенда не передан или передан другой | **ничего не изменено**; найти ключ исходного стенда. Без него восстановление не выполняется |
| `restore-stand: ERROR [stand]` / `[empty stand]` | не тот commit, не тот образ, лишние базы, в БД есть строки или роли отличаются от бэкапа | **ничего не изменено**; восстанавливать только на новый стенд (§10.5) |
| `restore-stand: ERROR [restore]` … `rolled back` | сбой после остановки приложения | стенд возвращён в исходное пустое состояние: БД, ключ и контейнеры как до запуска; разобрать причину |
| `restore-stand: CRITICAL: the rollback did not complete` | откат не завершился | выполнить напечатанные команды; пустая БД сохранена под именем `<db>_preinstall_<UTC>` |
| `restore-verify: ERROR [roles]` / `[restore]` / `[compare]` / `[v14_6b2_restore_verify]` | копия не восстанавливается в том виде, в каком была | копия **недействительна**; рабочая БД не тронута; сделать новый бэкап и разобрать причину до следующего обновления |

При любой ошибке evidence записывается с `"result": "FAIL"` и шагом, а временный контейнер и каталог удаляются. Если остался контейнер `aegis-restore-verify-*` (например, после `kill -9`), его удаляют вручную. Проверьте метку:

```bash
docker ps -a --filter label=aegis.restore-verify
```

### 10.5 Восстановление на новый пустой стенд

Восстанавливается **только новый пустой стенд**. Рабочий стенд с данными этой процедурой не восстанавливается: `restore-stand.sh` откажет и ничего не изменит.

**Почему не «установить → `roles.sql` → `pg_restore`».** После чистой установки роли и схема уже есть:

- `aegis_db_owner` создаётся образом PostgreSQL;
- `aegis_app` (LOGIN, пароль из `secrets/app_db_password`) создаёт установщик;
- `aegis_worker` и `aegis_function_owner` создают миграции 0012 и 0014;
- в БД уже применены миграции `0001`–`0018`.

`roles.sql` поверх них упадёт на `CREATE ROLE`, а `pg_restore` в такую БД — на уже существующих объектах. Поэтому `roles.sql` **не применяется**. Роли нового стенда сверяются с манифестом, и при любом расхождении восстановление останавливается до изменений. Пустая БД установщика не удаляется: её переименовывают, а БД восстанавливается из дампа заново через `pg_restore --create`.

**Порядок (один, без вариантов):**

1. **Копия.** Взять копию с `RESTORE VERIFY: PASS`, перенести её на новый хост и проверить там:
   ```bash
   cd /secure/aegis-backups/aegis_cloud_<UTC>_<commit12> && sha256sum --check --strict SHA256SUMS
   ```
   Отдельно взять `ml_fingerprint_key` исходного стенда — он в бэкап не входит и **обязателен**.
2. **Образ PostgreSQL — тот же, по digest.** Digest и image ID берутся из `manifest.json` (`containers.aegis-postgres.repo_digests[0]` и `image_id`):
   ```bash
   docker pull postgres@sha256:<digest из repo_digests>
   ```
   ```bash
   docker image inspect -f '{{.Id}}' postgres@sha256:<digest>
   ```
   Вывод должен совпасть с `image_id` из манифеста. Если не совпал (другая архитектура, образ удалён из registry), восстановление на этом хосте **невозможно** — не продолжать. Если `repo_digests` пуст, образ переносится с исходного хоста через `docker save` и `docker load`. Затем образ получает тег, который использует установщик (установщик PostgreSQL не скачивает, если тег уже есть):
   ```bash
   docker tag postgres@sha256:<digest> postgres:17-alpine
   ```
3. **Чистая установка того же commit** (`release_commit` из манифеста) по §3–§5 на новом хосте. Установщик создаёт свои секреты (`app_db_password`, `postgres_admin_password`, `ml_fingerprint_key`), роли, пустую схему `0001`–`0018` и запускает API, frontend и edge. Администраторов (§7) **не создавать**, стенд не использовать.
4. **Восстановление** — одна команда, путь к ключу исходного стенда обязателен:
   ```bash
   sudo bash /opt/aegis-nexus/deploy/cloud/restore-stand.sh /secure/aegis-backups/aegis_cloud_<UTC>_<commit12> --new-stand --ml-fingerprint-key /root/source_ml_fingerprint_key
   ```
   Внутри, по порядку:
   1. **Проверки до изменений:**
      - целостность копии;
      - commit стенда = `release_commit`;
      - `POSTGRES_DB`/`POSTGRES_USER` в `.env` совпадают с манифестом;
      - image ID `aegis-postgres` = `image_id`;
      - ключ из `--ml-fingerprint-key` даёт `ml_fingerprint_key_check` манифеста; иначе отказ;
      - каталоги `ml-quarantine` и `import` стенда пусты.
   2. **Пробное восстановление** этой же копии во временный PostgreSQL 17 (`restore-verify.sh`) — должно быть `PASS`.
   3. **Стенд новый и пустой:**
      - в кластере только `postgres` и БД стенда;
      - миграции `0001`–`0018`;
      - ни одной строки ни в одной таблице, кроме `schema_migrations`;
      - атрибуты ролей и членство = манифест.
   4. Останавливаются `aegis-edge`, `aegis-frontend`, `aegis-api`; PostgreSQL продолжает работать. Других сессий к БД нет.
   5. **Роли не создаются и не меняются**: они уже есть и сверены на шаге 3.
   6. **Пустая БД** переименовывается в `<db>_preinstall_<UTC>` и сохраняется.
   7. **Новая БД** создаётся из дампа: `pg_restore --create --exit-on-error`. Сохраняются владелец БД, привилегии уровня БД (`REVOKE TEMPORARY` из 0013), владельцы и ACL всех объектов.
   8. **Сверка с манифестом:**
      - владелец и привилегии БД;
      - отпечаток владельцев и ACL;
      - миграции;
      - число таблиц;
      - роли.
   9. **Файлы.** `files.tar` распаковывается во временный каталог внутри каждого целевого каталога и проверяется по описи. Затем объекты переносятся на место по одному `rename`, владелец и режим сохраняются. После этого **каждая** строка `ml_dataset_asset` и `import_job` восстановленной БД должна найти свой файл с тем же sha256 и размером, иначе ошибка и откат.
   10. **Пароль `aegis_app`** задаётся из отдельного секрета `secrets/app_db_password` нового стенда: `ALTER ROLE` идёт через stdin, не через argv. Затем проверяется входом `aegis_app` по TCP в восстановленную БД. Паролей в бэкапе нет. Пароль роли — свойство кластера, `pg_restore` его не трогает.
   11. **`secrets/ml_fingerprint_key`** заменяется ключом исходного стенда; владелец `10001:10001` и режим `0400` сохраняются.
   12. **Запуск приложения** только теперь, по порядку: `aegis-api` (healthy, `/api/v1/health/ready` = 200), `aegis-frontend`, `aegis-edge`.

   Любая ошибка на шагах 4–12 откатывается:
   - удаляются восстановленные файлы — только объекты из списка этого запуска;
   - восстановленная БД удаляется — только если пустая БД ещё сохранена под своим именем;
   - пустой БД возвращается прежнее имя;
   - прежний ключ возвращается на место;
   - остановленные контейнеры запускаются.

   Итог — `restore-stand: RESTORE STAND: PASS`, evidence `…restore-stand-<UTC>.json`.
5. **Проверка установщиком:**
   ```bash
   sudo bash /opt/aegis-nexus/install_cloud_demo.sh --verify
   ```
6. После проверки пользователями пустую `<db>_preinstall_<UTC>` удаляют **вручную**, сознательно. Скрипт её не удаляет.

**Проверено в CI** (задание **Cloud demo · backup and restore**, `deploy/cloud/ci/restore-stand-check.sh`), на одноразовом runner'е без рабочего стенда:

1. **Исходный стенд:** чистая установка; синтетические данные: организация, пользователь, файл датасета в карантине и пакет импорта из двух файлов со строками в БД. Бэкап отклоняется, пока файла датасета нет; затем бэкап и копия «вне сервера» с повторной проверкой sha256.
2. **Удаление исходного стенда:** `compose down`, каталоги убираются, образ PostgreSQL удаляется. Это имитирует другой хост.
3. **Образ:**
   - `restore-verify.sh` отказывает и называет команду `docker pull …@sha256:…`;
   - после `docker pull` по digest image ID совпадает с манифестом;
   - образ помечается тегом для установщика.
4. **Второй стенд:** вторая чистая установка того же commit.
5. **Отказы до изменений на новом стенде** (приложение не останавливается, стенд не меняется):
   - без ключа;
   - с ключом самого нового стенда;
   - копия, в которой нет файла, на который ссылается строка.
6. **Откаты на новом стенде.** Два сбоя откатываются, после каждого стенд точно такой, как до запуска (базы, миграции, отпечаток ACL, ключ, контейнеры):
   - `pg_restore` падает после переименования;
   - API не запускается после замены ключа.
7. **Восстановление:** `restore-stand.sh` завершается с exit 0. Восстановленный стенд совпадает с исходным:
   - число строк в каждой таблице;
   - файлы карантина и импорта: пути, владельцы, режимы, sha256;
   - владельцы и ACL, миграции, роли и членство, привилегии БД;
   - ключ;
   - версия API и sha256 OpenAPI.

   Пользователь из бэкапа входит через API — `aegis_app` работает с восстановленной БД.
8. **Повторный запуск** отклонён, ничего не изменено.
9. **`install_cloud_demo.sh --verify`** проходит.

Не проверено в CI:
- реальный другой хост (здесь тот же runner);
- Rocky 9 и AlmaLinux 9 с SELinux: метки восстановленных файлов (`:Z`/`:z` применяются при запуске контейнера);
- датасеты и пакеты, загруженные через API: в CI строки и файлы создаются напрямую в том же формате, что пишет API.

**Ограничение процедуры.** Восстанавливаются только файлы, на которые есть строки, и только на пустой стенд. Если копия не содержит файла хотя бы для одной строки, успешного восстановления нет: `restore-verify.sh` и `restore-stand.sh` отказывают.

CI-задание **Cloud demo · backup and restore** также прогоняет `deploy/cloud/ci/backup-check.sh` — полный цикл бэкапа на настоящем PostgreSQL 17 после чистой установки. Кроме успешного цикла, оно проверяет отказы:

- `pg_dump` и `pg_dumpall`;
- нехватку места: отказ до записи и настоящий ENOSPC на tmpfs;
- повреждённый дамп;
- неверный sha256 и изменённый манифест;
- ошибку `pg_restore`.

Для каждого отказа проверяется, что контейнеры, базы, роли, владельцы и ACL, миграции и число строк в таблицах не изменились. Секреты не должны попасть в argv, логи, манифест и evidence.

## 11. Необязательно: worker подготовки данных (`--enable-worker`, `--enable-training`)

По умолчанию worker выключен. Режимы ниже работают **только на уже установленном стенде того же релиза** (состояние `installed`, `--verify` проходит), для установки с нуля и сертификата не нужны и с `--issue-certificate` / `--harden-ssh` не сочетаются. Релиз должен содержать эти режимы (коммит с `compose.cloud-worker.yaml`); иначе установщик остановится.

```bash
export AEGIS_REPO_URL=https://github.com/McTrafka/aegis-nexus-fin.git
export AEGIS_RELEASE_COMMIT=<40-hex> AEGIS_PUBLIC_HOSTNAME=<fqdn> AEGIS_EXPECTED_PUBLIC_IP=<ipv4>
bash install_cloud_demo.sh --enable-worker --preflight   # только чтение
bash install_cloud_demo.sh --enable-worker --dry-run     # точный план, только чтение
bash install_cloud_demo.sh --enable-worker               # включение
bash install_cloud_demo.sh --enable-worker --verify      # проверка, только чтение
```

Что делает `--enable-worker`:

- вызывает `scripts/v14_6b_worker_activate.sh` на **облачном** стеке (`AEGIS_ACTIVATE_STACK=cloud`): `--prepare`, затем `--enable`, затем `--enable --start-worker`;
- создаёт секреты `worker_db_password` и `ml_split_key` (0400, uid 10001) и `AEGIS_ML_SPLIT_KEY_ID` в `.env`; три базовых секрета не меняются;
- даёт роли `aegis_worker` право входа (SCRAM-пароль из `worker_db_password`);
- подключает `compose.worker.yaml` и `compose.cloud-worker.yaml` **строго после** `compose.cloud.yaml`: API по-прежнему не публикует порт и держит `AEGIS_COOKIE_SECURE=true`;
- `aegis-ml-worker`: 1 CPU, 512 MiB без swap, read-only, без capabilities, только сеть `aegis-internal` (`internal: true`, наружу выхода нет; проверяется).

`--verify` дополнительно проверяет: worker healthy и без перезапусков; только `aegis-internal`; нет выхода наружу; `AEGIS_ML_WORKER_ENABLED=true` у API; `aegis_worker` может войти; `ml_split_key` не смонтирован в API; секреты 0400. Режим идемпотентен: повторный запуск ничего не меняет. Если запуск прервался между `--enable` и стартом worker, повторите ту же команду: она продолжит с места остановки.

Обычная установка (без флагов) на стенде с worker сохраняет его и проверяет.

**Не запускайте `scripts/v14_6b_worker_activate.sh` напрямую на облачном стенде без `AEGIS_ACTIVATE_STACK=cloud`.** По умолчанию скрипт работает на стеке `lan`: он публикует порт API на адресе локальной сети и выключает Secure-cookie, то есть ломает ровно те свойства, которые облачный стенд обязан сохранять (`--verify` это поймает, но API уже будет пересоздан). Установщик вызывает скрипт сам и всегда с `AEGIS_ACTIVATE_STACK=cloud`; если скрипт нужен вручную (например, `--disable`), задайте эту переменную и `AEGIS_PROJECT_DIR=/opt/aegis-nexus`.

**Восстановление после прерванного запуска.** Любой режим ниже можно безопасно повторить. Что делает повтор:

| Где остановился запуск | Что в состоянии | Что делать |
|---|---|---|
| `--enable-worker` до `--enable` | ничего не записано, worker выключен | повторить `--enable-worker` |
| `--enable-worker` между `--enable` и стартом worker | в `.env` `AEGIS_ML_WORKER_ENABLED=true`, `worker` не записан | повторить `--enable-worker`: установщик сам напишет «resuming --enable-worker» и продолжит; обычный запуск без флага остановится на этом отличии `.env` |
| `--enable-training` после любого изменения (флаг в `.env`, переключатель в БД, пересоздание API и worker, ожидание healthy) | записан `training_started`, `training` не записан | повторить `--enable-training`: установщик напишет «resuming --enable-training», не потребует до изменений ни выключенного флага обучения, ни healthy у `aegis-ml-worker` (его пересоздадут), всё остальное проверит как обычно и завершит шаг; обычный запуск без флага остановится с сообщением, как продолжить |

Откат экспериментального обучения (если продолжать не нужно): в `/opt/aegis-nexus/.env` поставить `AEGIS_ML_EXTERNAL_TRAINING_ENABLED=false`; выключить переключатель в БД от имени владельца базы (`docker exec -i aegis-postgres sh -c 'exec psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<< "SELECT aegis_set_external_training(false, 'rollback of an unfinished --enable-training')"`); пересоздать API и worker (`docker compose … up -d --no-build --force-recreate --no-deps api ml-worker` с теми же файлами, что и установщик: `compose.yaml`, `compose.backend.yaml`, `compose.worker.yaml`, `compose.cloud.yaml`, `compose.cloud-worker.yaml`, профиль `worker`); удалить строку `training_started=` из `/var/lib/aegis-nexus/cloud-install/state`; `bash install_cloud_demo.sh --enable-worker --verify` должен пройти. Если уже был запуск обучения (`ml_training_run`), откат так не делается: остановитесь и разберите стенд вручную.

### Экспериментальное обучение (`--enable-training`)

Только вместе с worker (или после него). Требует отдельного решения владельца: это эксперимент (issue #93, миграция 0017), см. `docs/experimental_training/DESIGN.md`.

```bash
bash install_cloud_demo.sh --enable-training --preflight
bash install_cloud_demo.sh --enable-training --dry-run
bash install_cloud_demo.sh --enable-training
```

Установщик включает флаг `AEGIS_ML_EXTERNAL_TRAINING_ENABLED` для API и worker и переключатель в БД (`aegis_set_external_training(true, …)`). Право `experimental_ml` на датасет (`aegis_grant_dataset_use`) установщик **не выдаёт**: это шаг оператора по процедуре из DESIGN.md. После включения обучения проверки безопасности v14_6b (`ml_training_run = 0`) пропускаются с предупреждением, а `scripts/v14_6b_worker_activate.sh` вручную запускается только с `AEGIS_ACTIVATE_ALLOW_TRAINING_RUNS=1`. Если переключатель в БД уже включён (например, вручную или прерванным запуском), установщик (в том числе при продолжении `--enable-training`) не вызывает `aegis_set_external_training` повторно, поэтому для этого запуска новая запись об изменении переключателя не создаётся.

## 12. Необязательно: локальное ИИ-пояснение (`--enable-llm`, Ollama на CPU)

По умолчанию ИИ-пояснение выключено. Включение: локальный Ollama в контейнере `aegis-ollama` и три флага API. Контейнер сидит только в `aegis-internal` (`internal: true`), **наружу выхода нет**; веса и образ в сеть не тянутся.

**Подготовка (оператор, один раз, без интернета на стенде).** Образ Ollama и веса модели `qwen2.5:7b-instruct` переносятся заранее, по `docs/llm_draft/RUNBOOK_LINUX.md`:

```bash
# на машине с интернетом: образ с digest, затем перенос на сервер
docker pull ollama/ollama@sha256:<digest>
docker save ollama/ollama@sha256:<digest> | gzip > ollama-image.tar.gz
# на сервере
gunzip -c ollama-image.tar.gz | docker load
# веса: распаковать в каталог, который монтируется только на чтение; владелец 10001
mkdir -p /var/lib/aegis-nexus/ollama/models
tar -C /var/lib/aegis-nexus/ollama/models -xzf ollama-models.tar.gz
chown -R 10001:10001 /var/lib/aegis-nexus/ollama
```

Манифест модели должен лежать в `/var/lib/aegis-nexus/ollama/models/manifests/registry.ollama.ai/library/qwen2.5/7b-instruct`. Образ задаётся **только** строкой `repo@sha256:<64 hex>`; тег без digest установщик отклоняет и образ никогда не скачивает.

```bash
export AEGIS_REPO_URL=https://github.com/McTrafka/aegis-nexus-fin.git
export AEGIS_RELEASE_COMMIT=<40-hex> AEGIS_PUBLIC_HOSTNAME=<fqdn> AEGIS_EXPECTED_PUBLIC_IP=<ipv4>
export AEGIS_OLLAMA_IMAGE=ollama/ollama@sha256:<digest>
bash install_cloud_demo.sh --enable-llm --preflight   # только чтение
bash install_cloud_demo.sh --enable-llm --dry-run     # точный план, только чтение
bash install_cloud_demo.sh --enable-llm               # включение
bash install_cloud_demo.sh --enable-llm --verify      # проверка, только чтение
```

Без образа по digest, без образа на хосте или без весов `--enable-llm` останавливается до любых изменений. `--enable-llm` и `--enable-worker` можно указать вместе.

`--verify` дополнительно проверяет: `aegis-ollama` healthy; только `aegis-internal`; нет выхода наружу (проба из образа API в `aegis-internal`); у API включены `AEGIS_LLM_EXPLAIN_ENABLED` и `AEGIS_LLM_EXPLAIN_FINANCIAL_ENABLED`; эндпоинт пояснения без входа отвечает 401/403 (503 здесь был бы признаком выключенного флага); у API по-прежнему `AEGIS_COOKIE_SECURE=true` и нет опубликованного порта.

**Если `--enable-llm` прервался (проверка `aegis-ollama`, первый прогрев модели, права на веса).** Первый прогрев 7B на CPU занимает минуты (таймаут 280 с), а веса, принадлежащие root вместо 10001, дают «не healthy» или «не видит модель». Установщик при ошибке:

- останавливает контейнер `aegis-ollama`, который запустил этот запуск (контейнер остаётся, данные и веса не трогаются);
- если API уже пересоздан с флагами пояснения, возвращает API в стек без `compose.cloud-llm.yaml` (**откат выбран как более безопасный вариант**: иначе API остался бы с `AEGIS_LLM_EXPLAIN_ENABLED=true`, указывающим на остановленный Ollama, и пояснения отвечали бы ошибкой или таймаутом). Пояснение остаётся выключенным, пока шаг не завершится;
- оставляет в состоянии `llm_image` без `llm=enabled`.

Что делать дальше:

1. Исправьте причину (`docker logs aegis-ollama`, владелец и права `/var/lib/aegis-nexus/ollama`: `chown -R 10001:10001`, память).
2. Повторите **ту же команду** `AEGIS_OLLAMA_IMAGE=… bash install_cloud_demo.sh --enable-llm` (образ допускается без переменной: он берётся из состояния). Установщик напишет «resuming --enable-llm», разрешит остановленный `aegis-ollama` того же образа (образ контейнера сверяется с записанным; иной образ останавливает запуск), остальной стенд проверит как обычно (любое другое отличие по-прежнему останавливает запуск) и завершит шаг.
3. Обычный запуск без флага (и `--enable-worker`) на таком стенде **останавливается** с сообщением «an earlier --enable-llm did not finish»; `--verify` добавляет подсказку.

Если продолжать не нужно, откат: `docker rm aegis-ollama`; удалить строку `llm_image=` из `/var/lib/aegis-nexus/cloud-install/state` и строку `AEGIS_OLLAMA_IMAGE=` из `/opt/aegis-nexus/.env` (права 0600 сохранить); `bash install_cloud_demo.sh --verify` должен пройти. Если установщик предупредил, что API не удалось вернуть без пояснения, пересоздайте его без LLM-оверлея: `cd /opt/aegis-nexus && docker compose --env-file .env -f compose.yaml -f compose.backend.yaml -f compose.cloud.yaml up -d --no-build --force-recreate --no-deps api` (при включённом worker добавьте его файлы и профиль, как в разделе 11).

**Ресурсы и задержка.**

| Контейнер | Лимиты |
|---|---|
| `aegis-ollama` | 6 CPU, 12 GiB |
| `aegis-ml-worker` (если включён) | 1 CPU, 512 MiB |

- На CPU без GPU одно пояснение занимает от нескольких десятков секунд до ~2 минут на прогретой модели; первый запрос после запуска дольше (загрузка весов в память).
- Frontend ждёт ответ до 15 минут, поэтому длинная генерация не считается ошибкой.
- Одновременно обрабатывается не больше 2 заданий; процесс API один (замок), лишние запросы получают отказ, а не очередь.
- Данные только синтетические; внешнего обучения и inference нет.

## 13. Обновление стенда на новый коммит (`--upgrade`)

Установленный стенд можно перевести на **более новый коммит той же истории** без переустановки и без потери данных (администраторы, демо-данные, ML-запуски, сертификат, включённые worker, обучение и LLM сохраняются). Это единственный путь смены коммита: обычный запуск установщика на другом коммите по-прежнему останавливается на расхождении (§8).

### 13.1 Условия (проверяются до любых изменений)

- Установка **завершена**: в `/var/lib/aegis-nexus/cloud-install/state` есть `completed=<коммит>`, чекаут `/opt/aegis-nexus` стоит на нём (detached, без локальных правок), `--verify` проходит. Незаконченный add-on (`--enable-llm`, `--enable-training`, §11–§12) сначала доводится до конца.
- Целевой коммит — `AEGIS_RELEASE_COMMIT` (40 hex). Он **отличается** от установленного, является его **потомком** (`git merge-base --is-ancestor`) и входит в `origin/main`. Тот же коммит, более старый (откат) и коммит из чужой истории отклоняются.
- Запускается `install_cloud_demo.sh` **целевого** коммита (как в §4: `git show <коммит>:install_cloud_demo.sh`, `scp`, сверка sha256); установщик сверяет себя побайтно с файлом в этом коммите. Копия в `/opt/aegis-nexus` относится к старому коммиту и для обновления не подходит.
- Доступ к репозиторию — как при установке: `AEGIS_REPO_URL` (если не задан, берётся `origin` чекаута) и `GIT_ASKPASS` или credential helper из §4; токен не печатается, в URL его быть не должно. Если коммит уже получен вручную (`git -C /opt/aegis-nexus fetch origin main`), установщик ни сети, ни токена не требует.
- Те же `AEGIS_PUBLIC_HOSTNAME` и `AEGIS_EXPECTED_PUBLIC_IP`, что при установке; под root; свободное место: сборка образов (≥ 20 ГиБ, как в `--preflight`) и бэкап (его проверяет `backup.sh`).

### 13.2 Команды

```bash
export AEGIS_REPO_URL=https://github.com/McTrafka/aegis-nexus-fin.git
export GIT_ASKPASS=/root/.aegis-git/askpass          # как в §4 (токен read-only)
export AEGIS_RELEASE_COMMIT=<новый 40-hex>            # ЦЕЛЕВОЙ коммит
export AEGIS_PUBLIC_HOSTNAME=<fqdn> AEGIS_EXPECTED_PUBLIC_IP=<ipv4>

bash /root/install_cloud_demo.sh --upgrade --preflight   # только чтение
bash /root/install_cloud_demo.sh --upgrade --dry-run     # точный план, только чтение
bash /root/install_cloud_demo.sh --upgrade               # обновление
bash /root/install_cloud_demo.sh --verify                # проверка после обновления, только чтение (как раньше)
```

`--upgrade` не сочетается с `--verify` (проверку запускают отдельно, после), `--enable-*`, `--issue-certificate` и `--harden-ssh`.

### 13.3 Что делает `--upgrade`, по порядку

1. Блокировка и лог в `/var/log/aegis-nexus/cloud-install-<utc>/` (0700, файлы 0600, без секретов).
2. **Проверка стека до изменений**: все проверки `--verify` для установленного релиза (контейнеры, порты, образы по записанным ID, реестр миграций, API, edge, firewall, таймер, add-on'ы). Расхождение — остановка, ничего не изменено. Проверки, которые называют версию только нового релиза (версия API, дайджест OpenAPI, «ровно этот реестр»), здесь смягчены: реестр БД должен лишь состоять из миграций, известных целевому релизу.
3. `git fetch` (пропускается, если коммит уже есть в локальном `origin/main`), проверка потомка/`origin/main`/побайтного совпадения установщика; решение о systemd-юнитах (юнит заменяется, только если установленный файл ровно такой, как в **старом** релизе; иначе — остановка как «drift»).
4. **Бэкап** `deploy/cloud/backup.sh` старого релиза. Бэкап не удался — остановка, ничего не изменено. Путь к бэкапу печатается и записывается в состояние (`upgrade_backup`, после успеха `upgrade_last_backup`).
5. Запись в состояние (`upgrade_started`, `upgrade_from`, `upgrade_to`, `upgrade_phase`, прежние ID и теги образов; прежние образы дополнительно получают теги `aegis-nexus-rollback/api|frontend:<commit12>`, чтобы их не удалил `docker image prune`).
6. `git checkout --detach <целевой>` под `umask 022`, `normalize_tree_permissions` (как в исправлении PR #26), проверка релизного дерева (файлы, sha256 миграций, версии образов, контракт) и `docker compose config` с теми же файлами, что у текущих add-on'ов: `compose.yaml`, `compose.backend.yaml`, [`compose.worker.yaml`], `compose.cloud.yaml`, [`compose.cloud-worker.yaml`], [`compose.cloud-llm.yaml`].
7. `compose build --pull api frontend` (образ worker — тот же образ API). Новые ID образов записываются в состояние **только после успешной сборки**.
8. Миграции целевого релиза через тот же шаг, что и при установке: только вперёд, проверка реестра по списку **нового** дерева, затем проверки безопасности `v14_6b`. Если обучение уже запускалось (`training=enabled`), проверки `v14_6b`, утверждающие `ml_training_run = 0`, пропускаются (как при повторном запуске установщика) — реестр проверяется всё равно.
9. Пересоздание `api`, `frontend`, `ml-worker` (если включён), `edge` и обновление `ollama` (пересоздаётся, только если изменилась его конфигурация) с записанными overlay'ями; ожидание `healthy`. **`postgres` не пересоздаётся**; смена образа PostgreSQL — отдельное решение.
10. Полный набор проверок `--verify` для нового релиза; затем systemd-юниты (только если релиз их изменил; `daemon-reload`, перезапуск таймера). Hook certbot лежит в чекауте и обновляется самим `git checkout` (путь в конфигурации certbot не меняется).
11. В состояние записываются `commit`, `completed`, `release_previous`, `upgraded`; рабочие ключи `upgrade_*` удаляются одной операцией. Итог и EVIDENCE — в `summary.txt` лога.

**Не меняются**: `.env`, секреты, данные PostgreSQL, сертификат и `edge-tls`, firewall, sshd, systemd-таймер (если юнит не менялся), записанные `worker` / `training` / `llm`.

### 13.4 Откат при сбое и его пределы

- Сбой **после** записи `upgrade_started` (сборка, миграция, пересоздание, проверка) автоматически возвращает прежний релиз: возвращается прежний чекаут, прежние ID записываются обратно, теги образов указывают на прежние образы, контейнеры пересоздаются, затем выполняется проверка прежнего релиза. После успеха рабочие ключи удаляются, `upgrade_last_rollback` фиксирует факт, команду можно запустить заново.
- **Миграции БД не откатываются** (только вперёд). Если сбой случился на миграциях или позже, прежний API работает на уже изменённой схеме (миграции аддитивные, обычно это совместимо). Установщик пишет об этом в сообщении и печатает путь к бэкапу. Если прежний релиз с новой схемой работать не может, данные возвращаются из бэкапа по §10.5 (восстановление на пустой стенд и `restore-verify.sh`).
- Если откат сам не подтвердился (`CRITICAL` в выводе), состояние `upgrade_*` сохраняется; обычный запуск при этом останавливается с пояснением.

### 13.5 Продолжение и ручной откат

Если прогон прерван (обрыв SSH, перезагрузка, сбой автоматического отката), состояние `upgrade_*` остаётся в `/var/lib/aegis-nexus/cloud-install/state`:

```bash
# продолжить: та же команда с тем же AEGIS_RELEASE_COMMIT (бэкап не повторяется, готовые образы не пересобираются)
bash /root/install_cloud_demo.sh --upgrade
# или вернуть прежний релиз (прежний чекаут, образы, контейнеры; проверка)
bash /root/install_cloud_demo.sh --upgrade --rollback-upgrade
```

При продолжении проверка «до изменений» не выполняется (стек частично на новом релизе): проверяются предварительные условия, затем все шаги повторяются идемпотентно, в конце — полная проверка. Другой `AEGIS_RELEASE_COMMIT` при незаконченном обновлении отклоняется.

### 13.6 Типичные остановки

| Сообщение | Причина и действие |
|---|---|
| `... is older than the installed release` / `is not a descendant of ...` | коммит старее или из другой истории; откаты и чужие ветки не поддерживаются |
| `... is the release that is installed already` | стенд уже на этом коммите |
| `this installer ... differs from install_cloud_demo.sh in <коммит>` | запущен установщик другого коммита; взять `git show <коммит>:install_cloud_demo.sh` |
| `commit ... is not in the checkout (not in main of the repository?)` | коммит не в `main` репозитория или недоступен токену |
| `add-on: an earlier --enable-... did not finish` | довести add-on до конца (§11–§12) |
| `the backup failed; nothing was changed` | причина в выводе `backup.sh` (§10.4); без бэкапа обновление не начинается |
| `... differs from the release unit of both ...` | systemd-юнит на сервере изменён вручную; привести к релизному и повторить |
| `an upgrade from ... did not finish` (обычный запуск) | см. §13.5 |
