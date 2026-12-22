import type { ReactNode } from 'react';
import { Dialog } from '@base-ui/react/dialog';
import { HugeiconsIcon } from '@hugeicons/react';
import { Cancel01Icon } from '@hugeicons/core-free-icons';

export function AdminDialog({ title, description, busy, cancel, children }: {
  title: string; description: string; busy: boolean; cancel: () => void; children: ReactNode;
}) {
  return (
    <Dialog.Root open onOpenChange={open => { if (!open && !busy) cancel(); }}>
      <Dialog.Portal>
        <Dialog.Backdrop className="fixed inset-0 z-40 bg-black/40" />
        <Dialog.Popup className="admin-dialog">
          <Dialog.Title className="pr-9 text-base font-semibold">{title}</Dialog.Title>
          <Dialog.Close className="admin-close" aria-label="关闭" disabled={busy}>
            <HugeiconsIcon icon={Cancel01Icon} size={17} />
          </Dialog.Close>
          <Dialog.Description className="mt-1 text-sm text-muted-foreground">{description}</Dialog.Description>
          {children}
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
