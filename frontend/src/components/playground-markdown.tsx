import { isValidElement, memo, useState, type ReactNode } from 'react'
import Markdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Check, Copy } from 'lucide-react'
import { Checkbox } from '@/components/ui/checkbox'
import { Separator } from '@/components/ui/separator'
import { Table } from '@/components/ui/table'

const TOKEN_PATTERN =
  /(\/\/[^\n]*|\/\*[\s\S]*?\*\/|#[^\n]*|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|\b(?:const|let|var|function|return|if|else|for|while|switch|case|break|import|export|from|default|async|await|try|catch|throw|new|class|extends|interface|type|enum|public|private|protected|static|final|void|def|lambda|in|not|and|or|true|false|null|undefined|None|True|False|SELECT|FROM|WHERE|INSERT|UPDATE|DELETE|JOIN|ORDER|GROUP|BY|LIMIT)\b|\b\d+(?:\.\d+)?\b)/g

function highlightCode(source: string): ReactNode[] {
  if (source.length > 16000) return [source]
  const parts: ReactNode[] = []
  let last = 0
  let match: RegExpExecArray | null
  TOKEN_PATTERN.lastIndex = 0
  let key = 0
  while ((match = TOKEN_PATTERN.exec(source)) !== null) {
    if (match.index > last) parts.push(source.slice(last, match.index))
    const token = match[0]
    let cls = 'af-tok-kw'
    if (token.startsWith('//') || token.startsWith('/*') || token.startsWith('#')) cls = 'af-tok-cmt'
    else if (token.startsWith('"') || token.startsWith("'") || token.startsWith('`')) cls = 'af-tok-str'
    else if (/^\d/.test(token)) cls = 'af-tok-num'
    parts.push(
      <span key={key++} className={cls}>
        {token}
      </span>,
    )
    last = match.index + token.length
  }
  if (last < source.length) parts.push(source.slice(last))
  return parts
}

function CodeBlock({ language, code }: { language: string; code: string }) {
  const [copied, setCopied] = useState(false)

  function handleCopy() {
    navigator.clipboard?.writeText(code).then(() => {
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1800)
    }).catch(() => {})
  }

  return (
    <div className='af-code-block'>
      <div className='af-code-head'>
        <span className='af-mono text-[0.7rem] uppercase'>{language || 'text'}</span>
        <button
          type='button'
          onClick={handleCopy}
          className='inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[0.7rem] text-muted-foreground transition-colors hover:bg-accent hover:text-foreground'
          aria-label='复制代码'
        >
          {copied ? <Check className='size-3 text-(--success)' aria-hidden='true' /> : <Copy className='size-3' aria-hidden='true' />}
          <span>{copied ? '已复制' : '复制'}</span>
        </button>
      </div>
      <pre>
        <code>{highlightCode(code)}</code>
      </pre>
    </div>
  )
}

const components: Components = {
  input: ({ checked }) => <Checkbox className='inline-flex align-middle' disabled checked={!!checked} />,
  hr: () => <Separator />,
  pre: ({ children }) => {
    if (isValidElement<{ className?: string; children?: ReactNode }>(children)) {
      const className = children.props.className ?? ''
      const lang = /language-([^\s]+)/.exec(className)?.[1] ?? ''
      const raw = typeof children.props.children === 'string'
        ? children.props.children.replace(/\n$/, '')
        : String(children.props.children ?? '')
      return <CodeBlock language={lang} code={raw} />
    }
    return <pre>{children}</pre>
  },
  table: ({ children }) => (
    <div className='af-pg-table' tabIndex={0} role='region' aria-label='表格'>
      <Table>{children}</Table>
    </div>
  ),
  a: ({ href, children }) =>
    href ? (
      <a href={href} target='_blank' rel='noopener noreferrer' referrerPolicy='no-referrer'>
        {children}
      </a>
    ) : (
      <>{children}</>
    ),
  // Never fetch external resources automatically from model output.
  img: ({ alt }) => <>{alt}</>,
}

export default memo(function PlaygroundMarkdown({ text }: { text: string }) {
  return (
    <div className='af-pg-markdown'>
      <Markdown skipHtml remarkPlugins={[remarkGfm]} components={components}>
        {text}
      </Markdown>
    </div>
  )
})
