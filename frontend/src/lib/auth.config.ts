import type { NextAuthConfig } from 'next-auth';
import users from '@/data/users.json';

export const authConfig = {
  providers: [],
  session: { strategy: 'jwt' },
  pages: {
    signIn: '/login',
  },
  callbacks: {
    async jwt({ token, user }) {
      if (user) {
        token.id = user.id;
        const userData = users.find((u) => u.id === user.id);
        token.role = userData?.role || 'user';
        token.username = userData?.username || '';
      }
      return token;
    },
    async session({ session, token }) {
      if (session.user) {
        if (typeof token.id !== 'string' || typeof token.username !== 'string') {
          throw new Error('Session missing identity');
        }
        session.user.id = token.id;
        session.user.role = typeof token.role === 'string' ? token.role : 'user';
        session.user.username = token.username;
      }
      return session;
    },
  },
} satisfies NextAuthConfig;
