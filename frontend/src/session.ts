import createClient from 'openapi-fetch';
import type { components, paths } from './api';

export type Account = components['schemas']['Account'];
export type Session = components['schemas']['Session'];

const client = createClient<paths>();

export const sessionApi = {
  current: () => client.GET('/api/session'),
  login: (account: Account, password?: string) => client.POST('/api/login', { body: { account, password } }),
  logout: () => client.POST('/api/logout', { body: {} }),
};
