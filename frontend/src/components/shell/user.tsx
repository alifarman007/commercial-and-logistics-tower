"use client";

import { createContext, useContext, type ReactNode } from "react";
import type { User } from "@/lib/access";

const UserContext = createContext<User | null>(null);

export function UserProvider({ user, children }: { user: User; children: ReactNode }) {
  return <UserContext value={user}>{children}</UserContext>;
}

/** The person who is signed in. Only for parts inside the app, not for the sign-in page. */
export function useUser() {
  const user = useContext(UserContext);
  if (!user) throw new Error("useUser needs a UserProvider around it");
  return user;
}
