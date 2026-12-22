import { Button } from '@base-ui/react/button';

export function RequestError({ message, retry, retryLabel = '重试' }: {
  message: string; retry: () => void; retryLabel?: string;
}) {
  return (
    <div role="alert" className="request-error">
      <p>{message}</p>
      <Button type="button" className="action" onClick={retry}>{retryLabel}</Button>
    </div>
  );
}
