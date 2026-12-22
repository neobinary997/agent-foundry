import { Button } from '@base-ui/react/button';
import { HugeiconsIcon } from '@hugeicons/react';
import { Refresh01Icon } from '@hugeicons/core-free-icons';

export function RefreshButton({ busy, refresh }: { busy: boolean; refresh: () => void }) {
  return <Button className="action refresh-button" type="button" aria-label="刷新" aria-busy={busy}
    disabled={busy} onClick={refresh} focusableWhenDisabled>
    <HugeiconsIcon icon={Refresh01Icon} size={16} aria-hidden="true" />
    {busy ? '刷新中…' : '刷新'}
  </Button>;
}

export function ListLoading({ children }: { children: string }) {
  return <div className="list-loading" aria-busy="true">
    <p role="status">{children}</p>
    <div aria-hidden="true" />
  </div>;
}
