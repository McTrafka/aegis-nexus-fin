import type { ReactNode } from 'react';
import { t } from '../i18n/core';
import { ErrorPanel } from './ErrorPanel';
import { EmptyState, Spinner } from './ui';

export interface Column<T> {
  key: string;
  header: ReactNode;
  render: (row: T) => ReactNode;
  align?: 'left' | 'right' | 'center';
  width?: string;
  /** Доп. класс ячейки и заголовка (например, cell-nowrap, col-notes). */
  className?: string;
}

/** Таблица с состояниями loading / empty / error. */
export function DataTable<T>({
  columns,
  rows,
  rowKey,
  loading,
  error,
  onRetry,
  empty = t('common.tblEmpty'),
  caption,
  onRowClick,
  tableClassName,
}: {
  columns: Column<T>[];
  rows: T[] | undefined;
  rowKey: (row: T, i: number) => string;
  loading?: boolean;
  error?: unknown;
  onRetry?: () => void;
  empty?: ReactNode;
  caption?: string;
  onRowClick?: (row: T) => void;
  /** Доп. класс таблицы (например, table--compact). */
  tableClassName?: string;
}) {
  if (error) return <ErrorPanel error={error} onRetry={onRetry} />;
  if (loading && !rows) return <div className="table-state"><Spinner /></div>;
  if (!rows || rows.length === 0) return <EmptyState>{empty}</EmptyState>;

  return (
    <div className="table-wrap">
      <table className={`table ${onRowClick ? 'table--clickable' : ''} ${tableClassName ?? ''}`.trim()}>
        {caption && <caption className="sr-only">{caption}</caption>}
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.key} scope="col" className={[c.align ? `ta-${c.align}` : '', c.className ?? ''].filter(Boolean).join(' ') || undefined} style={c.width ? { width: c.width } : undefined}>
                {c.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr
              key={rowKey(r, i)}
              onClick={onRowClick ? (e) => {
                // Клики по ссылкам/кнопкам внутри строки не перехватываем
                if ((e.target as HTMLElement).closest('a,button,input,select')) return;
                onRowClick(r);
              } : undefined}
            >
              {columns.map((c) => (
                <td key={c.key} className={[c.align ? `ta-${c.align}` : '', c.className ?? ''].filter(Boolean).join(' ') || undefined}>
                  {c.render(r)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {loading && <div className="table-refreshing"><Spinner inline label={t('common.tblRefreshing')} /></div>}
    </div>
  );
}
