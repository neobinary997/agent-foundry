import { memo } from 'react'
import Markdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Checkbox } from '@/components/ui/checkbox'
import { Separator } from '@/components/ui/separator'
import { Table } from '@/components/ui/table'

const components: Components = {
  input: ({ checked }) => <Checkbox className='inline-flex align-middle' disabled checked={!!checked} />,
  hr: () => <Separator />,
  table: ({ children }) => (
    <div className='af-pg-table' tabIndex={0} role='region' aria-label='表格'>
      <Table>{children}</Table>
    </div>
  ),
  a: ({ href, children }) => href
    ? <a href={href} target='_blank' rel='noopener noreferrer' referrerPolicy='no-referrer'>{children}</a>
    : <>{children}</>,
  // Never fetch external resources automatically from model output.
  img: ({ alt }) => <>{alt}</>,
}

export default memo(function PlaygroundMarkdown({ text }: { text: string }) {
  return (
    <div className='af-pg-markdown'>
      <Markdown skipHtml remarkPlugins={[remarkGfm]} components={components}>{text}</Markdown>
    </div>
  )
})
