// Словарь синтетических ДЕМО-данных. В базе они хранятся по-русски; при языке EN или KK
// SPA показывает перевод. Ключ — точный русский текст (trim, схлопнутые пробелы).
// Данные, которые пользователь ввёл сам, в словаре не встречаются и показываются как есть.
// Правила и способ добавления записей: docs/i18n.md, раздел «Демо-данные».

import { getLang, type Lang } from './core';

type Entry = readonly [ru: string, en: string, kk: string];

/** Нормализация ключа: убрать крайние пробелы и схлопнуть повторяющиеся. */
export function normalizeDemoKey(text: string): string {
  return text.replace(/\s+/g, ' ').trim();
}

// --- Названия мер, общие для названия действия и самой меры -----------------------------------
const CTRL_BACKUP: Entry = ['неизменяемые резервные копии и EDR на СУБД', 'immutable backups and EDR on the DBMS', 'ДҚБЖ-дағы өзгермейтін резервтік көшірмелер және EDR'];
const CTRL_POWER: Entry = ['резервный ввод питания и ДГУ', 'redundant power feed and diesel generator', 'резервтік қуат кірісі және ДГҚ'];
const CTRL_BANK: Entry = ['резервный канал к банку-эквайеру', 'backup link to the acquiring bank', 'эквайер-банкке резервтік арна'];
const CTRL_PERIMETER: Entry = ['сегментация и IPS на периметре', 'segmentation and IPS at the perimeter', 'периметрдегі сегментация және IPS'];

const SET_RU = 'Демо: базовый набор мер защиты';
const SET_EN = 'Demo: baseline security control set';
const SET_KK = 'Демо: қорғау шараларының базалық жиынтығы';

const MODEL_RU = 'Демо-контур';
const MODEL_EN = 'Demo environment';
const MODEL_KK = 'Демо-контур';

// --- Генераторы строк с числами (русский вид должен совпадать с базой посимвольно) ------------
function action(c: Entry): Entry {
  return [`Внедрить меру «${c[0]}»`, `Implement the control “${c[1]}”`, `«${c[2]}» шарасын енгізу`];
}

function actionDescription(pct: number): Entry {
  return [
    `Мера из набора «${SET_RU}». В моделировании снижает среднее последствие на ${pct} %.`,
    `Control from the set “${SET_EN}”. In simulation it reduces the average consequence by ${pct}%.`,
    `«${SET_KK}» жиынтығындағы шара. Модельдеуде орташа салдарды ${pct} % төмендетеді.`,
  ];
}

function assessment(assets: number, pct: number): Entry {
  return [
    `Допущение для демонстрации: вероятность — по вероятности начального отказа в сценарии, последствие — по детерминированному расчёту (${assets} затронутых активов) и критичности сервисов. Остаточная оценка — после набора мер «${SET_RU}» (снижение ${pct} %).`,
    `Assumption for the demonstration: likelihood follows the initial failure probability in the scenario; consequence follows the deterministic calculation (${assets} affected assets) and service criticality. The residual assessment is made after applying the control set “${SET_EN}” (${pct}% reduction).`,
    `Демонстрацияға арналған жорамал: ықтималдық — сценарийдегі бастапқы істен шығу ықтималдығы бойынша, салдар — детерминделген есеп (${assets} зардап шеккен актив) және сервистердің маңыздылығы бойынша. Қалдық бағалау — «${SET_KK}» қолданылғаннан кейін (${pct} % төмендеу).`,
  ];
}

function riskDescription(scn: Entry, noCtl: string, withCtl: string, pct: number): Entry {
  const dec = (s: string) => s.replace(',', '.');
  return [
    `Демонстрационный риск на синтетических данных. Основан на моделировании сценария «${scn[0]}» на модели «${MODEL_RU}» v9: 500 вероятностных повторов, без мер и с мерами защиты при одинаковых случайных событиях. Средний показатель последствий: ${noCtl} без мер и ${withCtl} с мерами — снижение на ${pct} %. Это расчётная оценка, а не данные реального инцидента.`,
    `Demonstration risk based on synthetic data. It is derived from simulating the scenario “${scn[1]}” on the “${MODEL_EN}” model v9: 500 probabilistic repetitions, without controls and with security controls under identical random events. Average consequence score: ${dec(noCtl)} without controls and ${dec(withCtl)} with controls, a ${pct}% reduction. This is a calculated estimate, not real incident data.`,
    `Синтетикалық деректердегі демонстрациялық тәуекел. «${MODEL_KK}» v9 моделінде «${scn[2]}» сценарийін модельдеуге негізделген: 500 ықтималдықты қайталау, бірдей кездейсоқ оқиғалар кезінде шараларсыз және қорғау шараларымен. Салдардың орташа көрсеткіші: шараларсыз ${noCtl}, шаралармен ${withCtl}, яғни ${pct} % төмендеу. Бұл есептік бағалау, нақты инцидент деректері емес.`,
  ];
}

// --- Сценарии (названия в тексте описания риска стоят в нижнем регистре, как в базе) -----------
const SCN_BANK: Entry = ['Демо: атака на шлюз банка-эквайера', 'Demo: attack on the acquiring bank gateway', 'Демо: эквайер-банк шлюзіне шабуыл'];
const SCN_PERIMETER: Entry = ['Демо: компрометация периметра', 'Demo: perimeter compromise', 'Демо: периметрдің бұзылуы'];
const SCN_POWER: Entry = ['Демо: отказ электропитания ЦОД', 'Demo: data centre power failure', 'Демо: ДОД электр қоректенуінің істен шығуы'];
const SCN_DBMS: Entry = ['Демо: шифровальщик в СУБД ядра', 'Demo: ransomware on the core DBMS', 'Демо: ядро ДҚБЖ-дағы шифрлаушы зиянды бағдарлама'];
const lower = (e: Entry): Entry => [e[0][0] + e[0].slice(1).toLowerCase(), e[1], e[2]];

const ENTRIES: readonly Entry[] = [
  // Модель
  [`${MODEL_RU}: региональный сервис-провайдер (синтетический)`, `${MODEL_EN}: regional service provider (synthetic)`, `${MODEL_KK}: өңірлік қызмет провайдері (синтетикалық)`],
  [
    'Синтетическая демонстрационная модель AEGIS-DEMO-INFRA-1.0. Не описывает реальную организацию. Веса, вероятности распространения, задержки, RTO/RPO и составы групп резервирования — допущения для демонстрации, а не измерения.',
    'Synthetic demonstration model AEGIS-DEMO-INFRA-1.0. It does not describe a real organization. Weights, propagation probabilities, delays, RTO/RPO and redundancy group compositions are assumptions for demonstration, not measurements.',
    'AEGIS-DEMO-INFRA-1.0 синтетикалық демонстрациялық моделі. Нақты ұйымды сипаттамайды. Салмақтар, таралу ықтималдықтары, кідірістер, RTO/RPO және резервтеу топтарының құрамы — өлшемдер емес, демонстрацияға арналған жорамалдар.',
  ],

  // Бизнес-сервисы
  ['Внутренний офис и документооборот', 'Internal office and document management', 'Ішкі кеңсе және құжат айналымы'],
  ['Выставление счетов', 'Invoicing', 'Шот ұсыну'],
  ['Личный кабинет клиента', 'Customer account area', 'Клиенттің жеке кабинеті'],
  ['Обслуживание обращений', 'Customer request handling', 'Өтініштерге қызмет көрсету'],
  ['Онлайн-платежи клиентов', 'Customer online payments', 'Клиенттердің онлайн төлемдері'],

  // Технические компоненты
  ['API мобильного приложения', 'Mobile app API', 'Мобильді қосымша API-і'],
  ['CRM обслуживания клиентов', 'Customer service CRM', 'Клиенттерге қызмет көрсету CRM-і'],
  ['SIEM мониторинга безопасности', 'Security monitoring SIEM', 'Қауіпсіздік мониторингінің SIEM-і'],
  ['SMS-провайдер', 'SMS provider', 'SMS-провайдер'],
  ['VPN-шлюз удалённого доступа', 'Remote access VPN gateway', 'Қашықтан қолжетімділіктің VPN-шлюзі'],
  ['WAF веб-приложений', 'Web application WAF', 'Веб-қосымшалар WAF-ы'],
  ['Балансировщик нагрузки 1', 'Load balancer 1', 'Жүктеме балансшысы 1'],
  ['Балансировщик нагрузки 2', 'Load balancer 2', 'Жүктеме балансшысы 2'],
  ['Биллинг', 'Billing', 'Биллинг'],
  ['Внутренний DNS', 'Internal DNS', 'Ішкі DNS'],
  ['Интеграционная шина', 'Integration bus', 'Интеграциялық шина'],
  ['Кластер виртуализации', 'Virtualization cluster', 'Виртуализация кластері'],
  ['Межсетевой экран периметра 1', 'Perimeter firewall 1', 'Периметрдің желіаралық экраны 1'],
  ['Межсетевой экран периметра 2', 'Perimeter firewall 2', 'Периметрдің желіаралық экраны 2'],
  ['Объектное хранилище (узел 1)', 'Object storage (node 1)', 'Объектілік қойма (1-түйін)'],
  ['Объектное хранилище (узел 2)', 'Object storage (node 2)', 'Объектілік қойма (2-түйін)'],
  ['Объектное хранилище (узел 3)', 'Object storage (node 3)', 'Объектілік қойма (3-түйін)'],
  ['Платёжный сервис', 'Payment service', 'Төлем сервисі'],
  ['Портал клиентов', 'Customer portal', 'Клиенттер порталы'],
  ['Почтовый сервер', 'Mail server', 'Пошта сервері'],
  ['СУБД CRM', 'CRM DBMS', 'CRM ДҚБЖ-сі'],
  ['СУБД биллинга', 'Billing DBMS', 'Биллинг ДҚБЖ-сі'],
  ['СУБД ядра (узел 1)', 'Core DBMS (node 1)', 'Ядро ДҚБЖ-сі (1-түйін)'],
  ['СУБД ядра (узел 2)', 'Core DBMS (node 2)', 'Ядро ДҚБЖ-сі (2-түйін)'],
  ['Сервер времени NTP', 'NTP time server', 'NTP уақыт сервері'],
  ['Сервис аутентификации клиентов', 'Customer authentication service', 'Клиенттерді аутентификациялау сервисі'],
  ['Система резервного копирования', 'Backup system', 'Резервтік көшіру жүйесі'],
  ['Служба каталогов', 'Directory service', 'Каталог қызметі'],
  ['Удостоверяющий центр PKI', 'PKI certification authority', 'PKI куәландырушы орталығы'],
  ['Шлюз банка-эквайера', 'Acquiring bank gateway', 'Эквайер-банк шлюзі'],
  ['Электронный документооборот', 'Electronic document management', 'Электрондық құжат айналымы'],
  ['Электропитание ЦОД (ИБП)', 'Data centre power (UPS)', 'ДОД электр қоректенуі (ҮҚК)'],

  // Меры защиты и набор мер
  [`Демо: ${CTRL_BACKUP[0]}`, `Demo: ${CTRL_BACKUP[1]}`, `Демо: ${CTRL_BACKUP[2]}`],
  [`Демо: ${CTRL_POWER[0]}`, `Demo: ${CTRL_POWER[1]}`, `Демо: ${CTRL_POWER[2]}`],
  [`Демо: ${CTRL_BANK[0]}`, `Demo: ${CTRL_BANK[1]}`, `Демо: ${CTRL_BANK[2]}`],
  [`Демо: ${CTRL_PERIMETER[0]}`, `Demo: ${CTRL_PERIMETER[1]}`, `Демо: ${CTRL_PERIMETER[2]}`],
  ['Снижает вероятность компрометации межсетевого экрана периметра.', 'Reduces the probability of a perimeter firewall compromise.', 'Периметрдің желіаралық экранының бұзылу ықтималдығын төмендетеді.'],
  ['Снижает вероятность недоступности шлюза банка-эквайера.', 'Reduces the probability of the acquiring bank gateway becoming unavailable.', 'Эквайер-банк шлюзінің қолжетімсіз болу ықтималдығын төмендетеді.'],
  ['Снижает вероятность отказа электропитания ЦОД.', 'Reduces the probability of a data centre power failure.', 'ДОД электр қоректенуінің істен шығу ықтималдығын төмендетеді.'],
  ['Снижает вероятность шифрования узлов СУБД ядра.', 'Reduces the probability of core DBMS nodes being encrypted.', 'Ядро ДҚБЖ түйіндерінің шифрлану ықтималдығын төмендетеді.'],
  [SET_RU, SET_EN, SET_KK],

  // Наборы параметров моделирования
  ['Демо: Монте-Карло 500 итераций', 'Demo: Monte Carlo, 500 iterations', 'Демо: Монте-Карло, 500 итерация'],
  ['Демо: детерминированный расчёт', 'Demo: deterministic calculation', 'Демо: детерминделген есеп'],

  // Сценарии
  SCN_BANK,
  SCN_PERIMETER,
  SCN_POWER,
  SCN_DBMS,
  ['Синтетический сценарий: компрометация межсетевого экрана периметра 1, деградация балансировки и WAF.', 'Synthetic scenario: compromise of perimeter firewall 1, degraded load balancing and WAF.', 'Синтетикалық сценарий: периметрдің 1-желіаралық экранының бұзылуы, балансты реттеу мен WAF-тың нашарлауы.'],
  ['Синтетический сценарий: недоступность внешнего шлюза банка-эквайера.', 'Synthetic scenario: unavailability of the external acquiring bank gateway.', 'Синтетикалық сценарий: эквайер-банктің сыртқы шлюзінің қолжетімсіздігі.'],
  ['Синтетический сценарий: отказ ИБП и каскад через кластер виртуализации.', 'Synthetic scenario: UPS failure and a cascade through the virtualization cluster.', 'Синтетикалық сценарий: ҮҚК істен шығуы және виртуализация кластері арқылы каскад.'],
  ['Синтетический сценарий: шифрование обоих узлов СУБД ядра.', 'Synthetic scenario: encryption of both core DBMS nodes.', 'Синтетикалық сценарий: ядро ДҚБЖ-сінің екі түйінінің де шифрлануы.'],

  // Реестр рисков
  ['Компрометация периметра открывает доступ к клиентским сервисам', 'Perimeter compromise opens access to customer services', 'Периметрдің бұзылуы клиенттік сервистерге қол жеткізуді ашады'],
  ['Недоступность шлюза банка-эквайера останавливает онлайн-платежи', 'Acquiring bank gateway outage halts online payments', 'Эквайер-банк шлюзінің қолжетімсіздігі онлайн төлемдерді тоқтатады'],
  ['Отказ электропитания ЦОД останавливает большую часть контура', 'Data centre power failure halts most of the environment', 'ДОД электр қоректенуінің істен шығуы контурдың көп бөлігін тоқтатады'],
  ['Шифровальщик в СУБД ядра нарушает аутентификацию и платежи', 'Ransomware on the core DBMS disrupts authentication and payments', 'Ядро ДҚБЖ-сіндегі шифрлаушы зиянды бағдарлама аутентификация мен төлемдерді бұзады'],
  riskDescription(lower(SCN_BANK), '2,9', '1,4', 50),
  riskDescription(lower(SCN_PERIMETER), '3,5', '1,4', 61),
  riskDescription(lower(SCN_POWER), '13,5', '3,7', 73),
  riskDescription(lower(SCN_DBMS), '5,2', '1,5', 71),
  // Исправленный регистр аббревиатур (ЦОД, СУБД); строки выше — прежний текст, он ещё может быть на действующих стендах.
  riskDescription(SCN_POWER, '13,5', '3,7', 73),
  riskDescription(SCN_DBMS, '5,2', '1,5', 71),

  // Действия по реагированию
  action(CTRL_BACKUP),
  action(CTRL_POWER),
  action(CTRL_BANK),
  action(CTRL_PERIMETER),
  actionDescription(50),
  actionDescription(61),
  actionDescription(71),
  actionDescription(73),

  // Обоснования оценок
  assessment(20, 73),
  assessment(3, 61),
  assessment(4, 50),
  assessment(5, 71),
];

const LANG_INDEX: Record<Exclude<Lang, 'ru'>, 1 | 2> = { en: 1, kk: 2 };

let index: ReadonlyMap<string, Entry> | undefined;

function entries(): ReadonlyMap<string, Entry> {
  if (!index) index = new Map(ENTRIES.map((e) => [normalizeDemoKey(e[0]), e] as const));
  return index;
}

/** Все русские ключи словаря (для тестов и сверки с базой). */
export function demoKeys(): string[] {
  return [...entries().keys()];
}

/** Перевод демо-текста на заданный язык; для неизвестного текста и для RU — сам текст. */
export function localizeDataIn(lang: Lang, text: string): string {
  if (lang === 'ru' || !text) return text;
  const hit = entries().get(normalizeDemoKey(text));
  return hit ? hit[LANG_INDEX[lang]] : text;
}

/**
 * Показ синтетических демо-данных (названия, описания, обоснования) на текущем языке.
 * Только для отображения: в формах редактирования и в теле запросов остаётся исходный текст.
 */
export function localizeData(text: string): string;
export function localizeData(text: string | null | undefined): string | null | undefined;
export function localizeData(text: string | null | undefined): string | null | undefined {
  if (text == null) return text;
  return localizeDataIn(getLang(), text);
}
