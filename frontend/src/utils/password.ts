/// <reference types="vite/client" />

export const minimumPasswordLength = import.meta.env.DEV ? 5 : 15

export function passwordError(password: string, minimum = minimumPasswordLength): string | undefined {
  if (!password.trim()) return '密码不能全为空白'
  if (Array.from(password).length < minimum) return `密码至少需要 ${minimum} 个字符`
  if (new TextEncoder().encode(password).length > 72) return '密码的 UTF-8 编码不能超过 72 字节'
}
