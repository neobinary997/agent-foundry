type BrandMarkProps = {
  size?: number
  className?: string
}

/**
 * Geometric sunburst-foundry emblem for AgentFoundry.
 * Uses crisp radial spokes around a precision core to avoid generic template icons.
 */
export function BrandMark({ size = 18, className }: BrandMarkProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox='0 0 24 24'
      fill='none'
      aria-hidden='true'
      className={className}
    >
      <circle cx='12' cy='12' r='3.1' fill='currentColor' />
      <g stroke='currentColor' strokeWidth='2' strokeLinecap='round'>
        <line x1='12' y1='2.5' x2='12' y2='6.1' />
        <line x1='12' y1='17.9' x2='12' y2='21.5' />
        <line x1='2.5' y1='12' x2='6.1' y2='12' />
        <line x1='17.9' y1='12' x2='21.5' y2='12' />
        <line x1='5.28' y1='5.28' x2='7.83' y2='7.83' />
        <line x1='16.17' y1='16.17' x2='18.72' y2='18.72' />
        <line x1='18.72' y1='5.28' x2='16.17' y2='7.83' />
        <line x1='7.83' y1='16.17' x2='5.28' y2='18.72' />
      </g>
    </svg>
  )
}
