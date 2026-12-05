// Recognise the ordinary trailing-slash form of a public deep link.
export function normalisePathname(pathname: string): string {
  return pathname === '/' ? pathname : pathname.replace(/\/$/, '')
}
