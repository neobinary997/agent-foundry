import { Button } from '@base-ui/react/button';

export function RequestError({ message, retry, retryLabel = '重试' }: {
  message: string; retry: () => void; retryLabel?: string;
}) {
  return (
    <div role="alert" className="mt-4">
      <p>{message}</p>
      <Button className="action mt-3" onClick={retry}>{retryLabel}</Button>
    </div>
  );
}
