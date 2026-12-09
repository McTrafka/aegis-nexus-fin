// Ссылки меню с немедленной сменой страницы.
//
// React Router 7 оборачивает обновление состояния навигации в React.startTransition. Пока на странице
// идут частые срочные обновления (опрос состояния сервера, перерисовки таблиц), переход откладывается:
// адрес и подсветка пункта меню уже новые, а на экране 2–3 секунды остаётся прежняя страница (один раз
// — «Страница не найдена» до перезагрузки). Для навигации по меню используется flushSync: страница
// меняется в том же кадре, а ожидание данных показывают сами страницы (спиннеры загрузки).

import type { MouseEvent } from 'react';
import { Link, NavLink, useNavigate, type LinkProps, type NavLinkProps } from 'react-router';

type FlushProps = Pick<LinkProps, 'to' | 'onClick' | 'target' | 'reloadDocument' | 'replace' | 'state' | 'relative' | 'preventScrollReset' | 'viewTransition'>;

function useFlushClick({ to, onClick, target, reloadDocument, replace, state, relative, preventScrollReset, viewTransition }: FlushProps) {
  const navigate = useNavigate();
  return (e: MouseEvent<HTMLAnchorElement>) => {
    onClick?.(e);
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    if ((target && target !== '_self') || reloadDocument) return;
    e.preventDefault();
    navigate(to, { flushSync: true, replace, state, relative, preventScrollReset, viewTransition });
  };
}

export function FlushLink(props: LinkProps) {
  const click = useFlushClick(props);
  return <Link {...props} onClick={click} />;
}

export function FlushNavLink(props: NavLinkProps) {
  const click = useFlushClick(props);
  return <NavLink {...props} onClick={click} />;
}
