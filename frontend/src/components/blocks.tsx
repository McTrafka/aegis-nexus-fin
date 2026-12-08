// Блоки страниц ТЗ v2.0: KPI, подразделы и честное пустое состояние «нет в API».

import type { ReactNode } from 'react';
import { Link, NavLink } from 'react-router';
import { OPENAPI_VERSION } from '../api/contractVersion';
import { t } from '../i18n/core';
import { useAuth } from '../auth/AuthProvider';
import { allowed, type NavItem } from '../navigation';
import { Icon, type IconName } from './Icon';
import { Spinner } from './ui';

export type KpiTone = 'teal' | 'coral' | 'amber' | 'steel';

/** KPI-плитка. Не более четырёх на странице (ТЗ v2.0, п. 3.3). Переход ведёт к объекту (OVR 04). */
export function Kpi({
  icon,
  label,
  value,
  hint,
  tone = 'teal',
  to,
  loading,
  unavailable,
  linkNote,
}: {
  icon: IconName;
  label: string;
  value?: ReactNode;
  hint?: ReactNode;
  tone?: KpiTone;
  to?: string;
  loading?: boolean;
  /** Показатель отсутствует в API: вместо значения выводится пояснение. */
  unavailable?: string;
  /** Подпись перехода (например, «Открыть в консоли»), показывается только у карточки-ссылки. */
  linkNote?: string;
}) {
  const cls = `kpi ${unavailable ? 'kpi--na' : tone !== 'teal' ? `kpi--${tone}` : ''}`;
  const body = (
    <>
      <div className="kpi__icon"><Icon name={icon} size={28} /></div>
      <div>
        <div className="kpi__label">{label}</div>
        <div className="kpi__value">{loading ? <Spinner inline label="" /> : unavailable ? t('common.blkNotInApi') : value ?? '—'}</div>
        {(unavailable || hint) && <div className="kpi__hint">{unavailable ?? hint}</div>}
        {to && !unavailable && linkNote && <div className="kpi__go">{linkNote}</div>}
      </div>
    </>
  );
  return to && !unavailable ? (
    <Link className={cls} to={to}>{body}</Link>
  ) : (
    <div className={cls} title={unavailable ? unavailable : undefined}>{body}</div>
  );
}

/** Пустое состояние для блока ТЗ, данных для которого нет в контракте. Без mock-данных. */
export function NotInApi({ title, needs, children }: { title?: string; needs: string[]; children?: ReactNode }) {
  return (
    <div className="na" role="note">
      <div className="na__icon"><Icon name="plug" /></div>
      <div>
        <div className="na__title">{title ?? t('common.blkNoDataTitle', { version: OPENAPI_VERSION })}</div>
        <div className="na__text">{t('common.blkWillAppear')}</div>
        <ul className="na__list">{needs.map((n) => <li key={n}>{n}</li>)}</ul>
        {children}
      </div>
    </div>
  );
}

/** Навигация внутри раздела. Подразделы, недоступные роли, не показываются. */
export function SubNav({ items, label }: { items: NavItem[]; label: string }) {
  const { can } = useAuth();
  const shown = items.filter((i) => allowed(i, can));
  if (shown.length < 2) return null;
  return (
    <nav className="subnav" aria-label={label}>
      {shown.map((i) => (
        <NavLink key={i.to} to={i.to} end={i.end} className={({ isActive }) => (isActive ? 'active' : '')}>
          {i.label}
        </NavLink>
      ))}
    </nav>
  );
}

export function ListRow({ icon, tone, title, meta, right, to }: { icon: IconName; tone?: 'coral' | 'amber' | 'teal'; title: ReactNode; meta?: ReactNode; right?: ReactNode; to?: string }) {
  const inner = (
    <>
      <span className={`list-row__icon ${tone ? `list-row__icon--${tone}` : ''}`}><Icon name={icon} /></span>
      <span>
        <span>{title}</span>
        {meta && <span className="list-row__meta"><br />{meta}</span>}
      </span>
      <span className="list-row__meta">{right}{to && <Icon name="chevronRight" />}</span>
    </>
  );
  return to ? <Link className="list-row" to={to}>{inner}</Link> : <div className="list-row">{inner}</div>;
}
