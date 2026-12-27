import type { ReactNode } from 'react'

export type SectionProps = {
  title: ReactNode
  subtitle?: ReactNode
  breadcrumb?: ReactNode
  status?: ReactNode
  actions?: ReactNode
  footer?: ReactNode
}

export function SectionPage({
  title,
  subtitle,
  breadcrumb,
  status,
  actions,
  footer,
  children,
  innerScroll,
}: SectionProps & {
  children: ReactNode
  innerScroll?: boolean
}) {
  return (
    <section className='su-section'>
      {breadcrumb && <div className='flex-none'>{breadcrumb}</div>}
      <header className='su-heading'>
        <div className='su-heading-text'>
          <div className='flex flex-wrap items-center gap-2'>
            <h1>{title}</h1>
            {status}
          </div>
          {subtitle && <p className='su-heading-subtitle'>{subtitle}</p>}
        </div>
        {actions && <div className='su-actions'>{actions}</div>}
      </header>
      <div className={innerScroll ? 'su-stack' : 'su-scroll'}>{children}</div>
      {footer && <footer className='su-footer'>{footer}</footer>}
    </section>
  )
}
