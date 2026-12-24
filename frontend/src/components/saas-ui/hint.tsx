import type { ReactElement } from 'react'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'

export function Hint({ text, children }: { text?: string; children: ReactElement }) {
  return (
    <Tooltip>
      <TooltipTrigger disabled={!text} render={children} />
      <TooltipContent className='wrap-anywhere'>{text}</TooltipContent>
    </Tooltip>
  )
}
