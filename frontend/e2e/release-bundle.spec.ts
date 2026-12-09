import { execFileSync } from 'node:child_process';
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test } from '@playwright/test';

// Маркеры JS-бандла, которые установщики frontend проверяют на сервере после установки, сверяются
// здесь с настоящей production-сборкой (vite preview): из каждого установщика извлекаются функция
// bundle_has (нормализация \uXXXX и кавычек — та же, что на сервере) и списки BUNDLE_MARKERS /
// HOTFIX_MARKERS / STAGE2_MARKERS / STAGE3_MARKERS / STAGE4_MARKERS / STAGE5_MARKERS / STAGE6_MARKERS / STAGE7_MARKERS / STAGE8_MARKERS / STAGE9_MARKERS / STAGE10_MARKERS / STALE_MARKERS.
// Проверки прошлых релизов не ослабляются: текущая сборка должна проходить проверки 0.6.1, 0.7.0, 0.8.0,
// 0.9.0, 0.10.0, 0.11.0, 0.11.1, 0.11.2, 0.12.0 и 0.12.1 (маркеры 0.11.0 — переключатель языка RU / EN / KK: ключ 'aegis.lang', названия
// языков и подписи переключателя из трёх словарей; маркеры 0.11.1 — переведённые сообщения сервера: подпись
// «Текст сервера» и заголовок/ошибка поля на русском и казахском; маркеры 0.11.2 — демо-данные на английском и казахском:
// казахское название актива «Платёжный сервис» и английский/казахский текст сценария из словаря demoData.ts; маркеры 0.12.0 — экраны
// финансового модуля FIN-1.0: заголовки «Ущерб по бизнес-сервисам» и «Экономика мер» и их английские и казахские формы из fin.ts; маркеры 0.12.1 — финансовые данные в рабочем пространстве: заголовки «Финансовые последствия», «Денежная оценка рисков», столбец «Составляющие ущерба» и их английские и казахские формы из fin.ts). Единственное исключение — маркер 0.9.0 «При отказе пострадают »: аудит 2026-12-01
// переформулировал этот текст на карте («Потенциально затрагиваемых активов: N»), в 0.10.0 он входит в
// STALE_MARKERS. Поэтому проверка 0.9.0 на текущей сборке пропускает ровно этот маркер (аргумент $6), а
// отдельный тест фиксирует, что без пропуска она падает именно на нём.

const installer = (name: string) => fileURLToPath(new URL(`../../${name}`, import.meta.url));

const CHECK = `
set -euo pipefail
STAGE2_MARKERS=()
STAGE3_MARKERS=()
STAGE4_MARKERS=()
STAGE5_MARKERS=()
STAGE6_MARKERS=()
STAGE7_MARKERS=()
STAGE8_MARKERS=()
STAGE9_MARKERS=()
STAGE10_MARKERS=()
eval "$(grep -E '^(BUNDLE|HOTFIX|STALE)_MARKERS=' "$1")"
eval "$(sed -n '/^STAGE2_MARKERS=(/,/)$/p' "$1")"
eval "$(sed -n '/^STAGE3_MARKERS=(/,/)$/p' "$1")"
eval "$(sed -n '/^STAGE4_MARKERS=(/,/)$/p' "$1")"
eval "$(sed -n '/^STAGE5_MARKERS=(/,/)$/p' "$1")"
eval "$(sed -n '/^STAGE6_MARKERS=(/,/)$/p' "$1")"
eval "$(sed -n '/^STAGE7_MARKERS=(/,/)$/p' "$1")"
eval "$(sed -n '/^STAGE8_MARKERS=(/,/)$/p' "$1")"
eval "$(sed -n '/^STAGE9_MARKERS=(/,/)$/p' "$1")"
eval "$(sed -n '/^STAGE10_MARKERS=(/,/)$/p' "$1")"
eval "$(sed -n '/^bundle_has() {/,/^}/p' "$1")"
BUNDLE="$(cat "$2")"
(( \${#HOTFIX_MARKERS[@]} >= 5 && \${#STALE_MARKERS[@]} >= 1 && \${#STAGE2_MARKERS[@]} >= $3 && \${#STAGE3_MARKERS[@]} >= $4 && \${#STAGE4_MARKERS[@]} >= $5 && \${#STAGE5_MARKERS[@]} >= $6 && \${#STAGE6_MARKERS[@]} >= $7 && \${#STAGE7_MARKERS[@]} >= $8 && \${#STAGE8_MARKERS[@]} >= $9 && \${#STAGE9_MARKERS[@]} >= \${10} && \${#STAGE10_MARKERS[@]} >= \${11} ))
SKIP_0_9_0="\${12:-}"
for m in "\${BUNDLE_MARKERS[@]}"; do [[ "$BUNDLE" == *"$m"* ]] || { echo "missing ascii marker: $m" >&2; exit 1; }; done
for m in "\${HOTFIX_MARKERS[@]}"; do bundle_has "$m" || { echo "missing 0.6.1 marker: $m" >&2; exit 1; }; done
for m in "\${STAGE2_MARKERS[@]}"; do bundle_has "$m" || { echo "missing 0.7.0 marker: $m" >&2; exit 1; }; done
for m in "\${STAGE3_MARKERS[@]}"; do bundle_has "$m" || { echo "missing 0.8.0 marker: $m" >&2; exit 1; }; done
for m in "\${STAGE4_MARKERS[@]}"; do
  if [[ -n "$SKIP_0_9_0" && "$m" == "$SKIP_0_9_0" ]]; then continue; fi
  bundle_has "$m" || { echo "missing 0.9.0 marker: $m" >&2; exit 1; }
done
for m in "\${STAGE5_MARKERS[@]}"; do bundle_has "$m" || { echo "missing 0.10.0 marker: $m" >&2; exit 1; }; done
for m in "\${STAGE6_MARKERS[@]}"; do bundle_has "$m" || { echo "missing 0.11.0 marker: $m" >&2; exit 1; }; done
for m in "\${STAGE7_MARKERS[@]}"; do bundle_has "$m" || { echo "missing 0.11.1 marker: $m" >&2; exit 1; }; done
for m in "\${STAGE8_MARKERS[@]}"; do bundle_has "$m" || { echo "missing 0.11.2 marker: $m" >&2; exit 1; }; done
for m in "\${STAGE9_MARKERS[@]}"; do bundle_has "$m" || { echo "missing 0.12.0 marker: $m" >&2; exit 1; }; done
for m in "\${STAGE10_MARKERS[@]}"; do bundle_has "$m" || { echo "missing 0.12.1 marker: $m" >&2; exit 1; }; done
for m in "\${STALE_MARKERS[@]}"; do if bundle_has "$m"; then echo "stale marker present: $m" >&2; exit 1; fi; done
echo "bundle markers OK: \${#BUNDLE_MARKERS[@]}+\${#HOTFIX_MARKERS[@]}+\${#STAGE2_MARKERS[@]}+\${#STAGE3_MARKERS[@]}+\${#STAGE4_MARKERS[@]}+\${#STAGE5_MARKERS[@]}+\${#STAGE6_MARKERS[@]}+\${#STAGE7_MARKERS[@]}+\${#STAGE8_MARKERS[@]}+\${#STAGE9_MARKERS[@]}+\${#STAGE10_MARKERS[@]} present, \${#STALE_MARKERS[@]} absent"
`;

async function productionBundle(request: import('@playwright/test').APIRequestContext): Promise<string> {
  const index = await (await request.get('/')).text();
  expect(index).toContain('<div id="root"></div>');
  const assets = [...index.matchAll(/src="(\/assets\/[^"]+\.js)"/g)].map((m) => m[1]);
  expect(assets.length).toBeGreaterThan(0);
  let bundle = '';
  for (const a of assets) {
    const res = await request.get(a);
    expect(res.status()).toBe(200);
    bundle += await res.text();
  }
  const dir = mkdtempSync(join(tmpdir(), 'aegis-bundle-'));
  const file = join(dir, 'bundle.js');
  writeFileSync(file, bundle, 'utf8');
  return file;
}

const run = (name: string, file: string, minStage2: number, minStage3 = 0, minStage4 = 0, minStage5 = 0, minStage6 = 0, minStage7 = 0, minStage8 = 0, minStage9 = 0, minStage10 = 0, skip090 = '') =>
  execFileSync('bash', ['-c', CHECK, 'check', installer(name), file, String(minStage2), String(minStage3), String(minStage4), String(minStage5), String(minStage6), String(minStage7), String(minStage8), String(minStage9), String(minStage10), skip090], { encoding: 'utf8' });

// Маркер 0.9.0, переформулированный аудитом 2026-12-01 (в 0.10.0 это устаревшая строка).
const REWORDED_0_9_0 = 'При отказе пострадают ';

for (const [name, minStage2, minStage3, minStage4, minStage5, minStage6, minStage7, minStage8, minStage9, minStage10, skip090] of [
  ['install_frontend_0_6_1.sh', 0, 0, 0, 0, 0, 0, 0, 0, 0, ''],
  ['install_frontend_0_7_0.sh', 6, 0, 0, 0, 0, 0, 0, 0, 0, ''],
  ['install_frontend_0_8_0.sh', 6, 13, 0, 0, 0, 0, 0, 0, 0, ''],
  ['install_frontend_0_9_0.sh', 6, 13, 9, 0, 0, 0, 0, 0, 0, REWORDED_0_9_0],
  ['install_frontend_0_10_0.sh', 6, 13, 8, 3, 0, 0, 0, 0, 0, ''],
  ['install_frontend_0_11_0.sh', 6, 13, 8, 3, 6, 0, 0, 0, 0, ''],
  ['install_frontend_0_11_1.sh', 6, 13, 8, 3, 6, 6, 0, 0, 0, ''],
  ['install_frontend_0_11_2.sh', 6, 13, 8, 3, 6, 6, 3, 0, 0, ''],
  ['install_frontend_0_12_0.sh', 6, 13, 8, 3, 6, 6, 3, 7, 0, ''],
  ['install_frontend_0_12_1.sh', 6, 13, 8, 3, 6, 6, 3, 7, 17, ''],
] as const) {
  test(`production-бандл проходит проверку маркеров ${name}`, async ({ request }) => {
    const file = await productionBundle(request);
    expect(run(name, file, minStage2, minStage3, minStage4, minStage5, minStage6, minStage7, minStage8, minStage9, minStage10, skip090)).toContain('bundle markers OK');
  });
}

test('проверка 0.9.0 без пропуска падает ровно на переформулированном тексте карты', async ({ request }) => {
  const file = await productionBundle(request);
  expect(() => run('install_frontend_0_9_0.sh', file, 6, 13, 9)).toThrow(new RegExp(`missing 0\\.9\\.0 marker: ${REWORDED_0_9_0}`));
});

// Убрать строку из бандла вместе с её \uXXXX-формой (esbuild может экранировать кириллицу).
const escaped = (text: string) => [...text].map((c) => (c.charCodeAt(0) > 127 ? `\\u${c.charCodeAt(0).toString(16).padStart(4, '0')}` : c)).join('');
const without = (bundle: string, text: string, replacement: string) =>
  bundle.split(text).join(replacement).split(escaped(text)).join(replacement);

test('проверка 0.9.0 падает без маркера Workspace Infrastructure и при устаревшей строке', async ({ request }) => {
  const file = await productionBundle(request);
  const real = readFileSync(file, 'utf8');
  const dir = mkdtempSync(join(tmpdir(), 'aegis-bundle-bad-0-9-0-'));
  for (const [marker, replacement] of [
    ['/workspace/infrastructure', '/workspace/infra'],
    ['Открыть цифровую модель', 'Открыть модель'],
    ['Название актива недоступно', 'Неизвестный актив'],
  ] as const) {
    const missing = join(dir, `missing-${replacement.replace(/\W/g, '_')}.js`);
    writeFileSync(missing, without(real, marker, replacement), 'utf8');
    expect(() => run('install_frontend_0_9_0.sh', missing, 6, 13, 9, 0, 0, 0, 0, 0, 0, REWORDED_0_9_0)).toThrow(new RegExp(`missing 0\\.9\\.0 marker: ${marker.replace(/[/.*+?^${}()|[\]\\]/g, '\\$&')}`));
  }
  const stale = join(dir, 'stale.js');
  writeFileSync(stale, `${real}\n"Обновите frontend"`, 'utf8');
  expect(() => run('install_frontend_0_9_0.sh', stale, 6, 13, 9, 0, 0, 0, 0, 0, 0, REWORDED_0_9_0)).toThrow(/stale marker present: Обновите frontend/);
});

test('проверка 0.10.0 падает без маркеров 0.10.0, на старом тексте карты и при устаревшей строке', async ({ request }) => {
  const file = await productionBundle(request);
  const real = readFileSync(file, 'utf8');
  const dir = mkdtempSync(join(tmpdir(), 'aegis-bundle-bad-0-10-0-'));
  for (const [marker, replacement] of [
    ['Потенциально затрагиваемых активов', 'Затронуто активов'],
    ['Целевое RTO', 'RTO'],
    ['не рассчитывается', 'нет данных'],
  ] as const) {
    const missing = join(dir, `missing-${replacement.replace(/\W/g, '_')}.js`);
    writeFileSync(missing, without(real, marker, replacement), 'utf8');
    expect(() => run('install_frontend_0_10_0.sh', missing, 6, 13, 8, 3)).toThrow(new RegExp(`missing 0\\.10\\.0 marker: ${marker}`));
  }
  // Маркер Workspace Infrastructure (0.9.0) по-прежнему обязателен.
  const noInfra = join(dir, 'no-infrastructure.js');
  writeFileSync(noInfra, without(real, '/workspace/infrastructure', '/workspace/infra'), 'utf8');
  expect(() => run('install_frontend_0_10_0.sh', noInfra, 6, 13, 8, 3)).toThrow(/missing 0\.9\.0 marker: \/workspace\/infrastructure/);
  // Старый текст карты 0.9.0 — устаревшая строка.
  const oldText = join(dir, 'old-impact-text.js');
  writeFileSync(oldText, `${real}\n\`При отказе пострадают \${n}\``, 'utf8');
  expect(() => run('install_frontend_0_10_0.sh', oldText, 6, 13, 8, 3)).toThrow(/stale marker present: При отказе пострадают /);
  const stale = join(dir, 'stale.js');
  writeFileSync(stale, `${real}\n"Обновите frontend"`, 'utf8');
  expect(() => run('install_frontend_0_10_0.sh', stale, 6, 13, 8, 3)).toThrow(/stale marker present: Обновите frontend/);
});

test('проверка 0.11.0 падает без маркеров 0.11.0 (переключатель языка), без маркера 0.10.0 и при устаревшей строке', async ({ request }) => {
  const file = await productionBundle(request);
  const real = readFileSync(file, 'utf8');
  const dir = mkdtempSync(join(tmpdir(), 'aegis-bundle-bad-0-11-0-'));
  for (const [marker, replacement] of [
    ['aegis.lang', 'aegis.locale'],
    ['Қазақша', 'Қазақ тілі'],
    ['English', 'Англ'],
    ['Язык интерфейса', 'Язык'],
    ['Interface language', 'Language'],
    ['Интерфейс тілі', 'Тіл'],
  ] as const) {
    const missing = join(dir, `missing-${replacement.replace(/\W/g, '_')}.js`);
    writeFileSync(missing, without(real, marker, replacement), 'utf8');
    expect(() => run('install_frontend_0_11_0.sh', missing, 6, 13, 8, 3, 6)).toThrow(new RegExp(`missing 0\\.11\\.0 marker: ${marker.replace(/[/.*+?^${}()|[\]\\]/g, '\\$&')}`));
  }
  // Маркеры 0.10.0 и 0.9.0 по-прежнему обязательны.
  const noRto = join(dir, 'no-rto.js');
  writeFileSync(noRto, without(real, 'Целевое RTO', 'RTO'), 'utf8');
  expect(() => run('install_frontend_0_11_0.sh', noRto, 6, 13, 8, 3, 6)).toThrow(/missing 0\.10\.0 marker: Целевое RTO/);
  const noInfra = join(dir, 'no-infrastructure.js');
  writeFileSync(noInfra, without(real, '/workspace/infrastructure', '/workspace/infra'), 'utf8');
  expect(() => run('install_frontend_0_11_0.sh', noInfra, 6, 13, 8, 3, 6)).toThrow(/missing 0\.9\.0 marker: \/workspace\/infrastructure/);
  // Старый текст карты 0.9.0 и строка 0.6.0 — устаревшие строки.
  const oldText = join(dir, 'old-impact-text.js');
  writeFileSync(oldText, `${real}\n\`При отказе пострадают \${n}\``, 'utf8');
  expect(() => run('install_frontend_0_11_0.sh', oldText, 6, 13, 8, 3, 6)).toThrow(/stale marker present: При отказе пострадают /);
  const stale = join(dir, 'stale.js');
  writeFileSync(stale, `${real}\n"Обновите frontend"`, 'utf8');
  expect(() => run('install_frontend_0_11_0.sh', stale, 6, 13, 8, 3, 6)).toThrow(/stale marker present: Обновите frontend/);
});

test('проверка 0.11.1 падает без маркеров 0.11.1 (переведённые сообщения сервера), без маркера 0.11.0 и при устаревшей строке', async ({ request }) => {
  const file = await productionBundle(request);
  const real = readFileSync(file, 'utf8');
  const dir = mkdtempSync(join(tmpdir(), 'aegis-bundle-bad-0-11-1-'));
  for (const [marker, replacement] of [
    ['Текст сервера', 'Сообщение сервера'],
    ['Сервер мәтіні', 'Мәтін'],
    ['Не удалось войти', 'Вход не удался'],
    ['Кіру мүмкін болмады', 'Кіру қатесі'],
    ['Обязательное поле', 'Нужно поле'],
    ['Міндетті өріс', 'Өріс керек'],
  ] as const) {
    const missing = join(dir, `missing-${replacement.replace(/\W/g, '_')}.js`);
    writeFileSync(missing, without(real, marker, replacement), 'utf8');
    expect(() => run('install_frontend_0_11_1.sh', missing, 6, 13, 8, 3, 6, 6)).toThrow(new RegExp(`missing 0\.11\.1 marker: ${marker.replace(/[/.*+?^${}()|[\]\\]/g, '\\$&')}`));
  }
  // Маркеры 0.11.0, 0.10.0 и 0.9.0 по-прежнему обязательны.
  const noLang = join(dir, 'no-lang.js');
  writeFileSync(noLang, without(real, 'aegis.lang', 'aegis.locale'), 'utf8');
  expect(() => run('install_frontend_0_11_1.sh', noLang, 6, 13, 8, 3, 6, 6)).toThrow(/missing 0\.11\.0 marker: aegis\.lang/);
  const noRto = join(dir, 'no-rto.js');
  writeFileSync(noRto, without(real, 'Целевое RTO', 'RTO'), 'utf8');
  expect(() => run('install_frontend_0_11_1.sh', noRto, 6, 13, 8, 3, 6, 6)).toThrow(/missing 0\.10\.0 marker: Целевое RTO/);
  const noInfra = join(dir, 'no-infrastructure.js');
  writeFileSync(noInfra, without(real, '/workspace/infrastructure', '/workspace/infra'), 'utf8');
  expect(() => run('install_frontend_0_11_1.sh', noInfra, 6, 13, 8, 3, 6, 6)).toThrow(/missing 0\.9\.0 marker: \/workspace\/infrastructure/);
  // Старый текст карты 0.9.0 и строка 0.6.0 — устаревшие строки.
  const oldText = join(dir, 'old-impact-text.js');
  writeFileSync(oldText, `${real}\n\`При отказе пострадают \${n}\``, 'utf8');
  expect(() => run('install_frontend_0_11_1.sh', oldText, 6, 13, 8, 3, 6, 6)).toThrow(/stale marker present: При отказе пострадают /);
  const stale = join(dir, 'stale.js');
  writeFileSync(stale, `${real}\n"Обновите frontend"`, 'utf8');
  expect(() => run('install_frontend_0_11_1.sh', stale, 6, 13, 8, 3, 6, 6)).toThrow(/stale marker present: Обновите frontend/);
});

test('проверка 0.11.2 падает без маркеров 0.11.2 (демо-данные на английском и казахском), без маркера 0.11.1 и при устаревшей строке', async ({ request }) => {
  const file = await productionBundle(request);
  const real = readFileSync(file, 'utf8');
  const dir = mkdtempSync(join(tmpdir(), 'aegis-bundle-bad-0-11-2-'));
  for (const [marker, replacement] of [
    ['Төлем сервисі', 'Төлем'],
    ['Data centre power failure halts most of the environment', 'Power failure'],
    ['ДОД электр қоректенуінің істен шығуы контурдың көп бөлігін тоқтатады', 'ДОД электр қоректенуі'],
  ] as const) {
    const missing = join(dir, `missing-${replacement.replace(/\W/g, '_')}.js`);
    writeFileSync(missing, without(real, marker, replacement), 'utf8');
    expect(() => run('install_frontend_0_11_2.sh', missing, 6, 13, 8, 3, 6, 6, 3)).toThrow(new RegExp(`missing 0\\.11\\.2 marker: ${marker.replace(/[/.*+?^${}()|[\]\\]/g, '\\$&')}`));
  }
  // Маркеры 0.11.1, 0.11.0, 0.10.0 и 0.9.0 по-прежнему обязательны.
  const noServerText = join(dir, 'no-server-text.js');
  writeFileSync(noServerText, without(real, 'Текст сервера', 'Сообщение сервера'), 'utf8');
  expect(() => run('install_frontend_0_11_2.sh', noServerText, 6, 13, 8, 3, 6, 6, 3)).toThrow(/missing 0\.11\.1 marker: Текст сервера/);
  const noLang = join(dir, 'no-lang.js');
  writeFileSync(noLang, without(real, 'aegis.lang', 'aegis.locale'), 'utf8');
  expect(() => run('install_frontend_0_11_2.sh', noLang, 6, 13, 8, 3, 6, 6, 3)).toThrow(/missing 0\.11\.0 marker: aegis\.lang/);
  const noRto = join(dir, 'no-rto.js');
  writeFileSync(noRto, without(real, 'Целевое RTO', 'RTO'), 'utf8');
  expect(() => run('install_frontend_0_11_2.sh', noRto, 6, 13, 8, 3, 6, 6, 3)).toThrow(/missing 0\.10\.0 marker: Целевое RTO/);
  const noInfra = join(dir, 'no-infrastructure.js');
  writeFileSync(noInfra, without(real, '/workspace/infrastructure', '/workspace/infra'), 'utf8');
  expect(() => run('install_frontend_0_11_2.sh', noInfra, 6, 13, 8, 3, 6, 6, 3)).toThrow(/missing 0\.9\.0 marker: \/workspace\/infrastructure/);
  // Старый текст карты 0.9.0 и строка 0.6.0 — устаревшие строки.
  const oldText = join(dir, 'old-impact-text.js');
  writeFileSync(oldText, `${real}\n\`При отказе пострадают \${n}\``, 'utf8');
  expect(() => run('install_frontend_0_11_2.sh', oldText, 6, 13, 8, 3, 6, 6, 3)).toThrow(/stale marker present: При отказе пострадают /);
  const stale = join(dir, 'stale.js');
  writeFileSync(stale, `${real}\n"Обновите frontend"`, 'utf8');
  expect(() => run('install_frontend_0_11_2.sh', stale, 6, 13, 8, 3, 6, 6, 3)).toThrow(/stale marker present: Обновите frontend/);
});

test('проверка 0.12.1 падает без маркеров 0.12.1 (финансовые данные в рабочем пространстве), без маркера 0.12.0 и при устаревшей строке', async ({ request }) => {
  const file = await productionBundle(request);
  const real = readFileSync(file, 'utf8');
  const dir = mkdtempSync(join(tmpdir(), 'aegis-bundle-bad-0-12-0-'));
  for (const [marker, replacement] of [
    ['Финансовые последствия', 'Последствия'],
    ['Денежная оценка рисков', 'Оценка рисков'],
    ['Составляющие ущерба', 'Составляющие'],
    ['Financial impact', 'Impact'],
    ['Money view of risks', 'Risks'],
    ['Қаржылық салдар', 'Салдар'],
    ['Тәуекелдердің ақшалай бағасы', 'Тәуекел бағасы'],
    ['Оба запуска — для сравнения', 'Оба запуска'],
    ['Both runs — for comparison', 'Both runs'],
    ['Екі іске қосу — салыстыру үшін', 'Екі іске қосу'],
    ['Запустить оба расчёта', 'Запустить'],
    ['Ожидаемый ущерб от сценария', 'Ущерб'],
    ['Expected damage from the scenario', 'Damage'],
    ['Сценарийден күтілетін залал', 'Залал'],
    ['Критических и высоких: до мер', 'Критических'],
    ['Critical and high: before controls', 'Critical'],
    ['Күрделі және жоғары: шараларға дейін', 'Күрделі'],
  ] as const) {
    const missing = join(dir, `missing-${replacement.replace(/\W/g, '_')}.js`);
    writeFileSync(missing, without(real, marker, replacement), 'utf8');
    expect(() => run('install_frontend_0_12_1.sh', missing, 6, 13, 8, 3, 6, 6, 3, 7, 7)).toThrow(new RegExp(`missing 0\\.12\\.1 marker: ${marker.replace(/[/.*+?^${}()|[\]\\]/g, '\\$&')}`));
  }
  const noFin = join(dir, 'no-fin.js');
  writeFileSync(noFin, without(real, 'Ущерб по бизнес-сервисам', 'Ущерб'), 'utf8');
  expect(() => run('install_frontend_0_12_1.sh', noFin, 6, 13, 8, 3, 6, 6, 3, 7, 7)).toThrow(/missing 0\.12\.0 marker: Ущерб по бизнес-сервисам/);
  const noDemo = join(dir, 'no-demo.js');
  writeFileSync(noDemo, without(real, 'Төлем сервисі', 'Төлем'), 'utf8');
  expect(() => run('install_frontend_0_12_1.sh', noDemo, 6, 13, 8, 3, 6, 6, 3, 7, 7)).toThrow(/missing 0\.11\.2 marker: Төлем сервисі/);
  // Маркеры 0.11.1, 0.11.0, 0.10.0 и 0.9.0 по-прежнему обязательны.
  const noServerText = join(dir, 'no-server-text.js');
  writeFileSync(noServerText, without(real, 'Текст сервера', 'Сообщение сервера'), 'utf8');
  expect(() => run('install_frontend_0_12_1.sh', noServerText, 6, 13, 8, 3, 6, 6, 3, 7, 7)).toThrow(/missing 0\.11\.1 marker: Текст сервера/);
  const noLang = join(dir, 'no-lang.js');
  writeFileSync(noLang, without(real, 'aegis.lang', 'aegis.locale'), 'utf8');
  expect(() => run('install_frontend_0_12_1.sh', noLang, 6, 13, 8, 3, 6, 6, 3, 7, 7)).toThrow(/missing 0\.11\.0 marker: aegis\.lang/);
  const noRto = join(dir, 'no-rto.js');
  writeFileSync(noRto, without(real, 'Целевое RTO', 'RTO'), 'utf8');
  expect(() => run('install_frontend_0_12_1.sh', noRto, 6, 13, 8, 3, 6, 6, 3, 7, 7)).toThrow(/missing 0\.10\.0 marker: Целевое RTO/);
  const noInfra = join(dir, 'no-infrastructure.js');
  writeFileSync(noInfra, without(real, '/workspace/infrastructure', '/workspace/infra'), 'utf8');
  expect(() => run('install_frontend_0_12_1.sh', noInfra, 6, 13, 8, 3, 6, 6, 3, 7, 7)).toThrow(/missing 0\.9\.0 marker: \/workspace\/infrastructure/);
  // Старый текст карты 0.9.0 и строка 0.6.0 — устаревшие строки.
  const oldText = join(dir, 'old-impact-text.js');
  writeFileSync(oldText, `${real}\n\`При отказе пострадают \${n}\``, 'utf8');
  expect(() => run('install_frontend_0_12_1.sh', oldText, 6, 13, 8, 3, 6, 6, 3, 7, 7)).toThrow(/stale marker present: При отказе пострадают /);
  const stale = join(dir, 'stale.js');
  writeFileSync(stale, `${real}\n"Обновите frontend"`, 'utf8');
  expect(() => run('install_frontend_0_12_1.sh', stale, 6, 13, 8, 3, 6, 6, 3, 7, 7)).toThrow(/stale marker present: Обновите frontend/);
});

test('проверка 0.12.0 падает без маркеров 0.12.0 (экраны финансового модуля FIN-1.0), без маркера 0.11.2 и при устаревшей строке', async ({ request }) => {
  const file = await productionBundle(request);
  const real = readFileSync(file, 'utf8');
  const dir = mkdtempSync(join(tmpdir(), 'aegis-bundle-bad-0-12-0-'));
  for (const [marker, replacement] of [
    ['Ущерб по бизнес-сервисам', 'Ущерб'],
    ['Экономика мер', 'Меры'],
    ['Штраф за нарушение RTO', 'Штраф'],
    ['Loss by business service', 'Loss'],
    ['Economics of security controls', 'Economics'],
    ['Бизнес-сервистер бойынша шығын', 'Шығын'],
    ['Шаралар экономикасы', 'Шаралар'],
  ] as const) {
    const missing = join(dir, `missing-${replacement.replace(/\W/g, '_')}.js`);
    writeFileSync(missing, without(real, marker, replacement), 'utf8');
    expect(() => run('install_frontend_0_12_0.sh', missing, 6, 13, 8, 3, 6, 6, 3, 7)).toThrow(new RegExp(`missing 0\\.12\\.0 marker: ${marker.replace(/[/.*+?^${}()|[\]\\]/g, '\\$&')}`));
  }
  const noDemo = join(dir, 'no-demo.js');
  writeFileSync(noDemo, without(real, 'Төлем сервисі', 'Төлем'), 'utf8');
  expect(() => run('install_frontend_0_12_0.sh', noDemo, 6, 13, 8, 3, 6, 6, 3, 7)).toThrow(/missing 0\.11\.2 marker: Төлем сервисі/);
  // Маркеры 0.11.1, 0.11.0, 0.10.0 и 0.9.0 по-прежнему обязательны.
  const noServerText = join(dir, 'no-server-text.js');
  writeFileSync(noServerText, without(real, 'Текст сервера', 'Сообщение сервера'), 'utf8');
  expect(() => run('install_frontend_0_12_0.sh', noServerText, 6, 13, 8, 3, 6, 6, 3, 7)).toThrow(/missing 0\.11\.1 marker: Текст сервера/);
  const noLang = join(dir, 'no-lang.js');
  writeFileSync(noLang, without(real, 'aegis.lang', 'aegis.locale'), 'utf8');
  expect(() => run('install_frontend_0_12_0.sh', noLang, 6, 13, 8, 3, 6, 6, 3, 7)).toThrow(/missing 0\.11\.0 marker: aegis\.lang/);
  const noRto = join(dir, 'no-rto.js');
  writeFileSync(noRto, without(real, 'Целевое RTO', 'RTO'), 'utf8');
  expect(() => run('install_frontend_0_12_0.sh', noRto, 6, 13, 8, 3, 6, 6, 3, 7)).toThrow(/missing 0\.10\.0 marker: Целевое RTO/);
  const noInfra = join(dir, 'no-infrastructure.js');
  writeFileSync(noInfra, without(real, '/workspace/infrastructure', '/workspace/infra'), 'utf8');
  expect(() => run('install_frontend_0_12_0.sh', noInfra, 6, 13, 8, 3, 6, 6, 3, 7)).toThrow(/missing 0\.9\.0 marker: \/workspace\/infrastructure/);
  // Старый текст карты 0.9.0 и строка 0.6.0 — устаревшие строки.
  const oldText = join(dir, 'old-impact-text.js');
  writeFileSync(oldText, `${real}\n\`При отказе пострадают \${n}\``, 'utf8');
  expect(() => run('install_frontend_0_12_0.sh', oldText, 6, 13, 8, 3, 6, 6, 3, 7)).toThrow(/stale marker present: При отказе пострадают /);
  const stale = join(dir, 'stale.js');
  writeFileSync(stale, `${real}\n"Обновите frontend"`, 'utf8');
  expect(() => run('install_frontend_0_12_0.sh', stale, 6, 13, 8, 3, 6, 6, 3, 7)).toThrow(/stale marker present: Обновите frontend/);
});

test('проверка 0.8.0 падает без маркера Workspace Stage 3, при старой формулировке и при устаревшей строке', async ({ request }) => {
  const file = await productionBundle(request);
  const real = readFileSync(file, 'utf8');
  const dir = mkdtempSync(join(tmpdir(), 'aegis-bundle-bad-0-8-0-'));
  for (const [marker, replacement] of [
    ['Затронутые активы', 'Активы'],
    ['/workspace/risks', '/workspace/r'],
    ['Открыть в Технической консоли', 'В консоль'],
    ['Назначить меры реагирования: уровень риска ', 'Назначить меры: '],
  ] as const) {
    const missing = join(dir, `missing-${replacement.replace(/\W/g, '_')}.js`);
    writeFileSync(missing, without(real, marker, replacement), 'utf8');
    expect(() => run('install_frontend_0_8_0.sh', missing, 6, 13)).toThrow(new RegExp(`missing 0\\.8\\.0 marker: ${marker.replace(/[/.*+?^${}()|[\]\\]/g, '\\$&')}`));
  }
  const preFix = join(dir, 'pre-fix.js');
  writeFileSync(preFix, `${real}\n"Назначить меры реагирования: уровень риска высокий."`, 'utf8');
  expect(() => run('install_frontend_0_8_0.sh', preFix, 6, 13)).toThrow(/stale marker present: уровень риска высокий\./);
  const stale = join(dir, 'stale.js');
  writeFileSync(stale, `${real}\n"Обновите frontend"`, 'utf8');
  expect(() => run('install_frontend_0_8_0.sh', stale, 6, 13)).toThrow(/stale marker present: Обновите frontend/);
});

test('проверка 0.7.0 падает без маркера Workspace Stage 2 и при устаревшей строке', async ({ request }) => {
  const file = await productionBundle(request);
  const real = readFileSync(file, 'utf8');
  const dir = mkdtempSync(join(tmpdir(), 'aegis-bundle-bad-'));
  // без «Краткий вывод» (и без его \\u-экранированной формы)
  const missing = join(dir, 'missing.js');
  writeFileSync(missing, real.split('Краткий вывод').join('Итог').replace(/\\u041a\\u0440\\u0430\\u0442\\u043a\\u0438\\u0439 \\u0432\\u044b\\u0432\\u043e\\u0434/gi, 'X'), 'utf8');
  expect(() => run('install_frontend_0_7_0.sh', missing, 6)).toThrow(/missing 0\.7\.0 marker: Краткий вывод/);
  const stale = join(dir, 'stale.js');
  writeFileSync(stale, `${real}\n"Обновите frontend"`, 'utf8');
  expect(() => run('install_frontend_0_7_0.sh', stale, 6)).toThrow(/stale marker present: Обновите frontend/);
});
