import { useRef, useState, type ReactNode, type RefObject } from 'react';
import { useBlocker } from '@tanstack/react-router';
import { Dialog } from '@base-ui/react/dialog';
import { Button } from '@base-ui/react/button';
import { HugeiconsIcon } from '@hugeicons/react';
import { Cancel01Icon } from '@hugeicons/core-free-icons';

export function AdminDialog({ title, description, busy, cancel, initialFocus, drawer, dirty = false, navigationGuarded, children }: {
  initialFocus?: RefObject<HTMLElement | null>;
  drawer?: boolean;
  dirty?: boolean;
  navigationGuarded?: boolean;
  title: string; description: string; busy: boolean; cancel: () => void; children: ReactNode;
}) {
  const popup = useRef<HTMLDivElement>(null);
  const [confirming, setConfirming] = useState(false);
  const blocker = useBlocker({
    disabled: !dirty || navigationGuarded, shouldBlockFn: () => dirty, enableBeforeUnload: dirty, withResolver: true,
  });

  function resume() {
    blocker.reset?.();
    setConfirming(false);
  }

  function firstControl() {
    return popup.current?.querySelector<HTMLElement>(
      'input:not(:disabled,:read-only), textarea:not(:disabled,:read-only), select:enabled, .admin-footer button:enabled',
    ) ?? true;
  }

  return (
    <Dialog.Root open onOpenChange={(open, event) => {
      if (open) return;
      if (busy || dirty) event.cancel();
      if (busy) return;
      if (dirty) setConfirming(true);
      else cancel();
    }}>
      <Dialog.Portal>
        <Dialog.Backdrop className="admin-backdrop" />
        <Dialog.Popup className={drawer ? 'admin-dialog admin-drawer' : 'admin-dialog'} ref={popup}
          initialFocus={initialFocus ?? firstControl}>
          <header className="admin-header">
            <Dialog.Title className="pr-9 text-base font-semibold">{title}</Dialog.Title>
            <Dialog.Close className="admin-close" aria-label="关闭" disabled={busy}>
              <HugeiconsIcon icon={Cancel01Icon} size={17} />
            </Dialog.Close>
            <Dialog.Description className="mt-1 text-sm text-muted-foreground">{description}</Dialog.Description>
          </header>
          {children}
          {(confirming || blocker.status === 'blocked') && <DiscardDialog resume={resume} discard={() => {
            blocker.proceed?.();
            cancel();
          }} />}
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

export function DiscardDialog({ resume, discard }: { resume: () => void; discard: () => void }) {
  const keep = useRef<HTMLButtonElement>(null);
  return <Dialog.Root open onOpenChange={open => { if (!open) resume(); }}>
    <Dialog.Portal>
      <Dialog.Backdrop className="admin-backdrop" />
      <Dialog.Popup className="admin-dialog" initialFocus={keep}>
        <Dialog.Title className="text-base font-semibold">放弃未保存的修改？</Dialog.Title>
        <Dialog.Description className="mt-2 text-sm text-muted-foreground">离开后，本次修改将丢失。</Dialog.Description>
        <div className="admin-footer">
          <Dialog.Close ref={keep} className="action">继续编辑</Dialog.Close>
          <Button className="action mapping-danger" onClick={discard}>放弃修改</Button>
        </div>
      </Dialog.Popup>
    </Dialog.Portal>
  </Dialog.Root>;
}
