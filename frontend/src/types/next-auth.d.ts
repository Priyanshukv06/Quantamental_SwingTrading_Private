import type { DefaultSession } from 'next-auth';

declare module 'next-auth' {
  interface User {
    id: string;
    username?: string;
    role?: string;
  }

  interface Session {
    user: DefaultSession['user'] & {
      id: string;
      role: string;
      username: string;
    };
  }
}
