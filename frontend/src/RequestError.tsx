import { Button } from '@base-ui/react/button';

export function RequestError({ message, retry }: { message: string; retry: () => void }) {
  return (
    <div role="alert" className="mt-4">
      <p>{message}</p>
      <Button className="action mt-3" onClick={retry}>重试</Button>
    </div>
  );
}
