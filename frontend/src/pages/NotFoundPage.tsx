import { FlushLink } from '../components/FlushLink';
import { EmptyState, PageHeader } from '../components/ui';
import { t } from '../i18n/core';

export function NotFoundPage() {
  return (
    <>
      <PageHeader title={t('common.nfTitle')} />
      <EmptyState>
        {t('common.nfText')} <FlushLink to="/workspace">{t('common.nfLink')}</FlushLink>
      </EmptyState>
    </>
  );
}
