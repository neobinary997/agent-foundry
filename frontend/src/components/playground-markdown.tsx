import { memo } from 'react'
import Markdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'

const components: Components = {
  table: ({ children }) => (
    <div className='af-pg-table' tabIndex={0} role='region' aria-label='表格'>
      <table>{children}</table>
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
