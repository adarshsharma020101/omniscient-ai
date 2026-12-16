import { createContext, useContext } from "react";
import type { Me } from "./api";

export type AuthState = { me: Me | null; setMe: (m: Me | null) => void };
export const AuthCtx = createContext<AuthState>({ me: null, setMe: () => {} });
export const useAuth = () => useContext(AuthCtx);
