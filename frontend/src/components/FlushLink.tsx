// Ссылки меню с немедленной сменой страницы.
//
// React Router 7 оборачивает обновление состояния навигации в React.startTransition. Пока на странице
// идут частые срочные обновления (опрос состояния сервера, перерисовки таблиц), переход откладывается:
// адрес и подсветка пункта меню уже новые, а на экране 2–3 секунды остаётся прежняя страница (один раз
// — «Страница не найдена» до перезагрузки). Для навигации по меню используется flushSync: страница
// меняется в том же кадре, а ожидание данных показывают сами страницы (спиннеры загрузки).

import type { MouseEvent } from 'react';
import { Link, NavLink, useNavigate, type LinkProps, type NavLinkProps } from 'react-router';

function useFlushClick(to: LinkProps['to'], onClick: LinkProps['onClick'], target?: string, reloadDocument?: boolean) {
  const navigate = useNavigate();
  return (e: MouseEvent<HTMLAnchorElement>) => {
    onClick?.(e);
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    if ((target && target !== '_self') || reloadDocument) return;
    e.preventDefault();
    navigate(to, { flushSync: true });
  };
}

export function FlushLink({ to, onClick, target, reloadDocument, ...rest }: LinkProps) {
  const click = useFlushClick(to, onClick, target, reloadDocument);
  return <Link to={to} onClick={click} target={target} reloadDocument={reloadDocument} {...rest} />;
}

export function FlushNavLink({ to, onClick, target, reloadDocument, ...rest }: NavLinkProps) {
  const click = useFlushClick(to, onClick, target, reloadDocument);
  return <NavLink to={to} onClick={click} target={target} reloadDocument={reloadDocument} {...rest} />;
}
