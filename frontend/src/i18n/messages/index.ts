// Сборка словарей по разделам. Каждый раздел — отдельный файл, чтобы разделы можно было
// переводить независимо. Ключ в t(): «раздел.ключ», например t('shell.logout').

import { shell } from './shell';
import { common } from './common';
import { sim } from './sim';
import { infra } from './infra';
import { ml } from './ml';
import { fin } from './fin';
import { problemTitle, problemDetail, problemFallback } from './problems';

export const MESSAGES = { shell, common, sim, infra, ml, fin, problemTitle, problemDetail, problemFallback };
