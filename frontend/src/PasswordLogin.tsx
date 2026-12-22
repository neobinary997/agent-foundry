import type { FormEvent } from 'react';
import { Button } from '@base-ui/react/button';
import { roles } from './Accounts';
import type { Account } from './session';

function isAccount(value: string): value is Account {
  return Object.hasOwn(roles, value);
}

export function PasswordLogin({ pending, login }: {
  pending: boolean;
  login: (account: Account, password: string) => void;
}) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const form = event.currentTarget;
    const data = new FormData(form);
    const account = String(data.get('username') ?? '').trim();
    const password = String(data.get('password') ?? '');
    const passwordInput = form.elements.namedItem('password');
    if (!(passwordInput instanceof HTMLInputElement)) throw new Error('缺少密码输入框');
    passwordInput.value = '';
    if (!isAccount(account)) {
      passwordInput.setCustomValidity('账号或密码错误');
      passwordInput.reportValidity();
      return;
    }
    login(account, password);
  }

  return (
    <>
      <h1>账号登录</h1>
      <p className="mt-2 text-sm text-muted-foreground">输入账号和密码，进入工作台。</p>
      <form className="mt-6 grid gap-4" onSubmit={submit}>
        <label className="grid gap-2 font-medium">
          账号
          <input name="username" autoComplete="username" required className="login-input" />
        </label>
        <label className="grid gap-2 font-medium">
          密码
          <input name="password" type="password" maxLength={1024} autoComplete="current-password" required
            className="login-input"
            onChange={event => event.currentTarget.setCustomValidity('')} />
        </label>
        <Button type="submit" className="action primary login-submit" disabled={pending}>
          {pending ? '正在登录…' : '登录'}
        </Button>
      </form>
    </>
  );
}
